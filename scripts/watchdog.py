#!/usr/bin/env python
"""看门狗：每隔 30 秒检查守护进程（agent.py）是否还在，没在就拉起来。

为什么需要：电脑长时间开着时，守护进程可能被误关、崩溃，或者被别的程序清掉；
一旦它没了，手机上就再也连不上（没有服务在 8787 监听）。这个看门狗开机自启，
保证最多 30 秒内自动恢复。

判断依据：agent.py 启动时会占用 127.0.0.1:8790 当单实例锁，能连上就说明它活着。
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AGENT = os.path.join(HERE, "agent.py")
LOCK_PORT = 8790
SELF_LOCK_PORT = 8791
CHECK_INTERVAL = 30
CREATE_NO_WINDOW = 0x08000000


def take_self_lock():
    """看门狗自己也占一个端口当单实例锁，防止开两个互相抢着拉进程。"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", SELF_LOCK_PORT))
        sock.listen(1)
        return sock
    except OSError:
        return None


def pythonw():
    for rel in (os.path.join("runtime", "python", "pythonw.exe"),
                os.path.join("runtime", "python", "python.exe"),
                r".venv\Scripts\pythonw.exe", r".venv\Scripts\python.exe"):
        p = os.path.join(HERE, rel)
        if os.path.isfile(p):
            return p
    return sys.executable


def agent_alive() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", LOCK_PORT), timeout=1.5):
            return True
    except OSError:
        return False


def log(msg: str):
    try:
        with open(os.path.join(HERE, "watchdog.log"), "a", encoding="utf-8") as fh:
            fh.write("[%s] %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except Exception:
        pass


def main():
    if not os.path.isfile(AGENT):
        return 1
    lock = take_self_lock()
    if lock is None:
        log("已经有一个看门狗在跑，这个直接退出")
        return 0
    py = pythonw()
    log("看门狗启动，每 %d 秒检查一次" % CHECK_INTERVAL)
    fail_count = 0
    while True:
        if not agent_alive():
            fail_count += 1
            # 连续两次确认再拉起，避免刚好在重启的瞬间误判
            if fail_count >= 2:
                try:
                    subprocess.Popen([py, AGENT], cwd=HERE, close_fds=True,
                                     creationflags=CREATE_NO_WINDOW)
                    log("守护进程不在，已重新启动")
                except Exception as exc:
                    log("启动失败: %s" % exc)
                fail_count = 0
        else:
            fail_count = 0
        time.sleep(CHECK_INTERVAL)


if __name__ == "__main__":
    sys.exit(main())
