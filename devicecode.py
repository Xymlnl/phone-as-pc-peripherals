# -*- coding: utf-8 -*-
"""设备代码：把 "IP:端口" 编成一段好念好输的短码。

格式：PM-XXXXX-XXXXX（12 个字符，忽略大小写和横线也能输）
  - 去掉 PM 前缀是 10 个 base32 字符 = 6 字节 = IPv4(4) + 端口(2)
  - 例：192.0.2.123:8787 -> PM-XXXXX-XXXXX

设计目的：手机 App 打开就能输入这一串「设备代码」+「配对码」直接连电脑，
不用非要在同一个 Wi-Fi 里靠广播发现（那套跨网就不行）。

解码在手机端用 JS 实现（同样用 base32 字母表 A-Z2-7），
这里只做编码/校验。
"""
import base64
import socket
import struct

PREFIX = "PM"
_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"


def encode(ip: str, port: int) -> str:
    raw = socket.inet_aton(ip) + struct.pack(">H", int(port))
    b32 = base64.b32encode(raw).decode("ascii").rstrip("=")
    b32 = b32[:10]
    return "%s-%s-%s" % (PREFIX, b32[:5], b32[5:])


def decode(code: str):
    """设备代码 -> (ip, port)；格式不对返回 None。"""
    t = "".join(ch for ch in str(code or "").upper() if ch.isalnum())
    if t.startswith(PREFIX):
        t = t[len(PREFIX):]
    if len(t) != 10:
        return None
    if any(ch not in _ALPHABET for ch in t):
        return None
    try:
        raw = base64.b32decode(t + "======")
    except Exception:
        return None
    if len(raw) != 6:
        return None
    ip = ".".join(str(b) for b in raw[:4])
    port = struct.unpack(">H", raw[4:6])[0]
    if port < 1 or port > 65535:
        return None
    return ip, port


if __name__ == "__main__":
    import sys
    for a in sys.argv[1:]:
        print(a, "->", decode(a))
    c = encode("192.0.2.123", 8787)
    print("示例:", c, "->", decode(c))
