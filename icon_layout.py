"""桌面图标布局：保存 / 恢复 / 按名称整理

用法:
    python icon_layout.py save      # 把当前图标位置存到 desktop_icons.json
    python icon_layout.py restore   # 按 json 里的位置摆回去
    python icon_layout.py list      # 看看当前每个图标在哪
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as w
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from arrange_icons_by_name import (find_desktop_listview, item_names, _cmp,
                                   LVM_GETITEMCOUNT, LVM_SETITEMPOSITION,
                                   LVM_REDRAWITEMS, GWL_STYLE, LVS_AUTOARRANGE,
                                   user32)

LAYOUT_FILE = os.path.join(HERE, "desktop_icons.json")


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


def read_positions(lv):
    """LVM_GETITEMPOSITION needs a pointer inside Explorer, use a remote buffer."""
    import struct
    from arrange_icons import positions as raw_positions
    return raw_positions(lv)


def save_layout():
    lv = find_desktop_listview()
    if not lv:
        print("找不到桌面图标视图")
        return 1
    names = item_names(lv)
    pos = read_positions(lv) or []
    items = []
    for name, (x, y) in zip(names, pos):
        items.append({"name": name, "x": x, "y": y})
    with open(LAYOUT_FILE, "w", encoding="utf-8") as fh:
        json.dump({"items": items}, fh, ensure_ascii=False, indent=2)
    print("已保存 %d 个图标的位置 -> %s" % (len(items), LAYOUT_FILE))
    return 0


def restore_layout():
    if not os.path.exists(LAYOUT_FILE):
        print("还没有保存过布局，先运行 save")
        return 1
    with open(LAYOUT_FILE, encoding="utf-8") as fh:
        data = json.load(fh)
    wanted = {it["name"]: (it["x"], it["y"]) for it in data.get("items", [])}
    lv = find_desktop_listview()
    if not lv:
        print("找不到桌面图标视图")
        return 1
    names = item_names(lv)
    count = int(user32.SendMessageW(lv, LVM_GETITEMCOUNT, 0, 0))

    style = user32.GetWindowLongW(lv, GWL_STYLE) & 0xFFFFFFFF
    if style & LVS_AUTOARRANGE:
        user32.SetWindowLongW(lv, GWL_STYLE, style & ~LVS_AUTOARRANGE)

    done = 0
    for index, name in enumerate(names):
        target = wanted.get(name)
        if not target:
            continue
        x, y = target
        lparam = ((y & 0xFFFF) << 16) | (x & 0xFFFF)
        user32.SendMessageW(lv, LVM_SETITEMPOSITION, index, lparam)
        done += 1
    user32.SendMessageW(lv, LVM_REDRAWITEMS, 0, max(0, count - 1))
    print("已按保存的布局摆回 %d 个图标" % done)
    return 0


def list_layout():
    lv = find_desktop_listview()
    if not lv:
        print("找不到桌面图标视图")
        return 1
    names = item_names(lv)
    pos = read_positions(lv) or []
    for name, p in zip(names, pos):
        print("%-40s %s" % (name, p))
    return 0


def main():
    action = sys.argv[1] if len(sys.argv) > 1 else "list"
    if action == "save":
        return save_layout()
    if action == "restore":
        return restore_layout()
    if action == "list":
        return list_layout()
    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main())
