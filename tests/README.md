# 测试

这个项目大量功能依赖 Windows 专有接口（Win32 SendInput、Windows Graphics Capture、
ViGEmBus、adb）和真实安卓设备，所以测试分成两层：

- **离线测试（进仓库，CI 每次跑）**：不碰硬件、不需要装依赖，纯标准库
- **端到端脚本（`dev/` 下，不进仓库）**：要真机、真服务、真安装包，只能本机跑

## 离线测试（可以直接跑）

```bash
python tests/test_wsproto.py     # WebSocket 协议健壮性
python tests/test_auth.py        # 配对/令牌/限流逻辑
```

两个都不需要 `pip install` 任何东西，Python 3.8 也能跑（便携版就是 3.8.10）。

`test_wsproto.py` 覆盖：帧必须掩码、单帧/整条消息长度上限、64 位长度头非法、
控制帧长度与 FIN、RSV 位、分片拼接、孤立 continuation、PING 自动回 PONG、
握手版本 426、Origin 同源校验。

`test_auth.py` 覆盖：配对码格式、错码拒绝、令牌三种来源（Cookie / `X-PM-Token` /
`?token=`）、回环免配对、局域网必须带令牌、伪造令牌拒绝、撤销、持久化、
同 IP 连错锁定、`--no-auth` 放行。

## CI

`.github/workflows/tests.yml` 在 `windows-latest` 上跑上面两个脚本。

## 本地端到端（需要环境）

这些在 `dev/` 下，不进仓库，因为它们依赖本机环境：

| 脚本 | 需要什么 |
| --- | --- |
| `dev/test_auth_e2e.py` | 起一个 HTTP 服务，用局域网地址打进去 |
| `dev/test_security_fixes.py` | 起 HTTP + HTTPS 两个端口，验证 Secure Cookie / 信息泄露 / 请求体上限 |
| `dev/test_cleanup.py` | 改鼠标加速设置再还原（会动系统设置，跑完自动恢复） |
| `dev/test_installer.py` | 静默安装 + 卸载安装包到临时目录 |
| `dev/test_fit_screen.py` | 用 Chrome DevTools 协议模拟各种屏幕比例 |
| `dev/test_gamepad_race.py` | 线程竞态压测 |

跑之前注意：不要占用 8787 / 8789（那是用户正在用的服务），用独立端口。
