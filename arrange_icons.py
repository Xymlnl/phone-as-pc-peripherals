"""Tidy up the Windows desktop icons.

Arranges the desktop list view into its default grid, and can report the
current icon positions (read through a remote buffer so Explorer is never
handed a pointer from our address space).
"""
import ctypes
import ctypes.wintypes as w
import sys

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


user32.FindWindowW.restype = w.HWND
user32.FindWindowW.argtypes = [w.LPCWSTR, w.LPCWSTR]
user32.FindWindowExW.restype = w.HWND
user32.FindWindowExW.argtypes = [w.HWND, w.HWND, w.LPCWSTR, w.LPCWSTR]
user32.SendMessageW.restype = ctypes.c_ssize_t
user32.SendMessageW.argtypes = [w.HWND, ctypes.c_uint, ctypes.c_size_t, ctypes.c_size_t]
user32.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]

kernel32.OpenProcess.restype = w.HANDLE
kernel32.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
kernel32.VirtualAllocEx.restype = ctypes.c_void_p
kernel32.VirtualAllocEx.argtypes = [w.HANDLE, ctypes.c_void_p, ctypes.c_size_t, w.DWORD, w.DWORD]
kernel32.VirtualFreeEx.argtypes = [w.HANDLE, ctypes.c_void_p, ctypes.c_size_t, w.DWORD]
kernel32.ReadProcessMemory.argtypes = [w.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t,
                                       ctypes.POINTER(ctypes.c_size_t)]
kernel32.CloseHandle.argtypes = [w.HANDLE]

LVM_GETITEMCOUNT = 0x1000 + 4
LVM_ARRANGE = 0x1000 + 22
LVM_GETITEMPOSITION = 0x1000 + 16
LVM_REDRAWITEMS = 0x1000 + 21
LVA_DEFAULT = 0x0000
LVA_ALIGNLEFT = 0x0001
LVA_ALIGNTOP = 0x0002
LVA_SNAPTOGRID = 0x0005
LVS_AUTOARRANGE = 0x0100
GWL_STYLE = -16
PROCESS_VM_OPERATION = 0x0008
PROCESS_VM_READ = 0x0010
PROCESS_VM_WRITE = 0x0020
MEM_COMMIT = 0x1000
MEM_RESERVE = 0x2000
MEM_RELEASE = 0x8000
PAGE_READWRITE = 0x04


def find_desktop_listview():
    candidates = []
    progman = user32.FindWindowW("Progman", None)
    if progman:
        v = user32.FindWindowExW(progman, None, "SHELLDLL_DefView", None)
        if v:
            candidates.append(v)
    hwnd = None
    while True:
        hwnd = user32.FindWindowExW(None, hwnd, "WorkerW", None)
        if not hwnd:
            break
        v = user32.FindWindowExW(hwnd, None, "SHELLDLL_DefView", None)
        if v:
            candidates.append(v)
    for view in candidates:
        lv = user32.FindWindowExW(view, None, "SysListView32", None)
        if lv:
            return lv
    return None


def count(lv):
    return int(user32.SendMessageW(lv, LVM_GETITEMCOUNT, 0, 0))


def positions(lv):
    pid = w.DWORD(0)
    user32.GetWindowThreadProcessId(lv, ctypes.byref(pid))
    hproc = kernel32.OpenProcess(PROCESS_VM_OPERATION | PROCESS_VM_READ | PROCESS_VM_WRITE,
                                 False, pid.value)
    if not hproc:
        return None
    size = ctypes.sizeof(POINT)
    addr = kernel32.VirtualAllocEx(hproc, None, size, MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE)
    if not addr:
        kernel32.CloseHandle(hproc)
        return None
    result = []
    try:
        for index in range(count(lv)):
            user32.SendMessageW(lv, LVM_GETITEMPOSITION, index, addr)
            pt = POINT()
            got = ctypes.c_size_t(0)
            kernel32.ReadProcessMemory(hproc, ctypes.c_void_p(addr), ctypes.byref(pt), size,
                                       ctypes.byref(got))
            result.append((pt.x, pt.y))
    finally:
        kernel32.VirtualFreeEx(hproc, ctypes.c_void_p(addr), 0, MEM_RELEASE)
        kernel32.CloseHandle(hproc)
    return result


def arrange():
    lv = find_desktop_listview()
    if not lv:
        print("找不到桌面图标视图")
        return 1
    total = count(lv)
    print("桌面图标数量:", total)
    before = positions(lv) or []
    print("整理前位置(前8):", before[:8])

    style = user32.GetWindowLongW(lv, GWL_STYLE)
    user32.SetWindowLongW(lv, GWL_STYLE, style | LVS_AUTOARRANGE)
    user32.SendMessageW(lv, LVM_ARRANGE, LVA_DEFAULT, 0)
    user32.SendMessageW(lv, LVM_ARRANGE, LVA_SNAPTOGRID, 0)

    after = positions(lv) or []
    print("整理后位置(前8):", after[:8])
    if after:
        xs = sorted({p[0] for p in after})
        ys = sorted({p[1] for p in after})
        print("列数: %d, 行数: %d" % (len(xs), len(ys)))
    return 0


if __name__ == "__main__":
    sys.exit(arrange())