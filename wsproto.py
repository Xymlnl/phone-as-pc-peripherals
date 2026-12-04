"""Minimal RFC 6455 WebSocket server helpers (no third-party dependency).

这个实现只服务于本项目的手机端（只发小 JSON），所以对客户端发来的帧按
RFC 6455 做了严格限制，而不是"能收就收"：

  * 客户端帧必须掩码（RFC 5.1），否则断开；
  * 单帧上限 ``MAX_FRAME``、整条消息上限 ``MAX_MESSAGE``，防止用超大长度头
    把内存吃光；
  * 控制帧（close/ping/pong）必须 FIN=1 且长度 ≤ 125；
  * 支持分片（continuation）拼接，超过上限直接 1009 关掉；
  * RSV 位必须为 0（没有协商任何扩展）；
  * 握手时校验 ``Sec-WebSocket-Version: 13``；
  * 握手时校验 Origin：带了 Origin 就必须和 Host 同源，
    防止用户随便浏览一个网页就被跨站连上本机服务（跨站 WebSocket 劫持）。
"""
from __future__ import annotations

import base64
import hashlib
import json
import select
import socket
import struct
from urllib.parse import urlsplit

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

OP_CONT = 0x0
OP_TEXT = 0x1
OP_BINARY = 0x2
OP_CLOSE = 0x8
OP_PING = 0x9
OP_PONG = 0xA

MAX_FRAME = 1 << 20          # 1 MiB，一条帧
MAX_MESSAGE = 4 << 20        # 4 MiB，分片拼起来以后
DATA_OPCODES = (OP_TEXT, OP_BINARY)
CONTROL_OPCODES = (OP_CLOSE, OP_PING, OP_PONG)


def accept_key(client_key: str) -> str:
    return base64.b64encode(hashlib.sha1((client_key + GUID).encode()).digest()).decode()


def _host_of(origin: str) -> str:
    """把 Origin 归一成 host[:port]（小写，去掉默认端口）。"""
    try:
        parts = urlsplit(origin.strip())
    except Exception:
        return ""
    host = (parts.hostname or "").lower()
    if not host:
        return ""
    port = parts.port
    return "%s:%d" % (host, port) if port else host


def _norm(host_port: str, scheme: str) -> str:
    host_port = (host_port or "").strip().lower()
    if not host_port:
        return ""
    default = 443 if scheme == "https" else 80
    host, _, port = host_port.partition(":")
    if not port:
        return "%s:%d" % (host, default)
    try:
        if int(port) == default:
            return "%s:%d" % (host, default)
    except ValueError:
        return ""
    return "%s:%s" % (host, port)


def origin_ok(handler) -> bool:
    """没有 Origin（非浏览器客户端）放行；有就必须和 Host 同源。"""
    try:
        origin = handler.headers.get("Origin")
        host = handler.headers.get("Host")
    except Exception:
        return True
    if not origin:
        return True
    if not host:
        return False
    scheme = (urlsplit(origin.strip()).scheme or "http").lower()
    if scheme not in ("http", "https"):
        return False
    return _norm(_host_of(origin) or "", scheme) == _norm(host, scheme)


def handshake(handler) -> bool:
    """Complete the server side of the opening handshake. *handler* is a
    http.server.BaseHTTPRequestHandler instance."""
    key = handler.headers.get("Sec-WebSocket-Key")
    if not key:
        handler.send_error(400, "Missing Sec-WebSocket-Key")
        return False
    version = (handler.headers.get("Sec-WebSocket-Version") or "").strip()
    if version and version != "13":
        handler.send_error(426, "Unsupported WebSocket version")
        return False
    if not origin_ok(handler):
        handler.send_error(403, "Origin mismatch")
        return False
    handler.send_response(101, "Switching Protocols")
    handler.send_header("Upgrade", "websocket")
    handler.send_header("Connection", "Upgrade")
    handler.send_header("Sec-WebSocket-Accept", accept_key(key))
    handler.end_headers()
    handler.wfile.flush()
    return True


def _frame(opcode: int, payload: bytes) -> bytes:
    n = len(payload)
    header = bytearray()
    header.append(0x80 | opcode)          # FIN + opcode
    if n < 126:
        header.append(n)
    elif n < 65536:
        header.append(126)
        header += struct.pack(">H", n)
    else:
        header.append(127)
        header += struct.pack(">Q", n)
    return bytes(header) + payload


