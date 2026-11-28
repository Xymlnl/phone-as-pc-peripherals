"""Sort the desktop icons by name (Windows' own collation) and lay them out.

Windows' desktop list view does not expose "sort" through plain messages, so we
read every item's name, sort with CompareStringEx (the same collation Explorer
uses, including pinyin order for Chinese names) and then place each icon on a
column-major grid.
"""
import ctypes
import ctypes.wintypes as w
import sys

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

LVM_GETITEMCOUNT = 0x1000 + 4
LVM_GETITEMTEXTW = 0x1000 + 115
LVM_SETITEMPOSITION = 0x1000 + 15
LVM_REDRAWITEMS = 0x1000 + 21
LVIF_TEXT = 0x0001
GWL_STYLE = -16
LVS_AUTOARRANGE = 0x0100
PROCESS_VM_OPERATION = 0x0008
PROCESS_VM_READ = 0x0010
PROCESS_VM_WRITE = 0x0020
MEM_COMMIT = 0x1000
MEM_RESERVE = 0x2000
MEM_RELEASE = 0x8000
PAGE_READWRITE = 0x04
LOCALE_NAME_USER_DEFAULT = None
CSTR_LESS_THAN = 1
CSTR_EQUAL = 2
CSTR_GREATER_THAN = 3

user32.FindWindowW.restype = w.HWND
user32.FindWindowW.argtypes = [w.LPCWSTR, w.LPCWSTR]
user32.FindWindowExW.restype = w.HWND
user32.FindWindowExW.argtypes = [w.HWND, w.HWND, w.LPCWSTR, w.LPCWSTR]
user32.SendMessageW.restype = ctypes.c_ssize_t
user32.SendMessageW.argtypes = [w.HWND, ctypes.c_uint, ctypes.c_size_t, ctypes.c_size_t]
user32.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
user32.GetWindowLongW.restype = ctypes.c_long
user32.SetWindowLongW.argtypes = [w.HWND, ctypes.c_int, ctypes.c_long]

