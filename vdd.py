"""Control the already-installed Parsec Virtual Display Driver (VDD 0.45).

The driver is a UMDF/IddCx indirect-display driver.  It exposes a private
device interface (00b41627-04c4-429e-a26e-0265cf50c8fa) that accepts a few
IO control codes:

    VDD_IOCTL_ADD    0x0022E004   in: 32 bytes, out: uint32 index (0..15)
    VDD_IOCTL_REMOVE 0x0022A008   in: 4 bytes index
    VDD_IOCTL_UPDATE 0x0022A00C   keep-alive, must be sent every ~200 ms
    VDD_IOCTL_VERSION 0x0022E010  returns driver version (45 => 0.45)

If the keep-alive stops for about one second the driver removes every
virtual monitor it created, so a background thread takes care of it.

Nothing in here needs administrator rights: the INF grants
"Everyone: GRGW" on the device object.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import threading
import time

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)

GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
OPEN_EXISTING = 3
FILE_SHARE_READ = 1
FILE_SHARE_WRITE = 2
FILE_FLAG_OVERLAPPED = 0x40000000

ERROR_IO_PENDING = 997

IOCTL_ADD = 0x0022E004
IOCTL_REMOVE = 0x0022A008
IOCTL_UPDATE = 0x0022A00C
IOCTL_VERSION = 0x0022E010

VDD_INTERFACE_GUID = "00b41627-04c4-429e-a26e-0265cf50c8fa"

# display mode flags
DM_PELS = 0x00040000 | 0x00080000
DM_POSITION = 0x00000020
DM_DISPLAYFREQUENCY = 0x00400000
DM_BITSPERPEL = 0x00020000

CDS_UPDATEREGISTRY = 0x00000001
CDS_TEST = 0x00000002
ENUM_CURRENT_SETTINGS = 0xFFFFFFFF
EDS_RAWMODE = 0x00000002

QDC_ONLY_ACTIVE_PATHS = 0x00000002

MONITORINFOF_PRIMARY = 0x00000001
DISPLAY_DEVICE_ATTACHED_TO_DESKTOP = 0x00000001
DISPLAY_DEVICE_MIRRORING_DRIVER = 0x00000008


class OVERLAPPED(ctypes.Structure):
    _fields_ = [
        ("Internal", ctypes.c_void_p),
        ("InternalHigh", ctypes.c_void_p),
        ("Offset", wintypes.DWORD),
        ("OffsetHigh", wintypes.DWORD),
        ("hEvent", wintypes.HANDLE),
    ]


class POINTL(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class DEVMODEW(ctypes.Structure):
    _fields_ = [
        ("dmDeviceName", wintypes.WCHAR * 32),
        ("dmSpecVersion", wintypes.WORD),
        ("dmDriverVersion", wintypes.WORD),
        ("dmSize", wintypes.WORD),
        ("dmDriverExtra", wintypes.WORD),
        ("dmFields", wintypes.DWORD),
        ("dmPosition", POINTL),
        ("dmDisplayOrientation", wintypes.DWORD),
        ("dmDisplayFixedOutput", wintypes.DWORD),
        ("dmColor", wintypes.SHORT),
        ("dmDuplex", wintypes.SHORT),
        ("dmYResolution", wintypes.SHORT),
        ("dmTTOption", wintypes.SHORT),
        ("dmCollate", wintypes.SHORT),
        ("dmFormName", wintypes.WCHAR * 32),
        ("dmLogPixels", wintypes.WORD),
        ("dmBitsPerPel", wintypes.DWORD),
        ("dmPelsWidth", wintypes.DWORD),
        ("dmPelsHeight", wintypes.DWORD),
        ("dmDisplayFlags", wintypes.DWORD),
        ("dmDisplayFrequency", wintypes.DWORD),
        ("dmICMMethod", wintypes.DWORD),
        ("dmICMIntent", wintypes.DWORD),
        ("dmMediaType", wintypes.DWORD),
        ("dmDitherType", wintypes.DWORD),
        ("dmReserved1", wintypes.DWORD),
        ("dmReserved2", wintypes.DWORD),
        ("dmPanningWidth", wintypes.DWORD),
        ("dmPanningHeight", wintypes.DWORD),
    ]


class DISPLAY_DEVICEW(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("DeviceName", wintypes.WCHAR * 32),
        ("DeviceString", wintypes.WCHAR * 128),
        ("StateFlags", wintypes.DWORD),
        ("DeviceID", wintypes.WCHAR * 128),
        ("DeviceKey", wintypes.WCHAR * 128),
    ]


class RECT(ctypes.Structure):
    _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                ("right", wintypes.LONG), ("bottom", wintypes.LONG)]


class MONITORINFOEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", RECT),
        ("rcWork", RECT),
        ("dwFlags", wintypes.DWORD),
        ("szDevice", wintypes.WCHAR * 32),
    ]


# ---- prototypes -----------------------------------------------------------
k32.CreateFileW.restype = wintypes.HANDLE
k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                            ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
                            wintypes.HANDLE]
k32.DeviceIoControl.restype = wintypes.BOOL
k32.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p,
                                wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                ctypes.POINTER(wintypes.DWORD),
                                ctypes.POINTER(OVERLAPPED)]
k32.GetOverlappedResultEx.restype = wintypes.BOOL
k32.GetOverlappedResultEx.argtypes = [wintypes.HANDLE, ctypes.POINTER(OVERLAPPED),
                                      ctypes.POINTER(wintypes.DWORD), wintypes.DWORD,
                                      wintypes.BOOL]
k32.CancelIoEx.restype = wintypes.BOOL
k32.CancelIoEx.argtypes = [wintypes.HANDLE, ctypes.POINTER(OVERLAPPED)]
k32.CreateEventW.restype = wintypes.HANDLE
k32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL,
                             wintypes.LPCWSTR]
k32.CloseHandle.argtypes = [wintypes.HANDLE]

user32.EnumDisplayDevicesW.restype = wintypes.BOOL
user32.EnumDisplayDevicesW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD,
                                       ctypes.POINTER(DISPLAY_DEVICEW), wintypes.DWORD]
user32.EnumDisplaySettingsW.restype = wintypes.BOOL
user32.EnumDisplaySettingsW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD,
                                        ctypes.POINTER(DEVMODEW)]
user32.ChangeDisplaySettingsExW.restype = wintypes.LONG
user32.ChangeDisplaySettingsExW.argtypes = [wintypes.LPCWSTR,
                                            ctypes.POINTER(DEVMODEW),
                                            wintypes.HWND, wintypes.DWORD,
                                            ctypes.c_void_p]

MONITORENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR,
                                     wintypes.HDC, ctypes.POINTER(RECT),
                                     wintypes.LPARAM)
user32.EnumDisplayMonitors.restype = wintypes.BOOL
user32.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.c_void_p,
                                       MONITORENUMPROC, wintypes.LPARAM]
user32.GetMonitorInfoW.restype = wintypes.BOOL
user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFOEXW)]


def _device_path():
    return "\\\\?\\ROOT#DISPLAY#0001#{%s}" % VDD_INTERFACE_GUID


def enum_display_devices():
    out = []
    i = 0
    while True:
        dd = DISPLAY_DEVICEW()
        dd.cb = ctypes.sizeof(dd)
        if not user32.EnumDisplayDevicesW(None, i, ctypes.byref(dd), 0):
            break
        out.append(dd)
        i += 1
    return out


def enum_monitors():
    """-> list of dicts {device, rect, primary}"""
    result = []

    def cb(hmon, hdc, lprect, lparam):
        mi = MONITORINFOEXW()
        mi.cbSize = ctypes.sizeof(mi)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            r = mi.rcMonitor
            result.append({
                "device": mi.szDevice,
                "rect": (r.left, r.top, r.right - r.left, r.bottom - r.top),
                "primary": bool(mi.dwFlags & MONITORINFOF_PRIMARY),
            })
        return True

    proc = MONITORENUMPROC(cb)
    user32.EnumDisplayMonitors(None, None, proc, 0)
    return result


class VddError(RuntimeError):
    pass


class VirtualDisplay:
    """Adds / removes one virtual monitor and keeps it alive."""

    def __init__(self):
        self._handle = None
        self._keepalive_stop = threading.Event()
        self._thread = None
        self.index = None
        self.device_name = None

    # -- low level ---------------------------------------------------------
    def open(self):
        if self._handle:
            return
        path = _device_path()
        h = k32.CreateFileW(path,
                            GENERIC_READ | GENERIC_WRITE,
                            FILE_SHARE_READ | FILE_SHARE_WRITE,
                            None, OPEN_EXISTING, FILE_FLAG_OVERLAPPED, None)
        if not h or h == wintypes.HANDLE(-1).value:
            raise VddError("无法打开 Parsec VDD 设备 (error %d)。"
                           "请确认已安装 Parsec Virtual Display Driver。" % ctypes.get_last_error())
        self._handle = h

    def _ioctl(self, code, in_bytes=b"", out_size=4, timeout_ms=5000):
        if not self._handle:
            self.open()
        in_buf = ctypes.create_string_buffer(in_bytes, max(len(in_bytes), 1))
        out_buf = ctypes.create_string_buffer(out_size)
        returned = wintypes.DWORD(0)
        ov = OVERLAPPED()
        ov.hEvent = k32.CreateEventW(None, True, False, None)
        ok = k32.DeviceIoControl(self._handle, code,
                                 ctypes.cast(in_buf, ctypes.c_void_p), len(in_bytes),
                                 ctypes.cast(out_buf, ctypes.c_void_p), out_size,
                                 ctypes.byref(returned), ctypes.byref(ov))
        err = ctypes.get_last_error()
        if ok:
            k32.CloseHandle(ov.hEvent)
            return out_buf.raw[:out_size]
        if err != ERROR_IO_PENDING:
            k32.CloseHandle(ov.hEvent)
            raise VddError("DeviceIoControl 0x%08X 失败: error %d" % (code, err))
        if not k32.GetOverlappedResultEx(self._handle, ctypes.byref(ov),
                                         ctypes.byref(returned), timeout_ms, False):
            err2 = ctypes.get_last_error()
            k32.CancelIoEx(self._handle, ctypes.byref(ov))
            k32.GetOverlappedResultEx(self._handle, ctypes.byref(ov),
                                      ctypes.byref(returned), 5000, True)
            k32.CloseHandle(ov.hEvent)
            raise VddError("DeviceIoControl 0x%08X 超时: error %d" % (code, err2))
        data = out_buf.raw[:max(returned.value, out_size)]
        k32.CloseHandle(ov.hEvent)
        return data

    def version(self):
        data = self._ioctl(IOCTL_VERSION, b"\0" * 32, 4)
        return int.from_bytes(data[:4], "little")

    # -- public ------------------------------------------------------------
    def _remove_index(self, index):
        try:
            self._ioctl(IOCTL_REMOVE, int(index).to_bytes(4, "little") + b"\0" * 28, 4, timeout_ms=2000)
        except Exception:
            pass

    def _attached(self):
        return [d for d in enum_display_devices()
                if "Parsec" in d.DeviceID
                and (d.StateFlags & DISPLAY_DEVICE_ATTACHED_TO_DESKTOP)]

    def _wait_clean(self, timeout=4.0):
        """Wait until no leftover Parsec monitor is attached any more."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            if not self._attached():
                return True
            time.sleep(0.2)
        for index in range(4):
            self._remove_index(index)
            time.sleep(0.3)
        time.sleep(0.8)
        return not self._attached()

    def add(self, width, height, fps=60, position="right"):
        """Adds a monitor, sets its mode & position, returns monitor dict."""
        self.open()
        self._wait_clean()

        last_error = None
        for attempt in range(3):
            try:
                data = self._ioctl(IOCTL_ADD, b"\0" * 32, 4)
            except VddError as exc:
                last_error = str(exc)
                time.sleep(1.2)
                continue
            self.index = int.from_bytes(data[:4], "little")
            self._start_keepalive()

            attached = None
            deadline = time.time() + 4.0
            while time.time() < deadline:
                found = self._attached()
                if found:
                    attached = found[0]
                    break
                time.sleep(0.1)
            if attached:
                self.device_name = attached.DeviceName
                break
            last_error = "第 %d 次创建后 4 秒内显示器未出现" % (attempt + 1)
            self._remove_index(self.index)
            time.sleep(1.5)
        if not self.device_name:
            raise VddError("无法创建虚拟显示器 (%s)。请确认 Parsec 虚拟显示器驱动正常工作。"
                           % (last_error or "未知原因"))

        self.set_mode(width, height, fps, position)
        return self.monitor()

    def set_mode(self, width, height, fps=60, position="right"):
        dev = self.device_name
        dm = DEVMODEW()
        dm.dmSize = ctypes.sizeof(DEVMODEW)
        if not user32.EnumDisplaySettingsW(dev, ENUM_CURRENT_SETTINGS, ctypes.byref(dm)):
            if not user32.EnumDisplaySettingsW(dev, 0, ctypes.byref(dm)):
                raise VddError("无法读取虚拟显示器当前模式")

        dm.dmPelsWidth = width
        dm.dmPelsHeight = height
        dm.dmBitsPerPel = 32
        dm.dmDisplayFrequency = fps
        dm.dmFields = DM_PELS | DM_BITSPERPEL | DM_DISPLAYFREQUENCY

        primary = next((m for m in enum_monitors() if m["primary"]), None)
        if primary:
            px, py, pw, ph = primary["rect"]
            if position == "right":
                dm.dmPosition.x, dm.dmPosition.y = px + pw, py
            elif position == "left":
                dm.dmPosition.x, dm.dmPosition.y = px - width, py
            elif position == "above":
                dm.dmPosition.x, dm.dmPosition.y = px, py - height
            else:
                dm.dmPosition.x, dm.dmPosition.y = px + pw, py
            dm.dmFields |= DM_POSITION

        rc = user32.ChangeDisplaySettingsExW(dev, ctypes.byref(dm), None,
                                             CDS_UPDATEREGISTRY, None)
        if rc != 0:
            # retry without frequency (some virtual modes refuse it)
            dm.dmFields &= ~DM_DISPLAYFREQUENCY
            rc = user32.ChangeDisplaySettingsExW(dev, ctypes.byref(dm), None,
                                                 CDS_UPDATEREGISTRY, None)
        if rc != 0:
            raise VddError("设置虚拟显示器分辨率失败 (code %d): %dx%d" % (rc, width, height))
        time.sleep(0.3)

    def monitor(self):
        """Current monitor dict for the virtual display."""
        for m in enum_monitors():
            if m["device"] == self.device_name:
                return m
        raise VddError("找不到虚拟显示器 %s" % self.device_name)

    def _start_keepalive(self):
        if self._thread:
            return

        def run():
            while not self._keepalive_stop.is_set():
                try:
                    self._ioctl(IOCTL_UPDATE, b"\0" * 32, 4, timeout_ms=1000)
                except Exception:
                    pass
                self._keepalive_stop.wait(0.2)

        self._thread = threading.Thread(target=run, name="vdd-keepalive", daemon=True)
        self._thread.start()

    def remove(self):
        self._keepalive_stop.set()
        if self._thread:
            self._thread.join(timeout=2)
            self._thread = None
        if self._handle:
            if self.index is not None:
                try:
                    self._remove_index(self.index)
                except Exception:
                    pass
            k32.CloseHandle(self._handle)
            self._handle = None
        self.device_name = None
        self.index = None

    def __del__(self):
        try:
            self.remove()
        except Exception:
            pass