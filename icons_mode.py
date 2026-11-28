"""Toggle/observe the desktop icon arrangement settings."""
import ctypes
import ctypes.wintypes as w
import sys

sys.path.insert(0, __file__.rsplit("\\", 1)[0])

from arrange_icons import find_desktop_listview, count, LVS_AUTOARRANGE, GWL_STYLE

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.GetWindowLongW.restype = ctypes.c_long


def main():
    action = sys.argv[1] if len(sys.argv) > 1 else "show"
    lv = find_desktop_listview()
    if not lv:
        print("找不到桌面图标视图")
        return 1
    style = user32.GetWindowLongW(lv, GWL_STYLE) & 0xFFFFFFFF
    auto = bool(style & LVS_AUTOARRANGE)
    print("图标数量: %d, 自动排列: %s" % (count(lv), "开" if auto else "关"))
    if action == "on" and not auto:
        user32.SetWindowLongW(lv, GWL_STYLE, style | LVS_AUTOARRANGE)
        print("已打开自动排列")
    elif action == "off" and auto:
        user32.SetWindowLongW(lv, GWL_STYLE, style & ~LVS_AUTOARRANGE)
        print("已关闭自动排列（之后你拖动图标的位置会被记住）")
    elif action not in ("on", "off", "show"):
        print("用法: icons_mode.py [show|on|off]")
    return 0


if __name__ == "__main__":
    sys.exit(main())