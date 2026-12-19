#!/usr/bin/env python
"""手机变副屏 —— Windows 主机端服务

* 用 Parsec 虚拟显示器驱动（已随 Parsec 安装）新建一台 1920x1080 的虚拟屏
* 用 Windows Graphics Capture 抓取这块屏幕
* 通过 WebSocket 把 JPEG 帧推给手机浏览器（USB / Wi-Fi / 蓝牙都走同一个端口）
* 手机上的触摸事件通过 SendInput 变回鼠标
* 插上数据线时自动 adb reverse + 在手机上打开看板页面

用法:
    python server.py                 # 默认 8787 端口，扩展屏模式
    python server.py --mode mirror   # 只镜像主屏
    python server.py --port 9000 --fps 30 --quality 55
"""
from __future__ import annotations

import argparse
import ctypes
import io
import json
import os
import socket
import ssl
import base64
import concurrent.futures
import ctypes
import sys
import threading
import time
import traceback

# It is important to be DPI aware before any DC/window is created, otherwise
# GetSystemMetrics() reports scaled coordinates and mouse mapping drifts.
try:
    ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.WinDLL("user32").SetProcessDPIAware()
    except Exception:
        pass

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

import mouse  # noqa: E402
import devicecode  # noqa: E402
import usb as usbmod  # noqa: E402
import vdd  # noqa: E402
import audio as audiomod  # noqa: E402
import gamepad as padmod  # noqa: E402
import wsproto
import auth as authmod  # noqa: E402

# 抓屏后端：默认优先 Windows Graphics Capture（Win10 1903+），
# 老系统（Win7/8/8.1）没有 WGC，自动换成 GDI。
from capture import GdiCapture  # noqa: E402

try:
    from wgc import WgcCapture  # noqa: E402
    WGC_IMPORT_ERROR = None
except Exception as _wgc_exc:  # pragma: no cover - 老系统或没装 windows-capture
    WgcCapture = None
    WGC_IMPORT_ERROR = _wgc_exc

# auto / wgc / gdi
CAPTURE_BACKEND = os.environ.get("PHONE_MONITOR_CAPTURE", "auto").strip().lower()

try:
    from PIL import Image
except Exception:  # pragma: no cover
    Image = None


def log(*args):
    print(time.strftime("[%H:%M:%S]"), *args, flush=True)


# --------------------------------------------------------------------------
# display handling
# --------------------------------------------------------------------------
class DisplayController:
    """Owns the virtual monitor (extend mode) or points at the primary one."""

    def __init__(self, mode="extend", position="right"):
        self.mode = mode
        self.position = position
        self.vdisplay = None
        self.capture_index = 1
        self._lock = threading.Lock()

    def start(self):
        if self.mode == "mirror":
            monitors = vdd.enum_monitors()
            primary = next((m for m in monitors if m["primary"]), monitors[0])
            self.capture_index = monitors.index(primary) + 1
            log("镜像模式: 捕获主显示器", primary["device"], primary["rect"])
            return self.monitor()
        self.vdisplay = vdd.VirtualDisplay()
        version = self.vdisplay.version()
        self.vdisplay.add(1920, 1080, 60, self.position)
        monitors = vdd.enum_monitors()
        index = next((i for i, m in enumerate(monitors) if m["device"] == self.vdisplay.device_name), None)
        if index is None:
            raise RuntimeError("虚拟显示器已创建但找不到它")
        self.capture_index = index + 1
        mon = monitors[index]

        # Windows sometimes puts the new monitor back to its old position,
        # make sure it really sits next to the primary screen.
        primary = next((m for m in monitors if m["primary"]), None)
        if primary and self.position in ("right", "left"):
            want = primary["rect"][0] + primary["rect"][2] if self.position == "right" else primary["rect"][0] - mon["rect"][2]
            for _ in range(4):
                if mon["rect"][0] == want:
                    break
                self.vdisplay.set_mode(1920, 1080, 60, self.position)
                time.sleep(0.6)
                mon = self.monitor()
            log("虚拟屏位置已校正为 %r (期望 x=%d)" % (mon["rect"], want))
        log("虚拟显示器驱动 v%.0f, 设备 %s, 捕获序号 %d, 位置 %r"
            % (version / 1.0 if version < 1000 else version, self.vdisplay.device_name,
               self.capture_index, mon["rect"]))
        return mon

    def monitor(self):
        monitors = vdd.enum_monitors()
        if self.vdisplay and self.vdisplay.device_name:
            for m in monitors:
                if m["device"] == self.vdisplay.device_name:
                    return m
        return next((m for m in monitors if m["primary"]), monitors[0])

    def stop(self):
        if self.vdisplay:
            try:
                self.vdisplay.remove()
            except Exception:
                pass
            self.vdisplay = None


