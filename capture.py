"""Fast screen-region capture for Windows (GDI BitBlt into a DIB section).

No third-party binaries are required: kernel32/gdi32 through ctypes plus
Pillow for the JPEG encoding.

This is also the fallback backend for systems without Windows Graphics
Capture (Windows 7 / 8 / 8.1 / old Win10 builds): ``GdiCapture`` exposes the
same interface as ``wgc.WgcCapture`` so server.py can swap them freely.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import threading
import time

import numpy as np
from PIL import Image

gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)
try:
    shcore = ctypes.WinDLL("shcore", use_last_error=True)
    shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
except Exception:
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass

SRCCOPY = 0x00CC0020
CAPTUREBLT = 0x40000000
DIB_RGB_COLORS = 0
BI_RGB = 0


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateDIBSection.restype = wintypes.HBITMAP
gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.POINTER(BITMAPINFO),
                                   wintypes.UINT, ctypes.POINTER(ctypes.c_void_p),
                                   wintypes.HANDLE, wintypes.DWORD]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.BitBlt.restype = wintypes.BOOL
gdi32.BitBlt.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                         ctypes.c_int, wintypes.HDC, ctypes.c_int, ctypes.c_int,
                         wintypes.DWORD]
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wintypes.HDC]
user32.GetDC.restype = wintypes.HDC
user32.GetDC.argtypes = [wintypes.HWND]
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]


# ---- 鼠标指针画进画面（GDI 的 BitBlt 不含光标）------------------------------
DI_NORMAL = 0x0003
CURSOR_SHOWING = 0x0001


class CURSORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD),
                ("flags", wintypes.DWORD),
                ("hCursor", wintypes.HANDLE),
                ("ptScreenPos", wintypes.POINT)]


user32.GetCursorInfo.argtypes = [ctypes.POINTER(CURSORINFO)]
user32.DrawIconEx.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int,
                              wintypes.HANDLE, ctypes.c_int, ctypes.c_int,
                              wintypes.UINT, wintypes.HANDLE, wintypes.UINT]
user32.DrawIconEx.restype = wintypes.BOOL


def draw_cursor(hdc, origin_x, origin_y):
    """把当前光标画到 *hdc* 上（坐标按屏幕坐标减 origin）。失败就算了。"""
    ci = CURSORINFO()
    ci.cbSize = ctypes.sizeof(CURSORINFO)
    if not user32.GetCursorInfo(ctypes.byref(ci)):
        return
    if not (ci.flags & CURSOR_SHOWING) or not ci.hCursor:
        return
    hx = ci.ptScreenPos.x - origin_x
    hy = ci.ptScreenPos.y - origin_y
    try:
        user32.DrawIconEx(hdc, hx, hy, ci.hCursor, 0, 0, 0, None, DI_NORMAL)
    except Exception:
        pass


class ScreenCapture:
    """Reusable capture surface for a fixed region."""

    def __init__(self):
        self._srcdc = None
        self._memdc = None
        self._bmp = None
        self._bits = None
        self._size = None
        self._buf = None

    def _ensure(self, w, h):
        if self._size == (w, h):
            return
        self.release()
        self._srcdc = user32.GetDC(None)
        if not self._srcdc:
            raise RuntimeError("GetDC 失败")
        self._memdc = gdi32.CreateCompatibleDC(self._srcdc)
        if not self._memdc:
            raise RuntimeError("CreateCompatibleDC 失败")
        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = w
        bmi.bmiHeader.biHeight = -h  # top-down
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = BI_RGB
        bits = ctypes.c_void_p()
        self._bmp = gdi32.CreateDIBSection(self._srcdc, ctypes.byref(bmi),
                                           DIB_RGB_COLORS, ctypes.byref(bits), None, 0)
        if not self._bmp:
            raise RuntimeError("CreateDIBSection 失败")
        gdi32.SelectObject(self._memdc, self._bmp)
        self._bits = bits
        self._size = (w, h)

    def grab_raw(self, x, y, w, h, cursor=False) -> bytes:
        """抓一块屏幕，直接给原始 BGRX 字节（省掉 PIL 转换，抓屏线程用）。"""
        self._ensure(w, h)
        ok = gdi32.BitBlt(self._memdc, 0, 0, w, h, self._srcdc, x, y,
                          SRCCOPY | CAPTUREBLT)
        if not ok:
            ok = gdi32.BitBlt(self._memdc, 0, 0, w, h, self._srcdc, x, y, SRCCOPY)
        if not ok:
            raise RuntimeError("BitBlt 失败")
        if cursor:
            draw_cursor(self._memdc, x, y)
        return ctypes.string_at(self._bits, w * h * 4)

    def grab(self, x, y, w, h, cursor=False) -> Image.Image:
        raw = self.grab_raw(x, y, w, h, cursor=cursor)
        return Image.frombuffer("RGB", (w, h), raw, "raw", "BGRX", 0, 1)

    def grab_jpeg(self, x, y, w, h, quality=60, scale=1.0, gray=False) -> bytes:
        img = self.grab(x, y, w, h)
        if scale and scale != 1.0:
            nw, nh = max(2, int(w * scale)), max(2, int(h * scale))
            img = img.resize((nw, nh), Image.BILINEAR)
        if gray:
            img = img.convert("L")
        import io
        buf = io.BytesIO()
        if gray:
            img.save(buf, "JPEG", quality=quality, optimize=False)
        else:
            img.save(buf, "JPEG", quality=quality, subsampling=2, optimize=False)
        return buf.getvalue()

    def release(self):
        if self._bmp:
            gdi32.DeleteObject(self._bmp)
            self._bmp = None
        if self._memdc:
            gdi32.DeleteDC(self._memdc)
            self._memdc = None
        if self._srcdc:
            user32.ReleaseDC(None, self._srcdc)
            self._srcdc = None
        self._size = None


# ---------------------------------------------------------------------------
# 跟 wgc.WgcCapture 一模一样的接口，只是底下用 GDI
# ---------------------------------------------------------------------------
class GdiCapture:
    """GDI 版抓屏后端：给没有 Windows Graphics Capture 的系统（Win7/8/8.1）用。

    接口与 ``wgc.WgcCapture`` 完全一致：
        cap = GdiCapture(monitor_index, cursor_capture=True).start()
        cap.copy_policy = callable          # 返回 False 就跳过这一帧
        seq, w, h, arr = cap.wait_frame(last_seq, timeout=0.25)
        cap.closed / cap.stop()
    """

    def __init__(self, monitor_index: int = 1, cursor_capture: bool = True,
                 fps: float = 30.0):
        self.monitor_index = monitor_index
        self.cursor_capture = cursor_capture
        self.fps = max(1.0, float(fps))
        self.copy_policy = None
        self._scr = None
        self._thread = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._latest = None          # (w, h, ndarray BGRA)
        self._seq = 0
        self._closed = False
        self._rect = None
        self._error = None

    # -- lifecycle ---------------------------------------------------------
    def start(self):
        from vdd import enum_monitors   # 避免模块级循环导入

        monitors = enum_monitors()
        if not monitors:
            raise RuntimeError("枚举不到显示器")
        index = int(self.monitor_index or 1) - 1
        if index < 0 or index >= len(monitors):
            index = next((i for i, m in enumerate(monitors) if m["primary"]), 0)
        self._rect = monitors[index]["rect"]
        if not self._rect or self._rect[2] <= 0 or self._rect[3] <= 0:
            raise RuntimeError("显示器尺寸异常: %r" % (self._rect,))

        self._scr = ScreenCapture()
        # 先抓一帧确认能用，失败直接抛给上层重试
        probe = self._scr.grab(*self._rect)
        del probe

        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True,
                                        name="gdi-capture")
        self._thread.start()
        return self

    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def error(self):
        return self._error

    def stop(self):
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=1.5)
        self._thread = None
        if self._scr is not None:
            try:
                self._scr.release()
            except Exception:
                pass
            self._scr = None

    # -- capture thread ----------------------------------------------------
    def _run(self):
        x, y, w, h = self._rect
        next_at = time.perf_counter()
        while not self._stop.is_set():
            # 每轮重新算：调度器可以在运行中改 self.fps（跟着目标帧率走）
            interval = 1.0 / max(1.0, float(self.fps))
            now = time.perf_counter()
            if now < next_at:
                time.sleep(min(0.05, next_at - now))
                continue
            next_at = max(next_at + interval, now)
            policy = self.copy_policy
            if policy is not None:
                try:
                    if not policy():
                        # 没人看的时候降低采样率，省 CPU
                        time.sleep(0.05)
                        next_at = time.perf_counter()
                        continue
                except Exception:
                    pass
            try:
                raw = self._scr.grab_raw(x, y, w, h, cursor=self.cursor_capture)
            except Exception as exc:
                self._error = str(exc)
                time.sleep(0.2)
                continue
            arr = np.frombuffer(raw, dtype=np.uint8).reshape(h, w, 4)
            with self._lock:
                self._latest = (w, h, arr)
                self._seq += 1
            self._error = None
        self._closed = True

    # -- reading -----------------------------------------------------------
    @property
    def seq(self) -> int:
        with self._lock:
            return self._seq

    @property
    def size(self):
        with self._lock:
            if self._latest:
                return self._latest[0], self._latest[1]
        return None

    def latest(self):
        with self._lock:
            if self._latest is None:
                return None
            w, h, arr = self._latest
            return self._seq, w, h, arr

    def wait_frame(self, since_seq: int, timeout: float = 1.0):
        deadline = time.time() + timeout
        while True:
            with self._lock:
                if self._seq > since_seq and self._latest is not None:
                    w, h, arr = self._latest
                    return self._seq, w, h, arr
            if self._stop.is_set():
                return None
            if time.time() >= deadline:
                return None
            time.sleep(0.004)