class WSConnection:
    def __init__(self, rfile, wfile, sock: socket.socket):
        self.rfile = rfile
        self.wfile = wfile
        self.sock = sock
        self.closed = False
        self.close_reason = ""
        self._frag = None          # 分片拼接缓冲
        self._frag_op = None

    # -- sending -----------------------------------------------------------
    def send_bytes(self, data: bytes, opcode: int = OP_BINARY) -> bool:
        if self.closed:
            return False
        try:
            self.wfile.write(_frame(opcode, data))
            self.wfile.flush()
            return True
        except Exception:
            self.closed = True
            return False

    def send_text(self, text: str) -> bool:
        return self.send_bytes(text.encode("utf-8"), OP_TEXT)

    def send_json(self, obj) -> bool:
        return self.send_text(json.dumps(obj, separators=(",", ":")))

    def ping(self) -> bool:
        return self.send_bytes(b"", OP_PING)

    def close(self, code: int = 1000):
        if self.closed:
            return
        try:
            self.send_bytes(struct.pack(">H", code), OP_CLOSE)
        except Exception:
            pass
        self.closed = True

    def _fail(self, code: int, why: str):
        """协议错误：给对方一个明确的关闭码，然后断开。"""
        self.close_reason = why
        try:
            self.send_bytes(struct.pack(">H", code) + why.encode("utf-8")[:100],
                            OP_CLOSE)
        except Exception:
            pass
        self.closed = True

    # -- receiving ---------------------------------------------------------
    def _read_exact(self, n: int):
        data = b""
        while len(data) < n:
            chunk = self.rfile.read(n - len(data))
            if not chunk:
                return None
            data += chunk
        return data

    def recv(self, timeout: float = 0.05):
        """Return (opcode, payload) or None on timeout / close.

        ``select`` is used for the idle timeout so the buffered reader never
        sees a socket timeout (a timed-out *file object* cannot be reused)."""
        if self.closed:
            return None
        try:
            ready, _, _ = select.select([self.sock], [], [], timeout)
        except (OSError, ValueError):
            self.closed = True
            return None
        if not ready:
            return None
        try:
            self.sock.settimeout(5.0)
            head = self._read_exact(2)
            if not head:
                self.closed = True
                return None
            b0, b1 = head[0], head[1]
            fin = bool(b0 & 0x80)
            rsv = b0 & 0x70
            opcode = b0 & 0x0F
            masked = bool(b1 & 0x80)
            length = b1 & 0x7F
            if rsv:
                self._fail(1002, "RSV 位不为 0")
                return None
            if opcode not in DATA_OPCODES + CONTROL_OPCODES + (OP_CONT,):
                self._fail(1002, "未知操作码 %d" % opcode)
                return None
            if opcode in CONTROL_OPCODES:
                if not fin:
                    self._fail(1002, "控制帧不能分片")
                    return None
                if length > 125:
                    self._fail(1002, "控制帧太长")
                    return None
            if not masked:
                # RFC 6455 5.1：客户端→服务端必须掩码
                self._fail(1002, "客户端帧未掩码")
                return None
            if length == 126:
                ext = self._read_exact(2)
                if ext is None:
                    self.closed = True
                    return None
                length = struct.unpack(">H", ext)[0]
            elif length == 127:
                ext = self._read_exact(8)
                if ext is None:
                    self.closed = True
                    return None
                length = struct.unpack(">Q", ext)[0]
                if length >> 63:
                    self._fail(1002, "长度非法")
                    return None
            if length > MAX_FRAME:
                self._fail(1009, "帧太大 (%d)" % length)
                return None
            cap = MAX_MESSAGE - (len(self._frag) if self._frag else 0)
            if length > cap:
                self._fail(1009, "消息太大")
                return None
            mask = self._read_exact(4)
            if mask is None:
                self.closed = True
                return None
            payload = self._read_exact(length) if length else b""
            if payload is None:
                self.closed = True
                return None
            payload = bytes(payload[i] ^ mask[i % 4] for i in range(len(payload)))
        except (socket.timeout, OSError):
            self.closed = True
            return None
        except struct.error:
            self._fail(1002, "帧头损坏")
            return None

        if opcode == OP_CLOSE:
            code = 1000
            if len(payload) >= 2:
                code = struct.unpack(">H", payload[:2])[0] or 1000
            self.closed = True
            try:
                self.send_bytes(struct.pack(">H", code), OP_CLOSE)
            except Exception:
                pass
            return (OP_CLOSE, payload)

        if opcode == OP_PING:
            # flush any earlier writers first so frames never interleave
            self.send_bytes(payload, OP_PONG)
            return None
        if opcode == OP_PONG:
            return None

        # 分片：首帧记住操作码，后续 continuation 累加，最后一帧一起交出去
        if opcode == OP_CONT:
            if self._frag is None:
                self._fail(1002, "没有开头就来了 continuation")
                return None
            self._frag += payload
            if len(self._frag) > MAX_MESSAGE:
                self._fail(1009, "消息太大")
                return None
            if not fin:
                return None
            data, op = self._frag, self._frag_op
            self._frag, self._frag_op = None, None
            return (op, data)

        if fin:
            if self._frag is not None:
                self._fail(1002, "上一条消息还没拼完")
                return None
            return (opcode, payload)
        self._frag = bytearray(payload)
        self._frag_op = opcode
        return None