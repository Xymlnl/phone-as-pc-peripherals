"""虚拟 Xbox 360 手柄（ViGEmBus）。

需要先装 ViGEmBus 驱动（这是内核驱动，安装要管理员权限，只能由用户点一下安装包）。
驱动 + vgamepad 都在的情况下，手机上按的按钮就是真正的 Xbox 手柄输入，
游戏里的震动也会回传到手机（手机跟着震）。

没有驱动时 available=False，客户端会退回"键盘映射"模式。
"""
from __future__ import annotations

import sys
import threading
import time

try:
    import vgamepad as vg
except Exception as exc:  # 驱动/依赖没装好
    vg = None
    _IMPORT_ERROR = str(exc)
else:
    _IMPORT_ERROR = None

BUTTONS = {
    "a": "XUSB_GAMEPAD_A",
    "b": "XUSB_GAMEPAD_B",
    "x": "XUSB_GAMEPAD_X",
    "y": "XUSB_GAMEPAD_Y",
    "lb": "XUSB_GAMEPAD_LEFT_SHOULDER",
    "rb": "XUSB_GAMEPAD_RIGHT_SHOULDER",
    "back": "XUSB_GAMEPAD_BACK",
    "start": "XUSB_GAMEPAD_START",
    "ls": "XUSB_GAMEPAD_LEFT_THUMB",
    "rs": "XUSB_GAMEPAD_RIGHT_THUMB",
    "up": "XUSB_GAMEPAD_DPAD_UP",
    "down": "XUSB_GAMEPAD_DPAD_DOWN",
    "left": "XUSB_GAMEPAD_DPAD_LEFT",
    "right": "XUSB_GAMEPAD_DPAD_RIGHT",
}


def _log(*args):
    print("[pad]", *args, file=sys.stderr, flush=True)


def driver_installed() -> bool:
    """ViGEmBus 驱动服务是否存在。"""
    try:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                r"SYSTEM\CurrentControlSet\Services\ViGEmBus"):
                return True
        except OSError:
            return False
    except Exception:
        return False


