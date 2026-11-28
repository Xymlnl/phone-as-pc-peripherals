"""Minimal RFC 6455 WebSocket server helpers (no third-party dependency)."""
from __future__ import annotations

import base64
import hashlib
import select
import socket
import struct

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

OP_CONT = 0x0
OP_TEXT = 0x1
OP_BINARY = 0x2
OP_CLOSE = 0x8
OP_PING = 0x9
OP_PONG = 0xA


def accept_key(client_key: str) -> str:
    return base64.b64encode(hashlib.sha1((client_key + GUID).encode()).digest()).decode()


def handshake(handler) -> bool:
    """Complete the server side of the opening handshake. *handler* is a
    http.server.BaseHTTPRequestHandler instance."""
    key = handler.headers.get("Sec-WebSocket-Key")
    if not key:
        handler.send_error(400, "Missing Sec-WebSocket-Key")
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
        import json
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
            opcode = b0 & 0x0F
            masked = b1 & 0x80
            length = b1 & 0x7F
            if length == 126:
                length = struct.unpack(">H", self._read_exact(2))[0]
            elif length == 127:
                length = struct.unpack(">Q", self._read_exact(8))[0]
            mask = self._read_exact(4) if masked else b"\x00\x00\x00\x00"
            payload = self._read_exact(length) if length else b""
        except (socket.timeout, OSError):
            self.closed = True
            return None
        if payload is None:
            self.closed = True
            return None
        if masked:
            payload = bytes(payload[i] ^ mask[i % 4] for i in range(len(payload)))
        if opcode == OP_CLOSE:
            self.closed = True
            try:
                self.close()
            except Exception:
                pass
            return (OP_CLOSE, payload)
        if opcode == OP_PING:
            # flush any earlier writers first so frames never interleave
            self.send_bytes(payload, OP_PONG)
            return None
        if opcode == OP_PONG:
            return None
        return (opcode, payload)