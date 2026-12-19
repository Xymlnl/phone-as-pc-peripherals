# -*- coding: utf-8 -*-
"""配对与鉴权（局域网用）。

为什么需要：服务默认监听 0.0.0.0，同一个 Wi-Fi 里的任何设备都能连 8787。
没有鉴权时，别人可以看你的屏幕、动你的鼠标键盘。这里加一层最小的门户：

  * 每台设备第一次连要输一个 **6 位配对码**（电脑端窗口里显示）；
  * 配对成功后发一个长期令牌，存在手机浏览器 Cookie 里，以后不用再输；
  * 数据线（adb reverse）走的是 127.0.0.1，属于本机回环，直接放行，安卓 App 体验不变；
  * 令牌可以单独吊销，也可以一次清空。

配对码每次启动随机生成（只在内存里），令牌存在 ``.auth/tokens.json``。
"""
from __future__ import annotations

import io
import json
import os
import secrets
import threading
import time

COOKIE_NAME = "pm_token"
TOKEN_BYTES = 24
CODE_LEN = 6

# 输错太多次就锁一会儿，防止被暴力猜
MAX_FAIL = 6
LOCK_SECONDS = 60.0

LOOPBACK = {"127.0.0.1", "::1", "::ffff:127.0.0.1", "localhost"}


def _now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def is_loopback(addr: str) -> bool:
    if not addr:
        return False
    addr = addr.strip()
    if addr.startswith("::ffff:"):
        addr = addr[7:]
    return addr in LOOPBACK or addr.startswith("127.")


