"""手机副屏 · 后台守护进程

插上数据线就自动开工：
  1. 等 adb 看到手机
  2. 如果主机端服务没在跑，就把它拉起来（默认镜像模式，不动你的桌面布局）
  3. adb reverse 把手机 127.0.0.1:8787 映射到主机
  4. 在手机上打开看板页面

平时是隐藏运行的，不需要任何权限；关掉它就不会再自动启动。
"""
from __future__ import annotations

import os
import socket
import subprocess
import threading
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import usb as usbmod  # noqa: E402

HTTPS_PORT = int(os.environ.get("PHONE_MONITOR_HTTPS_PORT", "8789"))
PORT = int(os.environ.get("PHONE_MONITOR_PORT", "8787"))
MODE = os.environ.get("PHONE_MONITOR_MODE", "mirror")
LOG = os.path.join(HERE, "agent.log")


def log(*args):
    line = time.strftime("[%Y-%m-%d %H:%M:%S] ") + " ".join(str(a) for a in args)
    try:
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except Exception:
        pass


def port_open(port, timeout=0.4):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False


def acquire_single_instance_lock():
    """只允许一个守护进程；用本地端口当锁，进程退出时自动释放。"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", PORT + 3))
        sock.listen(1)
        return sock
    except OSError:
        return None


def python_for_server():
    """Prefer the venv interpreter (it has Pillow + windows-capture)."""
    candidates = [
        # 自带的便携运行时优先（Win7 免安装版就靠它）
        os.path.join(HERE, "runtime", "python", "pythonw.exe"),
        os.path.join(HERE, "runtime", "python", "python.exe"),
        os.path.join(HERE, ".venv", "Scripts", "pythonw.exe"),
        os.path.join(HERE, ".venv", "Scripts", "python.exe"),
        sys.executable,
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    return "python"


class Agent:
    def __init__(self):
        self.adb = usbmod.Adb()
        self.server_proc = None
        self.last_device_time = 0.0
        self.last_adb_refresh = 0.0
        self.started_at = time.time()
        self.ever_saw_device = False
        self.opened_for = set()
        self.log_path = os.path.join(HERE, "server.log")

    # -- server process ----------------------------------------------------
    def start_server(self):
        if self.server_proc and self.server_proc.poll() is None:
            return
        py = python_for_server()
        args = [py, os.path.join(HERE, "server.py"), "--port", str(PORT), "--mode", MODE]
        # 多开一个 HTTPS 端口：iPhone 上麦克风/传感器必须走 https
        if not os.environ.get("PHONE_MONITOR_NO_HTTPS"):
            args += ["--https", "--https-port", str(HTTPS_PORT)]
        creation = 0x08000000  # CREATE_NO_WINDOW
        log("启动服务:", " ".join(args))
        with open(self.log_path, "ab") as out:
            self.server_proc = subprocess.Popen(args, cwd=HERE, stdout=out,
                                                stderr=subprocess.STDOUT,
                                                creationflags=creation)
        deadline = time.time() + 25
        while time.time() < deadline:
            if port_open(PORT):
                log("服务已就绪 http://127.0.0.1:%d/" % PORT)
                return True
            if self.server_proc.poll() is not None:
                log("服务启动失败，退出码", self.server_proc.returncode)
                return False
            time.sleep(0.4)
        log("服务启动超时")
        return False

    def stop_server(self):
        if self.server_proc and self.server_proc.poll() is None:
            log("停止服务")
            try:
                self.server_proc.terminate()
                self.server_proc.wait(timeout=6)
            except Exception:
                try:
                    self.server_proc.kill()
                except Exception:
                    pass
        self.server_proc = None

    # -- phone side --------------------------------------------------------
    def handle_device(self, serial):
        url = "http://127.0.0.1:%d/" % PORT
        restarted = False
        if not port_open(PORT):
            if not self.start_server():
                return
            restarted = True
        # adb reverse 是跟着 adb server 会话走的，server 起来 / adb 重启后都要重设
        code, out, _ = self.adb.run("-s", serial, "reverse", "--list")
        if "tcp:%d" % PORT not in (out or ""):
            if not self.adb.reverse(serial, PORT):
                log("adb reverse 失败:", serial)
                return
            restarted = True
        first = serial not in self.opened_for
        if not first and not restarted:
            return
        self.adb.wake(serial)
        ok = self.adb.open_viewer(serial, url)
        log("已在手机打开副屏:", serial, "ok=", ok, ("(重启后重新连接)" if restarted else ""))
        self.opened_for.add(serial)
        # 常亮/横屏不影响出画面，放到后台做，省 1~2 秒
        threading.Thread(target=self._post_setup, args=(serial,), daemon=True).start()

    def _post_setup(self, serial):
        try:
            self.adb.keep_screen_on(serial)
            self.adb.rotate_landscape(serial)
        except Exception:
            pass

    def forget(self, serial):
        self.opened_for.discard(serial)

    def refresh_adb(self):
        """Windows 已经枚举到手机、但 adb 看不到时（常见于开机后），重启 adb 服务即可。"""
        log("adb 看不到手机，重启 adb 服务重试 ...")
        try:
            self.adb.run("kill-server", timeout=10)
            time.sleep(0.8)
            self.adb.run("start-server", timeout=15)
            time.sleep(1.0)
        except Exception as exc:
            log("重启 adb 失败:", exc)

    # -- main loop ---------------------------------------------------------
    def run(self):
        log("守护进程启动 (端口 %d, 模式 %s)" % (PORT, MODE))
        # 开机就把服务起好：这样不插数据线、只用 Wi-Fi 也能连
        if not port_open(PORT):
            self.start_server()
        while True:
            try:
                # 服务挂了（崩了/被杀了）随时拉起来，不依赖手机在不在
                if not port_open(PORT):
                    log("服务未在运行，重新拉起 ...")
                    self.start_server()

                serials = self.adb.online_serials() if self.adb.available else []
                # Wi-Fi 调试用的 IP:端口 设备不参与自动连接，避免干扰
                usb_serials = [s for s in serials if ":" not in s]
                if usb_serials:
                    self.last_device_time = time.time()
                    self.ever_saw_device = True
                    self.last_adb_refresh = 0.0
                    for serial in usb_serials:
                        self.handle_device(serial)
                    for gone in list(self.opened_for):
                        if gone not in serials:
                            self.forget(gone)
                else:
                    # Windows 里手机可能已经枚举了，但 adb 服务状态坏了（开机后很常见）。
                    # 开机前 5 分钟、或者本来连着却突然掉了，才去 reconnect / 重启 adb，
                    # 避免手机真的没插时每十几秒折腾一次 adb 影响别的工具。
                    now = time.time()
                    may_heal = (now - self.started_at < 300) or self.ever_saw_device
                    if may_heal and now - self.last_device_time > 4 and now - self.last_adb_refresh > 15:
                        self.last_adb_refresh = now
                        self.adb.run("reconnect", timeout=8)
                        if not self.adb.online_serials():
                            self.refresh_adb()
            except Exception as exc:  # keep the agent alive no matter what
                log("循环异常:", exc)
            time.sleep(1.0)


if __name__ == "__main__":
    lock = acquire_single_instance_lock()
    if lock is None:
        log("已经有一个守护进程在运行，本进程退出")
        sys.exit(0)
    try:
        Agent().run()
    finally:
        try:
            lock.close()
        except Exception:
            pass