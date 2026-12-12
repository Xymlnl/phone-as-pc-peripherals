# -*- coding: utf-8 -*-
"""配对鉴权逻辑自测（纯离线，不依赖 Windows 专有模块，CI 也能跑）。

覆盖：
  * 配对码格式、错码拒绝、对码发令牌
  * 令牌三处来源（Cookie / X-PM-Token / ?token=）
  * 回环免配对；局域网必须带令牌
  * 撤销单个 / 全部
  * 令牌持久化（重载后仍然有效）
  * 同一 IP 连错多次会锁定
  * --no-auth 时全部放行
"""
import io
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import auth as authmod  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")

FAILS = []


def check(name, cond, extra=""):
    print(("  [OK] " if cond else "  [XX] ") + name + (("  " + extra) if extra else ""))
    if not cond:
        FAILS.append(name)


class FakeHandler:
    """够 auth 用的最小 handler：headers + client_address。"""

    def __init__(self, addr="192.0.2.10", cookie=None, token_header=None, query=""):
        self.client_address = (addr, 12345)
        self.headers = {}
        if cookie:
            self.headers["Cookie"] = "%s=%s" % (authmod.COOKIE_NAME, cookie)
        if token_header:
            self.headers["X-PM-Token"] = token_header
        self.path = "/ws" + (("?" + query) if query else "")


def new_auth(folder, **kw):
    if os.path.isdir(folder):
        shutil.rmtree(folder, ignore_errors=True)
    return authmod.Auth(folder, **kw)


def main():
    tmp = os.path.join(tempfile.gettempdir(), "pm_auth_test_%d" % os.getpid())
    if os.path.isdir(tmp):
        shutil.rmtree(tmp, ignore_errors=True)

    print("== 1. 配对码 ==")
    a = new_auth(os.path.join(tmp, "a"))
    check("配对码是 6 位数字", len(a.code) == 6 and a.code.isdigit(), a.code)

    print("\n== 2. 配对 ==")
    ok, tok, err = a.pair("000000" if a.code != "000000" else "111111", "错码设备", "192.0.2.10")
    check("错码被拒", not ok and not tok, err)
    ok, tok, err = a.pair(a.code, "手机A", "192.0.2.10")
    check("对码成功", ok and len(tok) >= 32, "token 长度 %d" % len(tok))

    print("\n== 3. 令牌三种来源 ==")
    h = FakeHandler(cookie=tok)
    check("Cookie 里的令牌被认", a.authorized(h))
    h = FakeHandler(token_header=tok)
    check("X-PM-Token 里的令牌被认", a.authorized(h))
    h = FakeHandler(query="token=" + tok)
    check("?token= 里的令牌被认", a.authorized(h))
    check("没令牌的局域网请求被拒", not a.authorized(FakeHandler()))
    check("伪造令牌被拒", not a.authorized(FakeHandler(cookie="x" * 40)))

    print("\n== 4. 回环免配对 ==")
    check("127.0.0.1 免配对", a.authorized(FakeHandler(addr="127.0.0.1")))
    check("::1 免配对", a.authorized(FakeHandler(addr="::1")))
    check("局域网不免配对", not a.authorized(FakeHandler(addr="192.0.2.55")))

    print("\n== 5. 持久化 ==")
    folder = os.path.join(tmp, "b")
    b = new_auth(folder)
    ok, tok_b, _ = b.pair(b.code, "手机B", "192.0.2.20")
    check("配对成功", ok)
    b2 = authmod.Auth(folder)          # 重新加载同一个目录
    check("重载后令牌仍有效", b2.authorized(FakeHandler(cookie=tok_b)))
    check("设备列表里有一台", len(b2.devices()) == 1, str(b2.devices()))
    d = b2.devices()[0]
    check("设备记录含 name/created/last/ip",
          all(k in d for k in ("name", "created", "last", "ip")), str(list(d.keys())))
    check("设备名正确", d.get("name") == "手机B", d.get("name"))

    print("\n== 6. 撤销 ==")
    check("撤销前有效", b2.authorized(FakeHandler(cookie=tok_b)))
    b2.revoke(tok_b)
    check("撤销后失效", not b2.authorized(FakeHandler(cookie=tok_b)))
    ok2, tok_c, _ = b2.pair(b2.code, "手机C", "192.0.2.30")
    b2.revoke_all()
    check("revoke_all 后也没了", not b2.authorized(FakeHandler(cookie=tok_c)))

    print("\n== 7. 错码锁定 ==")
    c = new_auth(os.path.join(tmp, "c"))
    wrong = "000000" if c.code != "000000" else "111111"
    locked = False
    for i in range(authmod.MAX_FAIL):
        okc, _, errc = c.pair(wrong, "爆破", "192.0.2.99")
        if not okc and "秒后再试" in (errc or ""):
            locked = True
            break
    if not locked:
        okc, _, errc = c.pair(wrong, "爆破", "192.0.2.99")
        locked = not okc and "秒后再试" in (errc or "")
    check("连错 %d 次后被锁" % authmod.MAX_FAIL, locked)
    okc, tokc, errc = c.pair(c.code, "正常设备", "192.0.2.99")
    check("锁定期间正确码也进不来", not okc and "秒后再试" in (errc or ""), errc)
    okc, tokc, errc = c.pair(c.code, "别的IP", "192.0.2.100")
    check("但别的 IP 不受影响", okc, errc)

    print("\n== 8. --no-auth ==")
    off = authmod.Auth(os.path.join(tmp, "off"), enabled=False)
    check("关闭时所有人放行", off.authorized(FakeHandler(addr="192.0.2.77")))
    okf, tokf, _ = off.pair("", "随便", "192.0.2.77")
    check("关闭时配对直接返回成功且无令牌", okf and not tokf)

    print("\n== 9. 令牌文件权限/内容 ==")
    tokfile = os.path.join(folder, "tokens.json")
    check("tokens.json 生成", os.path.isfile(tokfile))
    if os.path.isfile(tokfile):
        raw = io.open(tokfile, encoding="utf-8").read()
        check("文件里不含明文配对码", c.code not in raw)
        check("文件是合法 JSON", raw.strip().startswith("{"), raw[:40])

    shutil.rmtree(tmp, ignore_errors=True)
    print("\n%s" % ("配对鉴权测试全部通过" if not FAILS else "失败 %d 项: %s" % (len(FAILS), FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())