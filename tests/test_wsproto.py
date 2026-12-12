# -*- coding: utf-8 -*-
"""wsproto 协议健壮性自测：掩码、帧长、控制帧、分片、Origin。"""
import io
import os
import socket
import sys
import threading
import time

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import wsproto  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  [OK] " if cond else "  [XX] ") + name + (("  " + extra) if extra else ""))
    if not cond:
        FAILS.append(name)


class FakeHandler:
    """最小 handshake 用的假 handler。"""

    def __init__(self, headers):
        self.headers = headers
        self.wfile = io.BytesIO()
        self.status = None

    def send_response(self, code, msg=None):
        self.status = code

    def send_header(self, k, v):
        pass

    def end_headers(self):
        pass

    def send_error(self, code, msg=None):
        self.status = code


def raw_frame(opcode, payload=b"", fin=True, mask=True, rsv=0, force_len=None):
    b0 = (0x80 if fin else 0) | (rsv << 4) | opcode
    n = len(payload) if force_len is None else force_len
    out = bytearray([b0])
    mbit = 0x80 if mask else 0
    if n < 126:
        out.append(mbit | n)
    elif n < 65536:
        out.append(mbit | 126)
        out += n.to_bytes(2, "big")
    else:
        out.append(mbit | 127)
        out += n.to_bytes(8, "big")
    if mask:
        key = b"\x11\x22\x33\x44"
        out += key
        out += bytes(payload[i] ^ key[i % 4] for i in range(len(payload)))
    else:
        out += payload
    return bytes(out)


class Pipe:
    """把一段字节喂给 WSConnection，然后收结果。"""

    def __init__(self, data):
        self.r, self.w = socket.socketpair()
        self.w.sendall(data)
        self.w.shutdown(socket.SHUT_WR)
        rf = self.r.makefile("rb")
        self.conn = wsproto.WSConnection(rf, io.BytesIO(), self.r)

    def recv(self, timeout=0.3):
        return self.conn.recv(timeout)

    def close(self):
        try:
            self.r.close()
            self.w.close()
        except OSError:
            pass


print("== 1. 正常文本帧 ==")
p = Pipe(raw_frame(wsproto.OP_TEXT, b'{"t":"m"}'))
op, payload = p.recv() or (None, None)
check("收到完整文本帧", op == wsproto.OP_TEXT and payload == b'{"t":"m"}', repr(payload))
p.close()

print("== 2. 未掩码的帧必须被拒绝 ==")
p = Pipe(raw_frame(wsproto.OP_TEXT, b'{"t":"m"}', mask=False))
got = p.recv()
check("未掩码 -> 直接断开", got is None and p.conn.closed, p.conn.close_reason)
p.close()

print("== 3. 超大帧长（64 位长度头）不能把内存吃光 ==")
p = Pipe(raw_frame(wsproto.OP_BINARY, b"", force_len=8 << 30)[:16])
t0 = time.time()
got = p.recv()
dt = time.time() - t0
check("超大长度 -> 1009 关闭且立刻返回", got is None and p.conn.closed and dt < 1.0,
      "%.2fs %s" % (dt, p.conn.close_reason))
p.close()

print("== 4. 控制帧不合法 ==")
p = Pipe(raw_frame(wsproto.OP_PING, b"x" * 200))
check("PING 超过 125 字节 -> 拒绝", p.recv() is None and p.conn.closed, p.conn.close_reason)
p.close()
p = Pipe(bytes([wsproto.OP_PING, 0x80, 0, 0, 0, 0]))  # FIN=0 的 ping
check("PING 分片 -> 拒绝", p.recv() is None and p.conn.closed, p.conn.close_reason)
p.close()

print("== 5. RSV 位 / 未知操作码 ==")
p = Pipe(raw_frame(wsproto.OP_TEXT, b"hi", rsv=1))
check("RSV 非 0 -> 拒绝", p.recv() is None and p.conn.closed, p.conn.close_reason)
p.close()
p = Pipe(raw_frame(0x3, b"hi"))
check("保留操作码 -> 拒绝", p.recv() is None and p.conn.closed, p.conn.close_reason)
p.close()

print("== 6. 分片拼接 ==")
data = raw_frame(wsproto.OP_TEXT, b'{"t":', fin=False) + \
    raw_frame(wsproto.OP_CONT, b'"m",', fin=False) + \
    raw_frame(wsproto.OP_CONT, b'"x":1}')
p = Pipe(data)
got = []
for _ in range(4):
    r = p.recv(0.2)
    if r:
        got.append(r)
check("三片拼成一条消息", len(got) == 1 and got[0][1] == b'{"t":"m","x":1}',
      repr(got))
p.close()

print("== 7. 没开头就 continuation ==")
p = Pipe(raw_frame(wsproto.OP_CONT, b"zz"))
check("孤立 continuation -> 拒绝", p.recv() is None and p.conn.closed, p.conn.close_reason)
p.close()

print("== 8. PING 自动回 PONG ==")
p = Pipe(raw_frame(wsproto.OP_PING, b"abc") + raw_frame(wsproto.OP_TEXT, b"ok"))
r1 = p.recv(0.2)
r2 = None
for _ in range(3):
    r2 = p.recv(0.2)
    if r2:
        break
check("PING 被吞掉、后续文本正常", r1 is None and r2 is not None and r2[1] == b"ok", repr(r2))
check("PONG 已写回", b"abc" in p.conn.wfile.getvalue())
p.close()

print("== 9. Origin 校验 ==")
ok = wsproto.origin_ok(FakeHandler({"Origin": "http://192.168.1.9:8787",
                                    "Host": "192.168.1.9:8787"}))
check("同源 -> 放行", ok)
bad = wsproto.origin_ok(FakeHandler({"Origin": "http://evil.example",
                                     "Host": "192.168.1.9:8787"}))
check("跨站 Origin -> 拒绝", not bad)
none = wsproto.origin_ok(FakeHandler({"Host": "192.168.1.9:8787"}))
check("没有 Origin（原生客户端）-> 放行", none)
ok2 = wsproto.origin_ok(FakeHandler({"Origin": "https://192.168.1.9:8789",
                                     "Host": "192.168.1.9:8789"}))
check("https 同源 -> 放行", ok2)
bad2 = wsproto.origin_ok(FakeHandler({"Origin": "https://192.168.1.9:8787",
                                      "Host": "192.168.1.9:8789"}))
check("端口不同 -> 拒绝", not bad2)

print("== 10. 握手版本校验 ==")
h = FakeHandler({"Sec-WebSocket-Key": "x" * 22, "Sec-WebSocket-Version": "8"})
check("Version 8 -> 426", wsproto.handshake(h) is False and h.status == 426)
h = FakeHandler({"Sec-WebSocket-Key": "x" * 22, "Sec-WebSocket-Version": "13",
                 "Host": "a:1", "Origin": "http://b"})
check("跨站握手 -> 403", wsproto.handshake(h) is False and h.status == 403)

print()
if FAILS:
    print("失败 %d 项: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.exit(1)
print("wsproto 全部通过")