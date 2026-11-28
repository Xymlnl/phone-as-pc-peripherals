"""Fast screen-region capture for Windows (GDI BitBlt into a DIB section).

No third-party binaries are required: kernel32/gdi32 through ctypes plus
Pillow for the JPEG encoding.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import time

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

    def grab(self, x, y, w, h) -> Image.Image:
        self._ensure(w, h)
        ok = gdi32.BitBlt(self._memdc, 0, 0, w, h, self._srcdc, x, y,
                          SRCCOPY | CAPTUREBLT)
        if not ok:
            ok = gdi32.BitBlt(self._memdc, 0, 0, w, h, self._srcdc, x, y, SRCCOPY)
        if not ok:
            raise RuntimeError("BitBlt 失败")
        raw = ctypes.string_at(self._bits, w * h * 4)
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