# --------------------------------------------------------------------------
# frame hub: one capture thread, JPEG encoding on demand
# --------------------------------------------------------------------------
class FrameHub(threading.Thread):
    # 帧率上限：放到 240（165Hz/180Hz/240Hz 高刷屏都能设），0 表示不限速跟抓屏走
    FPS_MAX = 240
    # 固定输出高度档位；0 表示用原始分辨率（此时 scale 才有意义）
    # 4K=2160、8K=4320 —— 需要对应的显示器才有意义，1080P 屏上只是放大
    HEIGHT_STEPS = (0, 480, 720, 1080, 1440, 1600, 2160, 4320)

    def __init__(self, controller: DisplayController, quality=60, scale=1.0, fps=30,
                 target_h=0):
        super().__init__(daemon=True, name="frame-hub")
        self.controller = controller
        self.quality = quality
        self.scale = scale
        self.fps = fps
        # 目标输出高度（0 = 原始分辨率，走 scale 百分比）
        self.target_h = int(target_h or 0)
        # 抓屏采样率要跟目标帧率对齐，否则抓屏只有默认 30fps，设多大都没用
        self._sync_capture_fps()
        # 超频模式（电脑端并行编码 + 高优先级），默认关
        self.turbo = False
        self._turbo_orig_priority = None
        self._enc_pool = None
        self._enc_sem = None
        self.stop_flag = threading.Event()
        self.cond = threading.Condition()
        self.enc_lock = threading.Lock()
        self.raw_lock = threading.Lock()
        self._raw = None              # (seq, w, h, ndarray BGRA)
        self.latest_jpeg = None
        self.publish_id = 0
        self.frame_size = (0, 0)
        self.clients = 0
        self.capture = None
        self.backend = None
        self.encode_ms = 0.0
        self.frames_pushed = 0
        self.last_error = None
        self._last_idle_copy = 0.0

    # -- lifecycle ---------------------------------------------------------
    def _should_copy(self):
        """Only copy frames while somebody is watching; when idle keep a
        very recent frame around so the next viewer can start instantly."""
        if self.clients > 0:
            return True
        now = time.time()
        if now - self._last_idle_copy >= 0.5:
            self._last_idle_copy = now
            return True
        return False

    def _make_capture(self):
        """按配置/环境挑抓屏后端，并返回 (capture, 名字)。"""
        backend = CAPTURE_BACKEND
        if backend not in ("auto", "wgc", "gdi"):
            backend = "auto"
        if backend in ("auto", "wgc"):
            if WgcCapture is not None:
                try:
                    cap = WgcCapture(self.controller.capture_index,
                                     cursor_capture=True).start()
                    return cap, "wgc"
                except Exception as exc:
                    if backend == "wgc":
                        raise
                    log("WGC 抓屏不可用，改用 GDI 抓屏:", exc)
            else:
                log("没装 windows-capture（或是老系统），改用 GDI 抓屏:",
                    WGC_IMPORT_ERROR)
        cap = GdiCapture(self.controller.capture_index, cursor_capture=True).start()
        return cap, "gdi"

    def run(self):
        backoff = 1.0
        while not self.stop_flag.is_set():
            # 采集失败要一直重试（拔掉显示器、驱动重启、WGC 会话断掉都能自愈）
            try:
                self.capture, self.backend = self._make_capture()
                self.capture.copy_policy = self._should_copy
                self.last_error = None
                backoff = 1.0
            except Exception as exc:
                self.last_error = str(exc)
                log("采集启动失败（%.0f 秒后重试）:" % backoff, exc)
                self.stop_flag.wait(backoff)
                backoff = min(backoff * 2, 15.0)
                continue
            try:
                self._capture_loop()
            except Exception as exc:
                self.last_error = str(exc)
                log("采集循环异常:", exc)
            finally:
                try:
                    self.capture.stop()
                except Exception:
                    pass
            if not self.stop_flag.is_set():
                log("采集会话结束，重新建立 ...")
                self.stop_flag.wait(1.0)

    def _capture_loop(self):
        last_seq = 0
        last_encode = 0.0
        idle_since = time.time()
        while not self.stop_flag.is_set():
            frame = self.capture.wait_frame(last_seq, timeout=0.25)
            if self.capture.closed:
                return
            if not frame:
                continue
            seq, w, h, arr = frame
            last_seq = seq
            idle_since = time.time()
            with self.raw_lock:
                self._raw = (seq, w, h, arr)
            if self.clients <= 0:
                continue
            if self.turbo:
                # 并行编码：抓屏不等编码，池子满了直接丢这一帧
                self._submit_encode(seq, w, h, arr)
                continue
            now = time.perf_counter()
            if self.fps > 0 and (now - last_encode) < (1.0 / self.fps):
                continue
            last_encode = now
            try:
                jpeg, ow, oh = self._encode(arr, w, h)
            except Exception as exc:
                self.last_error = str(exc)
                continue
            self._publish(jpeg, ow, oh)

    def _publish(self, jpeg, ow, oh):
        with self.cond:
            self.latest_jpeg = jpeg
            self.frame_size = (ow, oh)
            self.publish_id += 1
            self.frames_pushed += 1
            self.cond.notify_all()

    def encode_latest(self, force=True):
        """Encode the newest raw frame right now (used on connect / refresh)."""
        raw = None
        deadline = time.time() + 1.5
        while time.time() < deadline:
            with self.raw_lock:
                raw = self._raw
            if raw is not None:
                break
            time.sleep(0.02)
        if raw is None:
            return False
        seq, w, h, arr = raw
        with self.enc_lock:
            try:
                jpeg, ow, oh = self._encode(arr, w, h)
            except Exception as exc:
                self.last_error = str(exc)
                return False
        self._publish(jpeg, ow, oh)
        return True

    def _encode(self, arr, w, h):
        t0 = time.perf_counter()
        img = Image.frombuffer("RGB", (w, h), arr, "raw", "BGRX", 0, 1)
        th = int(self.target_h or 0)
        if th > 0 and th != h:
            # 按目标高度等比缩放（可能缩小也可能放大，2K/2.5K 屏才追得动放大）
            ratio = th / float(h)
            img = img.resize((max(2, int(round(w * ratio))), max(2, th)), Image.BILINEAR)
        elif th <= 0 and self.scale < 0.999:
            img = img.resize((max(2, int(w * self.scale)), max(2, int(h * self.scale))),
                             Image.BILINEAR)
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=int(self.quality), subsampling=2, optimize=False)
        self.encode_ms = (time.perf_counter() - t0) * 1000.0
        return buf.getvalue(), img.width, img.height

    def stop(self):
        self.stop_flag.set()

    # -- clients -----------------------------------------------------------
    def add_client(self):
        with self.cond:
            self.clients += 1
        return self.clients

    def remove_client(self):
        with self.cond:
            self.clients = max(0, self.clients - 1)

    # ---- 超频模式 --------------------------------------------------------
    def _set_priority(self, high):
        """提升/恢复**当前进程**和**当前线程**的调度优先级（Windows）。"""
        try:
            k32 = ctypes.windll.kernel32
            if high:
                if self._turbo_orig_priority is None:
                    # GetPriorityClass(GetCurrentProcess())
                    self._turbo_orig_priority = k32.GetPriorityClass(k32.GetCurrentProcess())
                k32.SetPriorityClass(k32.GetCurrentProcess(), 0x00000080)  # HIGH_PRIORITY_CLASS
                k32.SetThreadPriority(k32.GetCurrentThread(), 2)           # THREAD_PRIORITY_HIGHEST
            else:
                if self._turbo_orig_priority is not None:
                    k32.SetPriorityClass(k32.GetCurrentProcess(), self._turbo_orig_priority)
                    self._turbo_orig_priority = None
                k32.SetThreadPriority(k32.GetCurrentThread(), 0)           # NORMAL
        except Exception:
            pass

    def _worker_priority(self):
        try:
            ctypes.windll.kernel32.SetThreadPriority(
                ctypes.windll.kernel32.GetCurrentThread(), 2)
        except Exception:
            pass

    def set_turbo(self, on):
        """开关超频模式。返回当前状态。"""
        on = bool(on)
        with self.cond:
            if on == self.turbo:
                return {"turbo": self.turbo, "workers": self.turbo_workers()}
            if on:
                workers = self.turbo_workers()
                self._enc_sem = threading.Semaphore(workers)
                self._enc_pool = concurrent.futures.ThreadPoolExecutor(
                    max_workers=workers, thread_name_prefix="encode")
                self.turbo = True
                # 提升进程优先级 + 抓屏/编码线程优先级
                self._set_priority(True)
                try:
                    self._sync_capture_fps()
                except Exception:
                    pass
                log("[*] 超频模式已开启：并行编码 ×%d，进程/线程优先级已提高" % workers)
            else:
                self.turbo = False
                pool = self._enc_pool
                self._enc_pool = None
                self._enc_sem = None
                self._set_priority(False)
                if pool is not None:
                    try:
                        pool.shutdown(wait=False, cancel_futures=True)
                    except Exception:
                        pass
                log("[*] 超频模式已关闭，优先级已恢复")
            return {"turbo": self.turbo, "workers": self.turbo_workers()}

    def turbo_workers(self):
        """并行编码线程数：小分辨率给满 4 个，4K/8K 给 2 个省内存。"""
        try:
            th = int(self.target_h or 0)
            src_h = self.capture.size[1] if self.capture.size else 0
            h = th or src_h or 1080
            if h >= 3000:
                return 2
            if h >= 2000:
                return 3
            return max(2, min(4, (os.cpu_count() or 4) - 1))
        except Exception:
            return 3

    def _submit_encode(self, seq, w, h, arr):
        """超频路径：把编码丢进线程池，池满就丢帧（不排队）。"""
        sem = self._enc_sem
        pool = self._enc_pool
        if sem is None or pool is None:
            return False
        if not sem.acquire(blocking=False):
            return False
        try:
            pool.submit(self._encode_job, arr, w, h)
        except Exception:
            sem.release()
            return False
        return True

    def _encode_job(self, arr, w, h):
        try:
            self._worker_priority()
            jpeg, ow, oh = self._encode(arr, w, h)
            self._publish(jpeg, ow, oh)
        except Exception as exc:
            self.last_error = str(exc)
        finally:
            try:
                self._enc_sem.release()
            except Exception:
                pass

    def _sync_capture_fps(self):
        """把目标帧率同步给抓屏线程；0（不限）就让它尽量快。"""
        try:
            # 不限（0）时给 120 而不是无限：GDI 抓屏再快也没用，只会空转吃 CPU
            want = self.fps if self.fps > 0 else 120.0
            self.capture.fps = max(1.0, min(240.0, float(want)))
        except Exception:
            pass

    def set_params(self, quality=None, scale=None, fps=None, target_h=None, turbo=None):
        if turbo is not None:
            self.set_turbo(bool(turbo))
        with self.cond:
            if quality is not None:
                self.quality = max(20, min(95, int(quality)))
            if scale is not None:
                self.scale = max(0.25, min(1.0, float(scale)))
            if fps is not None:
                # 0 是合法值：表示不限速，能抓多快推多快
                self.fps = max(0, min(self.FPS_MAX, int(fps)))
                self._sync_capture_fps()
            if target_h is not None:
                th = int(target_h)
                # 只接受 0 或者合理档位，防止传个离谱的值把内存吃爆
                if th < 0:
                    th = 0
                if th > 0:
                    th = max(360, min(4320, th))
                self.target_h = th
            return {"quality": self.quality, "scale": self.scale,
                    "fps": self.fps, "height": self.target_h, "turbo": bool(self.turbo)}

    def wait_jpeg(self, since_id, timeout=0.5):
        deadline = time.time() + timeout
        with self.cond:
            while self.publish_id == since_id:
                if self.stop_flag.is_set():
                    return None
                remaining = deadline - time.time()
                if remaining <= 0:
                    return None
                self.cond.wait(remaining)
            return self.publish_id, self.latest_jpeg, self.frame_size


