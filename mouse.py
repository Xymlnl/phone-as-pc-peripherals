"""Turn touch events from the phone into real mouse input (Win32 SendInput)."""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import json
import os
import time

user32 = ctypes.WinDLL("user32", use_last_error=True)

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x1000
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

ULONG_PTR = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ULONG_PTR)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


user32.SendInput.restype = wintypes.UINT
user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int
user32.GetSystemMetrics.argtypes = [ctypes.c_int]


def _send(inp: INPUT):
    user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


SPI_GETMOUSE = 0x0003
SPI_SETMOUSE = 0x0004
SPIF_UPDATEINIFILE = 0x01
SPIF_SENDCHANGE = 0x02


class PointerTuning:
    """关掉"提高指针精确度"（鼠标加速），否则相对移动会被放大得乱七八糟。

    只在触控板 / 空中鼠标这类相对移动模式下临时关掉，切回投屏模式立刻还原。
    为了防"进程被强杀导致设置回不来"，关掉时把原值写进一个小文件，
    下次服务启动 / 新客户端连上来时自动还原。
    """

    STATE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              "pointer_tuning.json")

    def __init__(self):
        self.saved = None

    def _read(self):
        arr = (ctypes.c_int * 3)()
        if user32.SystemParametersInfoW(SPI_GETMOUSE, 0, ctypes.byref(arr), 0):
            return [arr[0], arr[1], arr[2]]
        return None

    def disable_accel(self):
        if self.saved is not None:
            return True
        current = self._read()
        if current is None:
            return False
        self.saved = current
        self._save_state(current)
        target = (ctypes.c_int * 3)(0, 0, 0)
        ok = user32.SystemParametersInfoW(SPI_SETMOUSE, 0, ctypes.byref(target),
                                         SPIF_SENDCHANGE)
        return bool(ok)

    def restore(self):
        if self.saved is None:
            self.recover()          # 可能是上次进程被强杀留下的
            return
        target = (ctypes.c_int * 3)(*self.saved)
        user32.SystemParametersInfoW(SPI_SETMOUSE, 0, ctypes.byref(target), SPIF_SENDCHANGE)
        self.saved = None
        self._clear_state()

    # -- 持久化：防止强杀后设置回不去 --
    def _save_state(self, triple):
        try:
            with open(self.STATE_FILE, "w", encoding="utf-8") as fh:
                json.dump(list(triple), fh)
        except Exception:
            pass

    def _clear_state(self):
        try:
            os.remove(self.STATE_FILE)
        except Exception:
            pass

    def recover(self):
        """如果上次关掉加速后没还原（进程被强杀），启动时补还原。"""
        try:
            with open(self.STATE_FILE, "r", encoding="utf-8") as fh:
                triple = json.load(fh)
        except Exception:
            return False
        if not (isinstance(triple, list) and len(triple) == 3):
            self._clear_state()
            return False
        saved = self.saved
        self.saved = [int(v) for v in triple]
        self.restore()
        self.saved = None
        return True


pointer_tuning = PointerTuning()


def _mouse(flags, dx=0, dy=0, data=0):
    inp = INPUT()
    inp.type = INPUT_MOUSE
    inp.u.mi = MOUSEINPUT(dx, dy, data, flags, 0, 0)
    _send(inp)