class Auth:
    """令牌库 + 配对码 + 限速。线程安全（HTTP 是多线程的）。"""

    def __init__(self, folder: str, enabled: bool = True, fixed_code: str | None = None):
        self.folder = folder
        self.enabled = bool(enabled)
        self.lock = threading.RLock()
        self.path = os.path.join(folder, "tokens.json")
        self.tokens = {}          # token -> {"name", "created", "last", "ip"}
        self.fail = {}            # ip -> [时间戳...]
        self.locked_until = {}    # ip -> 到期时间
        self.code_path = os.path.join(folder, "paircode")
        self.lock_path = os.path.join(folder, "pairlock")
        self.locked = os.path.isfile(self.lock_path)
        self.code = self._make_code(fixed_code)
        if not fixed_code and self.locked:
            # 锁定了才沿用上次的配对码；没锁定就每次启动随机
            saved = self._load_saved_code()
            if saved:
                self.code = saved
        self.load()

    # -- 配对码 ------------------------------------------------------------
    @staticmethod
    def _make_code(fixed: str | None) -> str:
        if fixed:
            fixed = str(fixed).strip()
            if fixed:
                return fixed
        return "%0*d" % (CODE_LEN, secrets.randbelow(10 ** CODE_LEN))

    def rotate_code(self) -> str:
        with self.lock:
            self.code = self._make_code(None)
            self._save_saved_code(self.code)
            return self.code

    @staticmethod
    def valid_code(code) -> bool:
        code = str(code or "").strip()
        return len(code) == CODE_LEN and code.isdigit()

    def _load_saved_code(self):
        try:
            if os.path.isfile(self.code_path):
                code = io.open(self.code_path, "r", encoding="utf-8").read().strip()
                if self.valid_code(code):
                    return code
        except Exception:
            pass
        return None

    def _save_saved_code(self, code):
        try:
            os.makedirs(self.folder, exist_ok=True)
            io.open(self.code_path, "w", encoding="utf-8").write(code)
        except Exception:
            pass

    def set_code(self, code):
        """改配对码：6 位数字，改了之后重启也保持。返回 (ok, err)。"""
        code = str(code or "").strip()
        if not self.valid_code(code):
            return False, "配对码要 6 位数字"
        with self.lock:
            self.code = code
        self._save_saved_code(code)
        self.lock()
        return True, ""

    def lock(self):
        """锁定当前配对码：写盘 + 重启后保持。"""
        self._save_saved_code(self.code)
        try:
            os.makedirs(self.folder, exist_ok=True)
            io.open(self.lock_path, "w", encoding="utf-8").write("1")
        except Exception:
            pass
        self.locked = True
        return True

    def unlock(self):
        """解锁：删掉锁定文件，下次启动随机生成新码（当前这次仍用现在的码）。"""
        self.locked = False
        for p in (self.lock_path, self.code_path):
            try:
                if os.path.isfile(p):
                    os.remove(p)
            except Exception:
                pass
        return True

    # -- 存储 --------------------------------------------------------------
    def load(self):
        if not os.path.isfile(self.path):
            return
        try:
            with io.open(self.path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except Exception:
            return
        items = (data or {}).get("tokens") or {}
        if isinstance(items, dict):
            with self.lock:
                for tok, meta in items.items():
                    if isinstance(tok, str) and len(tok) >= 16:
                        self.tokens[tok] = meta if isinstance(meta, dict) else {}

    def save(self):
        os.makedirs(self.folder, exist_ok=True)
        tmp = self.path + ".tmp"
        with self.lock:
            data = {"version": 1, "tokens": self.tokens}
            with io.open(tmp, "w", encoding="utf-8", newline="\n") as fh:
                json.dump(data, fh, ensure_ascii=False, indent=1)
        try:
            os.replace(tmp, self.path)
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    # -- 判定 --------------------------------------------------------------
    def token_of(self, handler) -> str:
        """从 Cookie / 头 / 查询串里找令牌。"""
        raw = ""
        try:
            raw = handler.headers.get("Cookie") or ""
        except Exception:
            raw = ""
        for part in raw.split(";"):
            part = part.strip()
            if part.startswith(COOKIE_NAME + "="):
                return part[len(COOKIE_NAME) + 1:].strip()
        try:
            tok = handler.headers.get("X-PM-Token")
        except Exception:
            tok = None
        if tok:
            return tok.strip()
        try:
            from urllib.parse import parse_qs, urlparse
            qs = parse_qs(urlparse(handler.path).query)
            got = qs.get("token")
            if got:
                return got[0].strip()
        except Exception:
            pass
        return ""

    def authorized(self, handler) -> bool:
        """本机回环放行；关掉鉴权时全放行；否则验令牌。"""
        if not self.enabled:
            return True
        try:
            addr = handler.client_address[0]
        except Exception:
            addr = ""
        if is_loopback(addr):
            return True
        tok = self.token_of(handler)
        if not tok:
            return False
        with self.lock:
            meta = self.tokens.get(tok)
            if meta is None:
                return False
            meta["last"] = _now()
            meta["ip"] = addr
        return True

    def is_local(self, handler) -> bool:
        try:
            return is_loopback(handler.client_address[0])
        except Exception:
            return False

    def need_pair(self, handler) -> bool:
        return self.enabled and not self.authorized(handler)

    # -- 配对 --------------------------------------------------------------
    def _locked(self, ip: str) -> float:
        until = self.locked_until.get(ip, 0.0)
        return max(0.0, until - time.time())

    def _note_fail(self, ip: str):
        now = time.time()
        hits = [t for t in self.fail.get(ip, []) if now - t < LOCK_SECONDS]
        hits.append(now)
        self.fail[ip] = hits
        if len(hits) >= MAX_FAIL:
            self.locked_until[ip] = now + LOCK_SECONDS
            self.fail[ip] = []

    def pair(self, code: str, name: str, ip: str):
        """返回 (ok, token_or_none, error)。"""
        if not self.enabled:
            return True, "", "鉴权已关闭"
        with self.lock:
            wait = self._locked(ip)
            if wait > 0:
                return False, None, "试错太多次，请 %.0f 秒后再试" % wait
            code = (code or "").strip()
            if not secrets.compare_digest(code, self.code):
                self._note_fail(ip)
                return False, None, "配对码不对"
            token = secrets.token_urlsafe(TOKEN_BYTES)
            self.tokens[token] = {
                "name": (name or "未命名设备")[:40],
                "created": _now(),
                "last": _now(),
                "ip": ip or "",
            }
            self.fail.pop(ip, None)
        self.save()
        return True, token, None

    def revoke(self, token: str) -> bool:
        with self.lock:
            hit = self.tokens.pop(token, None)
        if hit is not None:
            self.save()
        return hit is not None

    def revoke_all(self):
        with self.lock:
            self.tokens.clear()
        self.save()

    def devices(self):
        with self.lock:
            out = []
            for tok, meta in self.tokens.items():
                out.append({
                    "id": tok[:6] + "…",
                    "name": meta.get("name", ""),
                    "created": meta.get("created", ""),
                    "last": meta.get("last", ""),
                    "ip": meta.get("ip", ""),
                })
        return sorted(out, key=lambda d: d.get("last") or "")

    def status(self, handler=None) -> dict:
        info = {
            "enabled": self.enabled,
            "paired": len(self.tokens),
            "devices": self.devices(),
            "locked": bool(self.locked),
        }
        if handler is not None:
            info["authorized"] = self.authorized(handler)
            info["local"] = self.is_local(handler)
            info["need_pair"] = self.need_pair(handler)
        return info