# --------------------------------------------------------------------------
# HTTP + WebSocket handler
# --------------------------------------------------------------------------
class ViewerHandler(BaseHTTPRequestHandler):
    server_version = "PhoneMonitor/1.0"
    protocol_version = "HTTP/1.1"

    # injected by the server factory
    app = None

    def log_message(self, fmt, *args):  # keep the console readable
        pass

    def handle(self):
        try:
            super().handle()
        except (OSError, ConnectionError):
            pass

    # -- helpers -----------------------------------------------------------
    def _send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path, content_type):
        try:
            with open(path, "rb") as fh:
                data = fh.read()
        except FileNotFoundError:
            self.send_error(404, "Not found")
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _serve_static(self, rel):
        full = os.path.normpath(os.path.join(BASE_DIR, "client", rel))
        if not full.startswith(os.path.join(BASE_DIR, "client")):
            self.send_error(403)
            return
        ext = os.path.splitext(full)[1].lower()
        types = {".html": "text/html; charset=utf-8", ".js": "application/javascript; charset=utf-8",
                 ".css": "text/css; charset=utf-8", ".png": "image/png", ".ico": "image/x-icon",
                 ".svg": "image/svg+xml", ".json": "application/json; charset=utf-8",
                 ".webmanifest": "application/manifest+json; charset=utf-8"}
        self._send_file(full, types.get(ext, "application/octet-stream"))

    # -- 鉴权 --------------------------------------------------------------
    def _auth(self):
        return getattr(self.app, "auth", None)

    def _deny(self, why="需要配对"):
        body = json.dumps({"ok": False, "error": why, "need_pair": True},
                          ensure_ascii=False).encode("utf-8")
        self.send_response(401)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _check_auth(self, path):
        """/api/* 和 /ws 要令牌；页面、图标、证书、配对接口放行。"""
        need = path.startswith("/api/") or path == "/ws"
        if not need:
            return True
        au = self._auth()
        if au is None or au.authorized(self):
            return True
        self._deny()
        return False

    # -- 请求体 ------------------------------------------------------------
    MAX_BODY = 64 * 1024          # 一般接口上限
    PAIR_MAX_BODY = 4 * 1024      # 配对接口只收一个小 JSON

    def _is_https(self):
        """这次请求是不是走的 HTTPS（HTTPS 时 self.connection 是 SSLSocket）。"""
        try:
            return isinstance(self.connection, ssl.SSLSocket)
        except Exception:
            return False

    def _read_json_body(self, limit):
        """读 JSON 请求体。超长 / 长度非法 / 读不全都直接回错误并返回 None。"""
        raw_len = self.headers.get("Content-Length")
        try:
            length = int(raw_len) if raw_len else 0
        except (TypeError, ValueError):
            self._send_json({"ok": False, "error": "Content-Length 不合法"}, 400)
            self.close_connection = True
            return None
        if length < 0 or length > limit:
            self._send_json({"ok": False, "error": "请求体太大（上限 %d 字节）" % limit}, 413)
            self.close_connection = True
            return None
        if not length:
            return {}
        try:
            self.connection.settimeout(15.0)   # 别让人发一半就挂着占线程
        except Exception:
            pass
        try:
            raw = self.rfile.read(length)
        except Exception:
            self.close_connection = True
            return None
        finally:
            try:
                self.connection.settimeout(None)
            except Exception:
                pass
        if not raw or len(raw) < length:
            self.close_connection = True
            return None
        try:
            data = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            return {}
        return data if isinstance(data, dict) else {}

    # -- routes ------------------------------------------------------------
    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/api/auth":
            au = self._auth()
            if au is None:
                self._send_json({"ok": True, "enabled": False, "authorized": True,
                                 "need_pair": False})
                return
            st = au.status(self)
            if not st.get("authorized"):
                # 没配对的设备只给「要不要配对」这一件事。
                # 已配对设备的名称 / IP / 创建时间 / 最后访问时间一律不下发。
                self._send_json({"ok": True,
                                 "enabled": bool(st.get("enabled", True)),
                                 "authorized": False,
                                 "need_pair": True,
                                 "local": bool(st.get("local"))})
                return
            self._send_json({"ok": True, **st})
            return
        if path == "/api/paircode":
            # 只给本机看（电脑上开浏览器/命令才能拿到），防止局域网里被人读走
            au = self._auth()
            if au is None or not au.is_local(self):
                self._send_json({"ok": False, "error": "只允许本机查看"}, 403)
                return
            self._send_json({"ok": True, "enabled": au.enabled, "code": au.code,
                             "locked": bool(au.locked)})
            return
        if path == "/api/deviceinfo":
            # 只给电脑本机看：设备代码（手机里输入那一串）和配对码
            au = self._auth()
            if au is None or not au.is_local(self):
                self._send_json({"ok": False, "error": "只允许本机查看"}, 403)
                return
            try:
                port = int(self.server.server_address[1])
            except Exception:
                port = 8787
            addrs = []
            for ip in usbmod.lan_addresses():
                if not ip or ip.startswith("127.") or ip.startswith("169.254."):
                    continue
                if ip.startswith("100."):
                    kind = "Tailscale/虚拟网"
                elif ip.startswith("192.168.") or ip.startswith("10.") or ip.startswith("172."):
                    kind = "局域网"
                else:
                    kind = "公网/其它"
                try:
                    code = devicecode.encode(ip, port)
                except Exception:
                    continue
                addrs.append({"ip": ip, "kind": kind, "code": code})
            self._send_json({
                "ok": True,
                "port": port,
                "https_port": getattr(self.app, "https_port", 0) or 0,
                "addresses": addrs,
                "code": addrs[0]["code"] if addrs else "",
                "pair_code": au.code,
                "locked": bool(au.locked),
                "enabled": bool(au.enabled),
            })
            return
        if not self._check_auth(path):
            return
        if path in ("/", "/index.html"):
            self._serve_static("index.html")
            return
        if path == "/ws":
            self._handle_ws()
            return
        if path == "/api/status":
            self._send_json(self.app.status())
            return
        if path == "/api/frame":
            jpeg = self.app.hub.latest_jpeg
            if not jpeg:
                self._send_json({"ok": False, "error": "no frame yet"}, 503)
                return
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(jpeg)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(jpeg)
            return
        if path == "/api/snapshot":
            # render the newest raw capture to a JPEG on the fly
            self.app.hub.encode_latest()
            jpeg = self.app.hub.latest_jpeg
            if not jpeg:
                self._send_json({"ok": False, "error": "no frame yet"}, 503)
                return
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(jpeg)))
            self.end_headers()
            self.wfile.write(jpeg)
            return
        if path in ("/ca.crt", "/ca.pem"):
            ca = getattr(self, "ca_path", None)
            if not ca or not os.path.isfile(ca):
                self.send_error(404, "no CA")
                return
            try:
                with open(ca, "rb") as fh:
                    data = fh.read()
            except OSError:
                self.send_error(404, "no CA")
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/x-x509-ca-cert")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Disposition",
                             'attachment; filename="PhoneMonitorCA.crt"')
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
            return
        if path == "/favicon.ico":
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self._serve_static(path.lstrip("/"))

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/api/pair":
            self._handle_pair()
            return
        if path == "/api/pairlock":
            au = self._auth()
            if au is None or not au.is_local(self):
                self._send_json({"ok": False, "error": "只允许本机操作"}, 403)
                return
            payload = self._read_json_body(self.MAX_BODY)
            if payload is None:
                return
            want = bool(payload.get("locked"))
            if want:
                au.lock()
            else:
                au.unlock()
            log("配对码%s" % ("已锁定（重启保持）" if want else "已解锁（下次启动随机）"))
            self._send_json({"ok": True, "locked": au.locked, "code": au.code})
            return
        if path == "/api/paircode":
            # 改配对码：只允许电脑本机（回环）调用
            au = self._auth()
            if au is None or not au.is_local(self):
                self._send_json({"ok": False, "error": "只允许本机修改配对码"}, 403)
                return
            payload = self._read_json_body(self.MAX_BODY)
            if payload is None:
                return
            ok, err = au.set_code(payload.get("code", ""))
            if not ok:
                self._send_json({"ok": False, "error": err}, 400)
                return
            log("配对码已修改为 %s" % au.code)
            self._send_json({"ok": True, "code": au.code})
            return
        if not self._check_auth(path):
            return
        payload = self._read_json_body(self.MAX_BODY)
        if payload is None:
            return
        if path == "/api/params":
            params = self.app.hub.set_params(payload.get("quality"), payload.get("scale"),
                                             payload.get("fps"), payload.get("height"),
                                             payload.get("turbo"))
            self._send_json({"ok": True, **params})
            return
        self._send_json({"ok": False, "error": "unknown endpoint"}, 404)

    def _handle_pair(self):
        data = self._read_json_body(self.PAIR_MAX_BODY)
        if data is None:
            return
        au = self._auth()
        if au is None or not au.enabled:
            self._send_json({"ok": True, "enabled": False})
            return
        ip = self.client_address[0] if self.client_address else ""
        name = (data.get("name") or "").strip()
        if not name:
            ua = (self.headers.get("User-Agent") or "")
            if "iPhone" in ua or "iPad" in ua:
                name = "iPhone/iPad"
            elif "Android" in ua:
                name = "安卓手机"
            elif ua:
                name = "电脑浏览器"
            else:
                name = "设备"
        ok, token, err = au.pair(data.get("code", ""), name, ip)
        if not ok:
            self._send_json({"ok": False, "error": err}, 403)
            return
        body = {"ok": True, "token": token, "device": name}
        if not token:
            self._send_json(body)
            return
        # 十年有效；HttpOnly 防脚本偷，SameSite=Lax 够用（都是同源访问）。
        # Secure：只有这次请求本身是 HTTPS 时才加。
        # 默认走的是 http://电脑IP:8787，无条件加 Secure 的话浏览器根本不会再发这个
        # Cookie，配对完当场掉线；等用户用 https://电脑IP:8789 再配对一次，令牌就带 Secure 了。
        cookie = ("%s=%s; Path=/; Max-Age=%d; HttpOnly; SameSite=Lax"
                  % (authmod.COOKIE_NAME, token, 10 * 365 * 24 * 3600))
        if self._is_https():
            cookie += "; Secure"
        blob = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Set-Cookie", cookie)
        self.send_header("Content-Length", str(len(blob)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(blob)

    # -- websocket ---------------------------------------------------------
    def _handle_ws(self):
        self.close_connection = True
        au = self._auth()
        if au is not None and not au.authorized(self):
            self._deny("需要配对后才能投屏")
            return
        if not wsproto.handshake(self):
            return
        try:
            self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except Exception:
            pass
        conn = wsproto.WSConnection(self.rfile, self.wfile, self.connection)
        app = self.app
        wlock = threading.Lock()

        def send_bytes(data, opcode=wsproto.OP_BINARY):
            with wlock:
                return conn.send_bytes(data, opcode)

        def send_json(obj):
            with wlock:
                return conn.send_json(obj)

        mon = app.controller.monitor()
        app.input.set_rect(mon["rect"])
        send_json({"t": "hello", "w": mon["rect"][2], "h": mon["rect"][3],
                   "mode": app.controller.mode, "device": mon["device"],
                   "quality": app.hub.quality, "scale": app.hub.scale, "fps": app.hub.fps,
                   "height": app.hub.target_h, "turbo": bool(app.hub.turbo),
                   "fps_max": app.hub.FPS_MAX, "height_steps": list(app.hub.HEIGHT_STEPS),
                   "host": app.host_name})
        try:
            mouse.pointer_tuning.restore()
        except Exception:
            pass
        app.hub.add_client()
        app.clients_active += 1
        with app.senders_lock:
            app.senders.add(send_json)
        writer_stop = threading.Event()

        def writer():
            last = 0
            while not writer_stop.is_set() and not conn.closed:
                res = app.hub.wait_jpeg(last, timeout=0.5)
                if res is None:
                    continue
                pid, jpeg, (w, h) = res
                if pid == last or jpeg is None:
                    continue
                if not send_bytes(jpeg):
                    break
                last = pid

        wt = threading.Thread(target=writer, daemon=True, name="ws-writer")
        wt.start()
        app.hub.encode_latest()
        try:
            while not conn.closed and not app.stopping.is_set():
                msg = conn.recv(0.05)
                if msg is None:
                    continue
                opcode, payload = msg
                if opcode == wsproto.OP_CLOSE:
                    break
                if opcode != wsproto.OP_TEXT:
                    continue
                try:
                    ev = json.loads(payload.decode("utf-8"))
                except Exception:
                    continue
                self._handle_event(ev, send_json)
        except Exception:
            traceback.print_exc()
        finally:
            writer_stop.set()
            # 先把"自己"从列表里摘掉，再判断还有没有别的连接——
            # 顺序反了的话，只有一个连接时永远判不出"最后一个人走了"，
            # 鼠标加速就还原不了、虚拟手柄也关不掉。
            app.hub.remove_client()
            app.clients_active = max(0, app.clients_active - 1)
            with app.senders_lock:
                app.senders.discard(send_json)
                last_gone = not app.senders
            if last_gone:
                try:
                    mouse.pointer_tuning.restore()
                except Exception:
                    pass
                try:
                    if getattr(app, "pad", None) is not None:
                        app.pad.close()
                        app.pad_sender = None
                except Exception:
                    pass
                log("[i] 最后一个客户端已断开，鼠标加速/虚拟手柄已还原")
            conn.closed = True
            try:
                self.connection.close()
            except Exception:
                pass

    def _handle_event(self, ev, send_json):
        app = self.app
        kind = ev.get("t")
        if kind in ("m", "mrel", "mbtn", "k", "kd", "ku"):
            app.input_count += 1
            if kind == "m":
                app.input_last = "mouse:" + str(ev.get("a"))
            elif kind == "mrel":
                app.input_last = "mrel"
            elif kind == "mbtn":
                app.input_last = "btn:" + str(ev.get("b")) + "/" + str(ev.get("a"))
            elif kind in ("kd", "ku"):
                app.input_last = ("down:" if kind == "kd" else "up:") + str(ev.get("k"))
            else:
                app.input_last = "key:" + str(ev.get("key") or ev.get("combo") or ev.get("vk") or "text")
        if kind == "m":
            action = ev.get("a")
            x = ev.get("x", 0.0)
            y = ev.get("y", 0.0)
            inj = app.input
            if action == "move":
                inj.move(x, y)
            elif action == "down":
                inj.move(x, y)
                inj.left_down()
            elif action == "up":
                inj.left_up()
            elif action == "click":
                inj.click(x, y, "left")
            elif action == "rclick":
                inj.click(x, y, "right")
            elif action == "dblclick":
                inj.click(x, y, "left")
                time.sleep(0.05)
                inj.click(x, y, "left")
            elif action == "wheel":
                inj.wheel(int(ev.get("d", 120)))
            elif action == "hwheel":
                inj.hwheel(int(ev.get("d", 120)))
        elif kind == "pad":
            # 打开/关闭虚拟 Xbox 手柄
            want = bool(ev.get("on"))
            if want:
                ok = app.pad.open()
                if ok:
                    app.pad_sender = send_json
                    app.pad.reset()
            else:
                app.pad.close()
                app.pad_sender = None
                ok = True
            send_json({"t": "padstate", "on": app.pad.pad is not None,
                       "ok": bool(ok), **app.pad.status()})
        elif kind == "padin":
            if app.pad.pad is not None:
                try:
                    app.pad.apply(ev)
                except Exception:
                    pass
        elif kind == "padstate":
            send_json({"t": "padstate", "on": app.pad.pad is not None, **app.pad.status()})
        elif kind == "kd":
            # 虚拟手柄：按下某个键（字母/数字/功能键名）
            name = ev.get("k")
            if isinstance(name, str):
                app.input.key_down(name)
        elif kind == "ku":
            name = ev.get("k")
            if isinstance(name, str):
                app.input.key_up(name)
        elif kind == "prec":
            # 触控板 / 空鼠：临时关掉鼠标加速，让相对移动 1:1
            if ev.get("on"):
                ok = mouse.pointer_tuning.disable_accel()
            else:
                mouse.pointer_tuning.restore()
                ok = True
            send_json({"t": "prec", "on": bool(ev.get("on")), "ok": bool(ok)})
        elif kind == "mrel":
            # 触控板 / 空中鼠标：相对移动
            inj = app.input
            inj.move_rel(ev.get("dx", 0), ev.get("dy", 0))
        elif kind == "mbtn":
            app.input.button(ev.get("b") or "left", ev.get("a") or "click")
        elif kind == "k":
            text = ev.get("text")
            if isinstance(text, str):
                app.input.type_text(text)
            combo = ev.get("combo")
            if isinstance(combo, list) and combo:
                app.input.key_combo(combo)
            vk = ev.get("vk")
            if isinstance(vk, int):
                app.input.press(vk)
            key = ev.get("key")
            if isinstance(key, str):
                code = app.input.vk(key)
                if code:
                    app.input._vk_event(code, True)
                    app.input._vk_event(code, False)
        elif kind == "amic":
            payload = ev.get("d")
            if isinstance(payload, str) and payload:
                try:
                    app.audio.feed(base64.b64decode(payload))
                except Exception:
                    pass
        elif kind == "audio":
            app.audio.handle(ev, send_json)
        elif kind == "adev":
            send_json({"t": "adev", **audiomod.list_devices(), "state": app.audio.state()})
        elif kind == "astate":
            send_json({"t": "astate", "state": app.audio.state()})
        elif kind == "quality":
            send_json({"t": "params", **app.hub.set_params(ev.get("v"), None, None)})
            app.hub.encode_latest()
        elif kind == "scale":
            send_json({"t": "params", **app.hub.set_params(None, ev.get("v"), None)})
            app.hub.encode_latest()
        elif kind == "turbo":
            res = app.hub.set_turbo(bool(ev.get("v")))
            send_json({"t": "params", **app.hub.set_params()})
        elif kind == "height":
            send_json({"t": "params", **app.hub.set_params(None, None, None, ev.get("v"))})
        elif kind == "fps":
            send_json({"t": "params", **app.hub.set_params(None, None, ev.get("v"))})
        elif kind == "stats":
            send_json({"t": "stats", **app.stats()})
        elif kind == "redraw":
            # force a frame out even if the desktop is static
            app.hub.encode_latest()
        elif kind == "ping":
            send_json({"t": "pong", "ts": ev.get("ts")})
        elif kind == "client":
            app.client_state = ev.get("state") or {}
        elif kind == "mode":
            ok = app.switch_mode(ev.get("v"))
            send_json({"t": "mode", "mode": app.controller.mode, "changed": bool(ok)})


# --------------------------------------------------------------------------
# application object
# --------------------------------------------------------------------------
class App:
    def __init__(self, controller, hub, adb, host_name):
        self.controller = controller
        self.hub = hub
        self.adb = adb
        self.host_name = host_name
        self.input = mouse.InputInjector(controller.monitor()["rect"])
        self.stopping = threading.Event()
        self.clients_active = 0
        self.client_state = {}
        self.senders = set()
        self.senders_lock = threading.Lock()
        self.lan_url = None
        self.input_count = 0
        self.input_last = None
        self.started = time.time()
        self.audio = audiomod.AudioBridge(self)
        self.pad = padmod.shared(self.on_pad_rumble)
        self.pad_sender = None
        self._rect_thread = None

    def watch_rect(self):
        while not self.stopping.is_set():
            try:
                mon = self.controller.monitor()
                self.input.set_rect(mon["rect"])
            except Exception:
                pass
            self.stopping.wait(5)

    # -- resilience --------------------------------------------------------
    def display_present(self):
        if self.controller.mode != "extend":
            return True
        vd = self.controller.vdisplay
        if vd is None or not vd.device_name:
            return False
        try:
            return any(m["device"] == vd.device_name for m in vdd.enum_monitors())
        except Exception:
            return True

    def rebuild_display(self):
        """Recreate the virtual monitor + capture if it vanished."""
        old = self.hub
        quality, scale, fps = old.quality, old.scale, old.fps
        target_h = old.target_h
        turbo = bool(old.turbo)
        try:
            old.stop()
        except Exception:
            pass
        try:
            self.controller.stop()
        except Exception:
            pass
        time.sleep(0.8)
        self.controller.start()
        self.hub = FrameHub(self.controller, quality=quality, scale=scale, fps=fps,
                            target_h=target_h)
        self.hub.start()
        if turbo:
            try:
                self.hub.set_turbo(True)
            except Exception:
                pass
        try:
            self.input.set_rect(self.controller.monitor()["rect"])
        except Exception:
            pass
        log("虚拟显示器已重建")

    def switch_mode(self, mode):
        """Switch between mirroring the main screen and a virtual extra screen."""
        if mode not in ("extend", "mirror") or mode == self.controller.mode:
            return False
        quality, scale, fps = self.hub.quality, self.hub.scale, self.hub.fps
        target_h = self.hub.target_h
        turbo = bool(self.hub.turbo)
        try:
            self.hub.stop()
        except Exception:
            pass
        try:
            self.controller.stop()
        except Exception:
            pass
        time.sleep(0.6)
        self.controller = DisplayController(mode, getattr(self.controller, "position", "right"))
        self.controller.start()
        self.hub = FrameHub(self.controller, quality=quality, scale=scale, fps=fps,
                            target_h=target_h)
        self.hub.start()
        if turbo:
            try:
                self.hub.set_turbo(True)
            except Exception:
                pass
        try:
            self.input.set_rect(self.controller.monitor()["rect"])
        except Exception:
            pass
        log("已切换为%s" % ("扩展屏模式" if mode == "extend" else "镜像模式"))
        mon = self.controller.monitor()
        self.broadcast({"t": "hello", "w": mon["rect"][2], "h": mon["rect"][3],
                        "mode": self.controller.mode, "device": mon["device"],
                        "quality": self.hub.quality, "scale": self.hub.scale,
                        "fps": self.hub.fps, "height": self.hub.target_h,
                        "fps_max": self.hub.FPS_MAX,
                        "height_steps": list(self.hub.HEIGHT_STEPS)})
        return True

    def on_pad_rumble(self, large, small):
        """游戏让手柄震动时，把强度转发给手机（手机跟着震）。"""
        sender = self.pad_sender
        if sender is None:
            return
        try:
            sender({"t": "rumble", "l": round(large, 2), "r": round(small, 2)})
        except Exception:
            pass

    def broadcast(self, obj):
        for sender in list(self.senders):
            try:
                sender(obj)
            except Exception:
                pass

    def watch_display(self):
        while not self.stopping.is_set():
            try:
                if not self.display_present():
                    log("虚拟显示器不见了，正在重建 ...")
                    self.rebuild_display()
            except Exception as exc:
                log("重建虚拟显示器失败:", exc)
            self.stopping.wait(3)

    # -- capture resilience ------------------------------------------------
    def rebuild_capture(self):
        """The capture thread died (display unplugged / WGC session lost)."""
        quality, scale, fps = self.hub.quality, self.hub.scale, self.hub.fps
        target_h = self.hub.target_h
        turbo = bool(self.hub.turbo)
        try:
            self.hub.stop()
        except Exception:
            pass
        time.sleep(0.3)
        try:
            monitors = vdd.enum_monitors()
        except Exception:
            monitors = []
        if not monitors and self.controller.mode == "mirror":
            log("检测不到活动显示器，改用虚拟显示器继续投屏")
            try:
                self.controller = DisplayController("extend", "right")
                self.controller.start()
            except Exception as exc:
                log("创建虚拟显示器失败:", exc)
        self.hub = FrameHub(self.controller, quality=quality, scale=scale, fps=fps,
                            target_h=target_h)
        self.hub.start()
        if turbo:
            try:
                self.hub.set_turbo(True)
            except Exception:
                pass
        try:
            self.input.set_rect(self.controller.monitor()["rect"])
        except Exception:
            pass

    def watch_capture(self):
        while not self.stopping.is_set():
            try:
                if not self.hub.is_alive():
                    log("采集线程已退出，重建采集 ...")
                    self.rebuild_capture()
            except Exception as exc:
                log("重建采集失败:", exc)
            self.stopping.wait(5)

    https_port = 0
    auth = None

    def stats(self):
        mon = self.controller.monitor()
        return {
            "mode": self.controller.mode,
            "device": mon["device"],
            "rect": mon["rect"],
                "capture_index": self.controller.capture_index,
            "capture_backend": self.hub.backend,
            "encode_ms": round(self.hub.encode_ms, 2),
            "fps_target": self.hub.fps,
            "fps_max": self.hub.FPS_MAX,
            "height": self.hub.target_h,
            "turbo": bool(self.hub.turbo),
            "quality": self.hub.quality,
            "scale": self.hub.scale,
            "frames": self.hub.frames_pushed,
            "clients": self.clients_active,
            "uptime": int(time.time() - self.started),
            "error": self.hub.last_error,
            "client": self.client_state,
            "lan_url": self.lan_url,
            "https_port": self.https_port,
            "auth": (self.auth.status() if getattr(self, "auth", None) else
                     {"enabled": False}),
            "audio": self.audio.state(),
            "input": {"count": self.input_count, "last": self.input_last},
            "pad": self.pad.status(),
            "input_rect": getattr(self.input, "rect", None),
        }

    def status(self):
        return {"ok": True, **self.stats()}


class DiscoveryResponder(threading.Thread):
    """局域网 UDP 发现：手机 App 广播一句，主机回自己的端口，手机就不用输 IP 了。"""

    def __init__(self, listen_port, answer_port, host_name):
        super().__init__(daemon=True, name="discovery")
        self.listen_port = listen_port
        self.answer_port = answer_port
        self.host_name = host_name
        self.stop_flag = threading.Event()

    def run(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("0.0.0.0", self.listen_port))
        except OSError as exc:
            log("UDP 发现端口不可用:", exc)
            return
        sock.settimeout(0.5)
        log("局域网自动发现已就绪 (UDP %d)，手机 App 不用再手输 IP" % self.listen_port)
        while not self.stop_flag.is_set():
            try:
                data, addr = sock.recvfrom(256)
            except socket.timeout:
                continue
            except OSError:
                break
            if data.startswith(b"DSH-PHONE-MONITOR"):
                reply = json.dumps({"name": self.host_name, "port": self.answer_port}).encode()
                try:
                    sock.sendto(reply, addr)
                except OSError:
                    pass
        try:
            sock.close()
        except Exception:
            pass

    def stop(self):
        self.stop_flag.set()


def make_server(app, host, port, ca_path=None):
    handler = type("BoundViewerHandler", (ViewerHandler,),
                   {"app": app, "ca_path": ca_path})
    httpd = ThreadingHTTPServer((host, port), handler)
    httpd.daemon_threads = True
    return httpd


def main(argv=None):
    parser = argparse.ArgumentParser(description="手机变副屏 - 主机端")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--mode", default="mirror", choices=["extend", "mirror"],
                        help="mirror=把主机桌面原样投到手机（默认）; extend=新建一块虚拟扩展屏")
    parser.add_argument("--height", type=int, default=0,
                        help="输出高度（0=原始分辨率；720/1080/1440/1600/2160 等）")
    parser.add_argument("--quality", type=int, default=60)
    parser.add_argument("--scale", type=float, default=1.0)
    parser.add_argument("--fps", type=int, default=30)
    parser.add_argument("--no-auth", action="store_true",
                        help="关掉配对鉴权（同一局域网里谁都能连，不建议）")
    parser.add_argument("--pair-code", default="",
                        help="固定配对码（默认每次启动随机生成 6 位）")
    parser.add_argument("--https", action="store_true", default=True,
                        help="额外开一个 HTTPS 端口（默认开；iPhone 的麦克风/传感器需要 https）")
    parser.add_argument("--no-https", action="store_true",
                        help="关掉 HTTPS 端口（只留 http）")
    parser.add_argument("--https-port", type=int, default=8789,
                        help="HTTPS 端口（默认 8789；被占用会自动往后找）")
    parser.add_argument("--capture", default="auto", choices=["auto", "wgc", "gdi"],
                        help="抓屏后端：auto 自动（Win10+ 用 WGC，老系统退回 GDI）/ wgc / gdi")
    parser.add_argument("--no-usb", action="store_true", help="不自动通过 USB 连接手机")
    parser.add_argument("--no-open", action="store_true", help="自动连接时不打开手机浏览器")
    parser.add_argument("--position", default="right", choices=["right", "left"])
    args = parser.parse_args(argv)

    global CAPTURE_BACKEND
    if args.capture:
        CAPTURE_BACKEND = args.capture
    log("抓屏后端:", CAPTURE_BACKEND if CAPTURE_BACKEND != "auto" else "自动（优先 WGC）")

    host_name = socket.gethostname()
    controller = DisplayController(args.mode, args.position)
    log("正在创建虚拟显示器 ...")
    try:
        controller.start()
    except Exception as exc:
        log("创建虚拟显示器失败:", exc)
        if args.mode == "extend":
            log("退回到镜像模式（只镜像主显示器）")
            controller = DisplayController("mirror", args.position)
            controller.start()
        else:
            raise

    hub = FrameHub(controller, quality=args.quality, scale=args.scale, fps=args.fps,
                   target_h=args.height)
    hub.start()

    adb = usbmod.Adb()
    app = App(controller, hub, adb, host_name)
    app.watch_rect_thread = threading.Thread(target=app.watch_rect, daemon=True, name="rect-watch")
    app.watch_rect_thread.start()
    app.watch_display_thread = threading.Thread(target=app.watch_display, daemon=True, name="display-watch")
    app.watch_display_thread.start()
    app.watch_capture_thread = threading.Thread(target=app.watch_capture, daemon=True, name="capture-watch")
    app.watch_capture_thread.start()

    # 无人值守（显示器断电/无头）时别让系统休眠或关屏
    try:
        ES_CONTINUOUS = 0x80000000
        ES_SYSTEM_REQUIRED = 0x00000001
        ES_DISPLAY_REQUIRED = 0x00000002
        ctypes.WinDLL("kernel32").SetThreadExecutionState(
            ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED)
        log("已阻止系统休眠/关屏（无显示器时也能持续投屏）")
    except Exception:
        pass

    # 上次如果在触控板模式下被强杀，鼠标加速可能还关着，这里补还原
    try:
        if mouse.pointer_tuning.recover():
            log("已还原系统的鼠标加速设置（上次退出时没来得及还原）")
    except Exception:
        pass

    # 配对鉴权（数据线/本机回环直接放行，局域网要配对）
    try:
        app.auth = authmod.Auth(os.path.join(BASE_DIR, ".auth"),
                                enabled=not args.no_auth,
                                fixed_code=args.pair_code or None)
    except Exception as exc:
        log("[!] 鉴权初始化失败，本次不启用:", exc)
        app.auth = None

    lan_ips = usbmod.lan_addresses()
    if lan_ips:
        app.lan_url = "http://%s:%d/" % (lan_ips[0], args.port)

    # HTTPS（给 iPhone / iPad 用：iOS 只在 https 下才给麦克风和传感器权限）
    https_ctx = None
    ca_path = None
    if args.https and not args.no_https:
        try:
            import ssl
            import certs as certmod
            cert_dir = os.path.join(BASE_DIR, ".certs")
            ca_path, crt, key, _changed = certmod.ensure(cert_dir)
            https_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            https_ctx.load_cert_chain(crt, key)
            https_ctx.minimum_version = ssl.TLSVersion.TLSv1_2
            info = certmod.describe(cert_dir)
            log("HTTPS 证书就绪（有效期到 %s）" % info.get("expires"))
        except Exception as exc:
            https_ctx = None
            log("[!] HTTPS 没起来:", exc)

    ca_for_handler = ca_path
    httpd = make_server(app, args.host, args.port, ca_path=ca_for_handler)
    log("服务已启动")
    log("  本机浏览:      http://127.0.0.1:%d/" % args.port)
    for addr in usbmod.lan_addresses():
        log("  局域网(Wi-Fi): http://%s:%d/" % (addr, args.port))
    log("  USB(数据线):   http://127.0.0.1:%d/  (adb reverse 自动完成)" % args.port)
    if app.auth is not None and app.auth.enabled:
        log("")
        log("  * 配对码: %s   （手机第一次用 Wi-Fi 连接时要输这个）" % app.auth.code)
        log("    数据线连接不用输；输错 6 次锁 1 分钟；换手机/清缓存要重新配")
        log("    忘了可以双击「查看配对码.cmd」，或者重启一次（会重新生成）")
        log("")
    else:
        log("  [!] 配对鉴权已关闭：同一局域网里的设备不用配对就能连")

    httpsd = None
    https_port = args.https_port
    if https_ctx is not None:
        # 端口可能被别的软件占了，自动往后让几个
        for attempt in range(8):
            try:
                httpsd = make_server(app, args.host, https_port, ca_path=ca_for_handler)
                break
            except OSError as exc:
                log("  HTTPS 端口 %d 用不了（%s），换下一个试试" % (https_port, exc))
                httpsd = None
                https_port += 2
        try:
            if httpsd is None:
                raise OSError("没有可用端口")
            httpsd.socket = https_ctx.wrap_socket(httpsd.socket, server_side=True)
            threading.Thread(target=httpsd.serve_forever, kwargs={"poll_interval": 0.3},
                             daemon=True, name="https-server").start()
            app.https_port = https_port
            log("  HTTPS(给 iPhone): https://127.0.0.1:%d/" % https_port)
            for addr in usbmod.lan_addresses():
                log("  HTTPS(局域网):    https://%s:%d/" % (addr, https_port))
            log("  根证书下载:       https://<上面任意地址>/ca.crt  （也可以 http://<IP>:8787/ca.crt）")
            log("  （iPhone 先装根证书并信任，麦克风/陀螺仪才允许用）")
        except Exception as exc:
            httpsd = None
            log("[!] HTTPS 端口 %d 监听失败:" % args.https_port, exc)
    log("  模式: %s, 画质 %d, 缩放 %.2f, 目标帧率 %d"
        % (args.mode, hub.quality, hub.scale, hub.fps))

    discovery = DiscoveryResponder(8788, args.port, host_name)
    discovery.start()

    watcher = None
    if not args.no_usb and adb.available:
        url = None if args.no_open else "http://127.0.0.1:%d/" % args.port
        watcher = usbmod.UsbWatcher(args.port, adb, url=url,
                                    on_device=lambda s: log("手机已连接 (USB):", s))
        watcher.start()
        log("已开启 USB 自动连接: 插上数据线后手机会自动打开看板页面")
    elif not adb.available:
        log("未找到 adb.exe，USB 自动连接不可用（Wi-Fi 仍可使用）")

    try:
        httpd.serve_forever(poll_interval=0.3)
    except KeyboardInterrupt:
        pass
    finally:
        log("正在退出 ...")
        app.stopping.set()
        try:
            mouse.pointer_tuning.restore()
        except Exception:
            pass
        if watcher:
            watcher.stop()
        try:
            app.audio.shutdown()
        except Exception:
            pass
        try:
            app.pad.close()
        except Exception:
            pass
        hub.stop()
        time.sleep(0.2)
        controller.stop()
        try:
            httpd.shutdown()
        except Exception:
            pass
        if httpsd is not None:
            try:
                httpsd.shutdown()
            except Exception:
                pass
        log("已清理虚拟显示器，服务结束")


if __name__ == "__main__":
    main()