class VirtualPad:
    """一个虚拟 Xbox 360 手柄；线程安全，按 60Hz 节流更新。"""

    def __init__(self, on_rumble=None):
        self.on_rumble = on_rumble
        self.pad = None
        self.lock = threading.RLock()
        self.thread = None
        self.running = False
        self.state = {
            "buttons": {}, "lx": 0.0, "ly": 0.0, "rx": 0.0, "ry": 0.0,
            "lt": 0.0, "rt": 0.0,
        }
        self.dirty = True
        self._dirty = threading.Event()
        self._dirty.set()
        self.error = None
        self.rumble = [0.0, 0.0]

    # -- lifecycle ---------------------------------------------------------
    def available(self) -> bool:
        return vg is not None and driver_installed()

    def status(self) -> dict:
        return {
            "available": self.available(),
            "open": self.pad is not None,
            "driver": driver_installed(),
            "lib": vg is not None,
            "error": self.error or _IMPORT_ERROR,
            "rumble": list(self.rumble),
        }

    def open(self) -> bool:
        if self.pad is not None:
            return True
        if vg is None:
            self.error = "缺少 vgamepad 模块"
            return False
        if not driver_installed():
            self.error = "没装 ViGEmBus 驱动"
            return False
        try:
            self.pad = vg.VX360Gamepad()
            try:
                self.pad.register_notification(RumbleNotify(self))
            except Exception as exc:
                _log("注册震动回调失败(不影响手柄):", exc)
        except Exception as exc:
            self.error = "创建虚拟手柄失败: %s" % exc
            self.pad = None
            return False
        self.running = True
        try:
            # 新建的手柄初值不是零（XInput 可能读到 -10% 的漂移），
            # 先推一个微小值再归零，强制驱动刷新一次报告。
            self.pad.reset()
            self.pad.update()
            self.pad.left_joystick_float(x_value_float=0.03, y_value_float=0.03)
            self.pad.right_joystick_float(x_value_float=0.03, y_value_float=0.03)
            self.pad.update()
            self.pad.left_joystick_float(x_value_float=0.0, y_value_float=0.0)
            self.pad.right_joystick_float(x_value_float=0.0, y_value_float=0.0)
            self.pad.update()
        except Exception:
            pass
        self.dirty = True
        try:
            self._push()
        except Exception:
            pass
        if self.thread is not None and self.thread.is_alive():
            return True          # 上一次的推送线程还活着，别起第二个
        self.running = True
        self.thread = threading.Thread(target=self._loop, daemon=True, name="pad-loop")
        self.thread.start()
        _log("虚拟 Xbox 360 手柄已创建")
        return True

    def close(self):
        self.running = False
        t = self.thread
        self.thread = None
        # 如果是推送线程自己出错了走进来，join 自己会抛 RuntimeError
        if t is not None and t is not threading.current_thread():
            try:
                t.join(timeout=0.6)
            except Exception:
                pass
        self._teardown()

    def _teardown(self):
        """把驱动侧的手柄还回去（不 join 线程，谁调都安全）。"""
        with self.lock:
            pad = self.pad
            self.pad = None
        if pad is not None:
            try:
                pad.reset()
                pad.update()
            except Exception:
                pass
            try:
                pad.unregister_notification()
            except Exception:
                pass
        self.rumble = [0.0, 0.0]
        self.dirty = True

    # -- input -------------------------------------------------------------
    def apply(self, st: dict):
        with self.lock:
            if "b" in st and isinstance(st["b"], dict):
                self.state["buttons"] = {k: bool(v) for k, v in st["b"].items()}
            for key in ("lx", "ly", "rx", "ry"):
                if key in st:
                    self.state[key] = max(-1.0, min(1.0, float(st[key])))
            for key in ("lt", "rt"):
                if key in st:
                    self.state[key] = max(0.0, min(1.0, float(st[key])))
        self._mark_dirty()

    def _mark_dirty(self):
        self.dirty = True
        self._dirty.set()

    def reset(self):
        with self.lock:
            self.state = {"buttons": {}, "lx": 0.0, "ly": 0.0, "rx": 0.0,
                          "ry": 0.0, "lt": 0.0, "rt": 0.0}
        self._mark_dirty()

    def _loop(self):
        try:
            while self.running:
                self._dirty.wait(0.2)
                # 顺序很关键：先清标志、再读状态推送。
                # 旧写法（先推、后清）会在两步之间丢掉刚到的输入，
                # 表现出来就是"松手了手柄还按着"。
                self._dirty.clear()
                if not self.running:
                    break
                self.dirty = False
                try:
                    self._push()
                except Exception as exc:
                    _log("推送异常:", exc)
                time.sleep(0.004)
        finally:
            self._teardown()

    def _push(self):
        with self.lock:
            pad = self.pad
            if pad is None:
                return
            st = {
                "buttons": dict(self.state["buttons"]),
                "lx": self.state["lx"], "ly": self.state["ly"],
                "rx": self.state["rx"], "ry": self.state["ry"],
                "lt": self.state["lt"], "rt": self.state["rt"],
            }
        try:
            for name, attr in BUTTONS.items():
                on = st["buttons"].get(name, False)
                code = getattr(vg.XUSB_BUTTON, attr, None)
                if code is None:
                    continue
                if on:
                    pad.press_button(button=code)
                else:
                    pad.release_button(button=code)
            # 客户端里 ly/ry 正数=往上，vgamepad 也是正数=上，直接传即可
            pad.left_joystick_float(x_value_float=st["lx"], y_value_float=st["ly"])
            pad.right_joystick_float(x_value_float=st["rx"], y_value_float=st["ry"])
            pad.left_trigger_float(value_float=st["lt"])
            pad.right_trigger_float(value_float=st["rt"])
            pad.update()
        except Exception as exc:
            self.error = "更新手柄失败: %s" % exc
            _log("更新手柄失败:", exc)
            # 这里跑在手柄自己的线程上，直接 close() 会 join 自己；
            # 只置标志，让 _loop 退出后由 finally 里的 _teardown 收尾。
            self.running = False


class RumbleNotify:
    """vgamepad 的震动回调（用的是具名类，方便排查）。"""

    def __init__(self, owner: VirtualPad):
        self.owner = owner

    def __call__(self, client, target, large_motor, small_motor, led_number, user_data):
        large = max(0.0, min(1.0, (large_motor or 0) / 255.0))
        small = max(0.0, min(1.0, (small_motor or 0) / 255.0))
        self.owner.rumble = [large, small]
        cb = self.owner.on_rumble
        if cb is not None:
            try:
                cb(large, small)
            except Exception:
                pass


_shared = None


def shared(on_rumble=None) -> VirtualPad:
    global _shared
    if _shared is None:
        _shared = VirtualPad(on_rumble)
    elif on_rumble is not None:
        _shared.on_rumble = on_rumble
    return _shared