class InputInjector:
    """Absolute mouse over the whole virtual desktop."""

    def __init__(self, rect):
        self.set_rect(rect)

    def set_rect(self, rect):
        self.rect = rect  # (x, y, w, h)

    def _norm(self, sx, sy):
        vx = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
        vy = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
        vw = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN) or 1
        vh = user32.GetSystemMetrics(SM_CYVIRTUALSCREEN) or 1
        nx = int(round((sx - vx) * 65535.0 / max(vw - 1, 1)))
        ny = int(round((sy - vy) * 65535.0 / max(vh - 1, 1)))
        return max(0, min(65535, nx)), max(0, min(65535, ny))

    def to_screen(self, fx, fy):
        x, y, w, h = self.rect
        return x + fx * w, y + fy * h

    def move(self, fx, fy):
        sx, sy = self.to_screen(fx, fy)
        nx, ny = self._norm(sx, sy)
        _mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, nx, ny)

    def click(self, fx, fy, button="left"):
        down = MOUSEEVENTF_LEFTDOWN if button == "left" else MOUSEEVENTF_RIGHTDOWN
        up = MOUSEEVENTF_LEFTUP if button == "left" else MOUSEEVENTF_RIGHTUP
        self.move(fx, fy)
        time.sleep(0.01)
        _mouse(down)
        time.sleep(0.02)
        _mouse(up)

    def left_down(self):
        _mouse(MOUSEEVENTF_LEFTDOWN)

    def left_up(self):
        _mouse(MOUSEEVENTF_LEFTUP)

    def right_down(self):
        _mouse(MOUSEEVENTF_RIGHTDOWN)

    def right_up(self):
        _mouse(MOUSEEVENTF_RIGHTUP)

    def wheel(self, delta):
        _mouse(MOUSEEVENTF_WHEEL, 0, 0, int(delta))

    def hwheel(self, delta):
        _mouse(MOUSEEVENTF_HWHEEL, 0, 0, int(delta))

    # -- relative move (trackpad / air mouse) --------------------------
    def position(self):
        pt = wintypes.POINT()
        if user32.GetCursorPos(ctypes.byref(pt)):
            return pt.x, pt.y
        return None

    def move_rel(self, dx, dy):
        """Relative move in pixels; fractional parts are accumulated.

        优先用 SetCursorPos：绝对像素定位，跟手且不受"提高指针精确度"影响；
        SetCursorPos 被挡（某些全屏游戏 / 高权限窗口）时退回 SendInput。
        """
        fx = getattr(self, "_relx", 0.0) + float(dx)
        fy = getattr(self, "_rely", 0.0) + float(dy)
        ix, iy = int(fx), int(fy)
        self._relx = fx - ix
        self._rely = fy - iy
        if not (ix or iy):
            return
        pos = self.position()
        if pos is not None and user32.SetCursorPos(pos[0] + ix, pos[1] + iy):
            return
        _mouse(MOUSEEVENTF_MOVE, ix, iy)

    def button(self, name, action="click"):
        if name == "middle":
            down, up = MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP
        elif name == "right":
            down, up = MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP
        else:
            down, up = MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP
        if action == "down":
            _mouse(down)
        elif action == "up":
            _mouse(up)
        elif action == "dclick":
            _mouse(down)
            _mouse(up)
            time.sleep(0.04)
            _mouse(down)
            _mouse(up)
        else:
            _mouse(down)
            _mouse(up)

    def drag(self, steps):
        """Press the left button while moving; steps = [(dx, dy), ...]."""
        self.button("left", "down")
        try:
            for dx, dy in steps:
                self.move_rel(dx, dy)
                time.sleep(0.01)
        finally:
            self.button("left", "up")

    # -- keyboard ------------------------------------------------------
    VK_BY_NAME = {
        "ctrl": 0x11, "control": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B,
        "esc": 0x1B, "escape": 0x1B, "tab": 0x09, "enter": 0x0D, "return": 0x0D,
        "space": 0x20, "backspace": 0x08, "delete": 0x2E, "del": 0x2E,
        "insert": 0x2D, "home": 0x24, "end": 0x23, "pgup": 0x21, "pgdn": 0x22,
        "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
        "capslock": 0x14, "printscreen": 0x2C, "pause": 0x13,
        "f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73, "f5": 0x74, "f6": 0x75,
        "f7": 0x76, "f8": 0x77, "f9": 0x78, "f10": 0x79, "f11": 0x7A, "f12": 0x7B,
        "volume_mute": 0xAD, "volume_down": 0xAE, "volume_up": 0xAF,
        "media_next": 0xB0, "media_prev": 0xB1, "media_stop": 0xB2, "media_play": 0xB3,
        "browser_back": 0xA6, "browser_forward": 0xA7, "browser_refresh": 0xA8,
    }

    def vk(self, name_or_code):
        if isinstance(name_or_code, int):
            return name_or_code
        key = str(name_or_code).lower()
        if key in self.VK_BY_NAME:
            return self.VK_BY_NAME[key]
        # 字母 / 数字：直接按虚拟键码算
        if len(key) == 1:
            ch = key.upper()
            if "A" <= ch <= "Z":
                return 0x41 + (ord(ch) - ord("A"))
            if "0" <= ch <= "9":
                return 0x30 + (ord(ch) - ord("0"))
        return None

    def key_down(self, name):
        code = self.vk(name)
        if code:
            self._vk_event(code, True)

    def key_up(self, name):
        code = self.vk(name)
        if code:
            self._vk_event(code, False)

    def key_tap(self, name):
        code = self.vk(name)
        if code:
            self._vk_event(code, True)
            time.sleep(0.02)
            self._vk_event(code, False)

    def key_combo(self, parts):
        """Press several keys together, e.g. ['ctrl', 'shift', 'esc']."""
        codes = [c for c in (self.vk(p) for p in parts) if c]
        if not codes:
            return
        for code in codes:
            self._vk_event(code, True)
            time.sleep(0.008)
        for code in reversed(codes):
            self._vk_event(code, False)
            time.sleep(0.008)

    def _vk_event(self, code, down):
        inp = INPUT()
        inp.type = INPUT_KEYBOARD
        flags = 0 if down else KEYEVENTF_KEYUP
        if code in (0x5B, 0x5C, 0x2D, 0x2E, 0x24, 0x23, 0x21, 0x22, 0x25, 0x26, 0x27, 0x28,
                    0xAD, 0xAE, 0xAF, 0xB0, 0xB1, 0xB2, 0xB3, 0xA6, 0xA7, 0xA8):
            flags |= KEYEVENTF_EXTENDEDKEY
        inp.u.ki = KEYBDINPUT(code, 0, flags, 0, 0)
        _send(inp)

    def type_text(self, text: str):
        for ch in text:
            code = ord(ch)
            if code > 0xFFFF:
                continue
            inp = INPUT()
            inp.type = INPUT_KEYBOARD
            inp.u.ki = KEYBDINPUT(0, code, KEYEVENTF_UNICODE, 0, 0)
            _send(inp)
            inp = INPUT()
            inp.type = INPUT_KEYBOARD
            inp.u.ki = KEYBDINPUT(0, code, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0, 0)
            _send(inp)
            time.sleep(0.002)

    def press(self, vk: int):
        inp = INPUT()
        inp.type = INPUT_KEYBOARD
        inp.u.ki = KEYBDINPUT(vk, 0, 0, 0, 0)
        _send(inp)
        time.sleep(0.02)
        inp = INPUT()
        inp.type = INPUT_KEYBOARD
        inp.u.ki = KEYBDINPUT(vk, 0, KEYEVENTF_KEYUP, 0, 0)
        _send(inp)