kernel32.OpenProcess.restype = w.HANDLE
kernel32.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
kernel32.VirtualAllocEx.restype = ctypes.c_void_p
kernel32.VirtualAllocEx.argtypes = [w.HANDLE, ctypes.c_void_p, ctypes.c_size_t, w.DWORD, w.DWORD]
kernel32.VirtualFreeEx.argtypes = [w.HANDLE, ctypes.c_void_p, ctypes.c_size_t, w.DWORD]
kernel32.WriteProcessMemory.argtypes = [w.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                        ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
kernel32.ReadProcessMemory.argtypes = [w.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                       ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
kernel32.CloseHandle.argtypes = [w.HANDLE]
kernel32.CompareStringEx.restype = ctypes.c_int
kernel32.CompareStringEx.argtypes = [w.LPCWSTR, w.DWORD, w.LPCWSTR, ctypes.c_int,
                                     w.LPCWSTR, ctypes.c_int, ctypes.c_void_p,
                                     ctypes.c_void_p, ctypes.c_void_p]


class LVITEMW(ctypes.Structure):
    _fields_ = [
        ("mask", w.UINT),
        ("iItem", ctypes.c_int),
        ("iSubItem", ctypes.c_int),
        ("state", w.UINT),
        ("stateMask", w.UINT),
        ("pszText", ctypes.c_void_p),
        ("cchTextMax", ctypes.c_int),
        ("iImage", ctypes.c_int),
        ("lParam", ctypes.c_ssize_t),
        ("iIndent", ctypes.c_int),
        ("iGroupId", ctypes.c_int),
        ("cColumns", w.UINT),
        ("puColumns", ctypes.c_void_p),
        ("piColFmt", ctypes.c_void_p),
        ("iGroup", ctypes.c_int),
    ]


def find_desktop_listview():
    progman = user32.FindWindowW("Progman", None)
    views = []
    if progman:
        v = user32.FindWindowExW(progman, None, "SHELLDLL_DefView", None)
        if v:
            views.append(v)
    hwnd = None
    while True:
        hwnd = user32.FindWindowExW(None, hwnd, "WorkerW", None)
        if not hwnd:
            break
        v = user32.FindWindowExW(hwnd, None, "SHELLDLL_DefView", None)
        if v and v not in views:
            views.append(v)
    for view in views:
        lv = user32.FindWindowExW(view, None, "SysListView32", None)
        if lv:
            return lv
    return None


class RemoteMemory:
    def __init__(self, hwnd):
        pid = w.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        self.hproc = kernel32.OpenProcess(
            PROCESS_VM_OPERATION | PROCESS_VM_READ | PROCESS_VM_WRITE, False, pid.value)
        if not self.hproc:
            raise RuntimeError("OpenProcess 失败")
        self.chunks = []

    def alloc(self, size):
        addr = kernel32.VirtualAllocEx(self.hproc, None, size,
                                       MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE)
        if not addr:
            raise RuntimeError("VirtualAllocEx 失败")
        self.chunks.append(addr)
        return addr

    def write(self, addr, data):
        got = ctypes.c_size_t(0)
        buf = ctypes.create_string_buffer(data, len(data))
        kernel32.WriteProcessMemory(self.hproc, ctypes.c_void_p(addr), buf, len(data),
                                    ctypes.byref(got))

    def read(self, addr, size):
        buf = ctypes.create_string_buffer(size)
        got = ctypes.c_size_t(0)
        kernel32.ReadProcessMemory(self.hproc, ctypes.c_void_p(addr), buf, size,
                                   ctypes.byref(got))
        return buf.raw[:got.value]

    def close(self):
        for addr in self.chunks:
            kernel32.VirtualFreeEx(self.hproc, ctypes.c_void_p(addr), 0, MEM_RELEASE)
        kernel32.CloseHandle(self.hproc)


def item_names(lv):
    count = int(user32.SendMessageW(lv, LVM_GETITEMCOUNT, 0, 0))
    rmem = RemoteMemory(lv)
    try:
        item_size = ctypes.sizeof(LVITEMW)
        item_addr = rmem.alloc(item_size)
        text_addr = rmem.alloc(1024)
        names = []
        for i in range(count):
            item = LVITEMW()
            item.mask = LVIF_TEXT
            item.iItem = i
            item.iSubItem = 0
            item.pszText = ctypes.c_void_p(text_addr)
            item.cchTextMax = 512
            rmem.write(item_addr, bytes(item))
            user32.SendMessageW(lv, LVM_GETITEMTEXTW, i, item_addr)
            raw = rmem.read(text_addr, 1024)
            text = raw.decode("utf-16-le", errors="replace").split("\x00")[0]
            names.append(text)
        return names
    finally:
        rmem.close()


def _cmp(a, b):
    r = kernel32.CompareStringEx(LOCALE_NAME_USER_DEFAULT, 0, a, -1, b, -1, None, None, None)
    if r == 0:
        return (a > b) - (a < b)
    return r - CSTR_EQUAL


def sort_and_place(lv, origin=(14, 2), step=(76, 100), rows=None):
    names = item_names(lv)
    count = len(names)
    if not count:
        return []
    if rows is None:
        # how many rows fit: desktop height / step
        rows = 10
    order = None
    # Windows 自带的排序规则（中文按拼音），和资源管理器一致
    import functools
    index = sorted(range(count), key=functools.cmp_to_key(lambda i, j: _cmp(names[i], names[j])))

    style = user32.GetWindowLongW(lv, GWL_STYLE) & 0xFFFFFFFF
    if style & LVS_AUTOARRANGE:
        user32.SetWindowLongW(lv, GWL_STYLE, style & ~LVS_AUTOARRANGE)

    placed = []
    for slot, item_index in enumerate(index):
        col = slot // rows
        row = slot % rows
        x = origin[0] + col * step[0]
        y = origin[1] + row * step[1]
        lparam = ((y & 0xFFFF) << 16) | (x & 0xFFFF)
        user32.SendMessageW(lv, LVM_SETITEMPOSITION, item_index, lparam)
        placed.append((item_index, names[item_index], (x, y)))
    user32.SendMessageW(lv, LVM_REDRAWITEMS, 0, count - 1)
    return placed


def main():
    lv = find_desktop_listview()
    if not lv:
        print("找不到桌面图标视图")
        return 1
    count = int(user32.SendMessageW(lv, LVM_GETITEMCOUNT, 0, 0))
    print("图标数量:", count)
    placed = sort_and_place(lv)
    print("按名称（Windows 排序规则）整理完成：")
    for idx, name, pos in placed:
        print("  %-40s -> %s" % (name, pos))
    return 0


if __name__ == "__main__":
    sys.exit(main())