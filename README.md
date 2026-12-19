# 手机当电脑外设

用一台闲置的**安卓手机**，给 Windows 电脑补上一整套外设：**副屏、触控板、空中鼠标、键盘、麦克风、听筒、Xbox 手柄**。
主机端只有一个 Python 服务，手机端是一个自己写的小 App（原生传感器 / 麦克风 / 震动）加内嵌网页，
不依赖任何投屏软件。

> 作者：**大肥鱼**

> A spare Android phone as PC peripherals: second screen, trackpad, air mouse, keyboard,
> microphone, speaker and a real Xbox controller. Host side is one Python service; the phone
> side is a hand-written Android app (native sensors / mic / vibration) with a WebView UI.

| 指针（触控板 + 空鼠） | 手柄（真 Xbox） |
| --- | --- |
| ![指针](docs/pointer.png) | ![手柄](docs/gamepad.png) |
| 键盘 | 传感器 |
| ![键盘](docs/keyboard.png) | ![传感器](docs/sensors.png) |

## 下载

先想清楚你要装哪一边，两边是分开下的（也可以都下）：

### 💻 电脑端

| 系统 | 能不能用 | 下载 |
| --- | --- | --- |
| **Windows 10 / 11（64 位）** | ✅ 支持 | **[⬇ 下载安装包](https://github.com/Xymlnl/phone-as-pc-peripherals/releases/latest/download/PhoneMonitor-Setup.exe)**（约 34 MB，**双击安装，自带 Python 和全部依赖**）<br>不想装？[免安装版 zip](https://github.com/Xymlnl/phone-as-pc-peripherals/releases/latest/download/PhoneMonitor-Portable.zip)（解压双击就能用）<br>电脑上已有 Python 3.10+？[轻量包](https://github.com/Xymlnl/phone-as-pc-peripherals/releases/latest/download/PhoneMonitor-Windows.zip)（约 5.5 MB） |
| **Windows 7 SP1 / 8 / 8.1** | 🟡 能跑 | **安装包或免安装版都行**（里面就是 Python 3.8.10，不用自己装；安装包本身要 .NET Framework 4.5+，Win7 打过系统更新一般都有）。抓屏自动改用 GDI，**只能镜像、不能扩展屏**；没有虚拟手柄；建议帧率 20、画质 50 |
| **macOS** | ❌ 暂不支持 | 主机端依赖 Windows 专有接口（Windows Graphics Capture 抓屏 / Win32 SendInput 输入注入 / WASAPI 声音回环 / ViGEmBus 虚拟手柄），macOS 版等于重写整个主机端，目前没做。 |

### 📱 手机端

| 系统 | 能不能用 | 下载 |
| --- | --- | --- |
| **Android 7.0+** | ✅ 支持 | **[⬇ 下载 APK](https://github.com/Xymlnl/phone-as-pc-peripherals/releases/latest/download/PhoneMonitor.apk)** — 约 33 KB，自己签名的包，装的时候要点「仍然安装」 |
| **iOS / iPadOS** | 🟡 加到主屏幕可用 | 不用装东西：Safari 打开 `https://电脑IP:8789`（**HTTPS，主机端默认已开**）→ 分享 → **添加到主屏幕**，就是一个全屏、没有地址栏的 App。投屏、指针/触控板、键盘、空鼠、传感器、麦克风、听筒都能用（第一次先在 `http://电脑IP:8787/ca.crt` 装根证书并信任，见 [docs/INSTALL.md](docs/INSTALL.md#httphttps-和-iphone-装证书)）。用不了震动和锁定横竖屏（iOS 浏览器不给）。想做原生 App 见 [`ios/`](ios/README.md) |

> 嫌表格麻烦直接看**下载页**：**https://xymlnl.github.io/** （短地址，先选电脑/手机，再选系统）
> 下载文件直接放在这个站点的 downloads/ 下，**不需要再去 github.com 下载**。

## 系统要求

**电脑端**

| 项目 | 要求 |
| --- | --- |
| 系统 | Windows 10 / 11 64 位（推荐）；Windows 7 SP1 / 8 / 8.1 能跑，见下表 |
| Python | **免安装版不用装**（自带 3.8.10，Win7 到 Win11 都能跑）；轻量包需要 3.10 以上（Win7 最高 3.8.10，只能配免安装版） |
| 权限 | 手柄要装 ViGEmBus 驱动（包里有）；扩展屏要装 Parsec 虚拟显示器驱动 |

| 系统 | 抓屏方式 | 镜像主屏 | 扩展屏 | 建议帧率 |
| --- | --- | --- | --- | --- |
| Windows 10 1903+ / 11 | Windows Graphics Capture（走显卡合成器） | ✅ | ✅ | 25~30 |
| Windows 8 / 8.1 / 老 Win10 | 自动退回 GDI BitBlt | ✅ | ❌ | 20 |
| Windows 7 SP1 | 自动退回 GDI BitBlt | ✅ | ❌ | 20 |

抓屏后端可以手动指定：`python server.py --capture auto|wgc|gdi`（默认 `auto`，
也可以用环境变量 `PHONE_MONITOR_CAPTURE`）。当前用的是哪个，看 `/api/status` 里的
`capture_backend` 字段。

**手机端**

| 项目 | 要求 |
| --- | --- |
| Android | **7.0（API 24）及以上**，没有上限，新版安卓装同一个 APK。用到的都是 7.0 就有的 API，WebView 建议 Chrome 71+ |
| iOS / iPadOS | iOS 12 以上；Safari 打开 `https://电脑IP:8789`（麦克风/传感器必须 https），建议「添加到主屏幕」当 App 用 |
| 浏览器 | 手机端 UI 是网页，改界面不用重装 APK；电脑端服务更新后手机刷新即可 |

## 配对码怎么看、怎么改

| 在哪 | 怎么用 |
| --- | --- |
| 启动窗口 | 双击 启动手机副屏.cmd 后，窗口最后会打出一行 配对码: 123456 |
| 开始菜单 / 桌面 | 「查看配对码」快捷方式（或双击 `查看配对码.cmd`） |
| **电脑端网页** | 浏览器打开 `http://127.0.0.1:8787/`，点 ☰ → 设置面板顶部有「本机配对码」，输入 6 位数字点保存即可修改 |

**手机怎么配对**：手机第一次用 Wi-Fi 连接电脑时会弹一个配对输入框，输入电脑上显示的 6 位数字 → 配对成功，之后这台手机就记住了；**数据线连接（USB）不需要配对**。

改过的配对码会保存到程序目录的 `.auth/paircode`，**重启后还是这个码**；删掉那个文件就恢复成每次启动随机生成。
已经配对过的手机不受影响（它们用的是令牌，不是配对码）。

## 安全（v1.4 起默认开启）

这个服务会抓你的屏幕、注入键鼠、开麦克风，所以不能让它裸奔在局域网里。现在的规则：

| 谁 | 要不要配对 | 为什么 |
| --- | --- | --- |
| 本机回环 `127.0.0.1`（数据线 `adb reverse` 也走这里） | 不用 | 只有本机能访问，别人进不来 |
| 同一局域网里的其它设备（Wi-Fi） | **要**：输一次 6 位配对码 | 配对成功后发一个长期令牌（HttpOnly Cookie，十年有效），这台设备以后免输 |
| 局域网里的陌生设备 | 拒绝：`/api/*` 和 `/ws` 全要令牌 | 没令牌看不到画面、动不了鼠标、改不了画质 |

- 配对码：**每次启动随机生成**，只在本机可见（`/api/paircode` 只答回环请求），输错 6 次锁 1 分钟。
- 令牌存在程序目录 `.auth/tokens.json`（不进 git），删掉这个文件=所有设备重新配对。
- WebSocket 握手会校验 `Origin` 与 `Host` 是否同源，挡掉「随便打开一个网页就被跨站连上本机服务」。
- 帧长上限 1 MiB、整条消息 4 MiB，客户端帧必须掩码，控制帧长度/分片都按 RFC 6455 校验。
- 手机 App 只允许跳到它自己加载过的那个地址；离开该页面就摘掉原生桥（`PMBridge`），
  版本内置的 WebView 调试口在正式包里关闭。

不想要这层？启动时加 `--no-auth`（不推荐）。想固定配对码：`--pair-code 123456`。

更细的威胁模型和"没防住什么"，见 [docs/SECURITY.md](docs/SECURITY.md)。

## 功能

| 模式 | 说明 |
| --- | --- |
| 🖥 投屏 | 实时镜像/扩展屏（Windows Graphics Capture + JPEG over WebSocket），触摸直接操作电脑；**画面自动适配手机屏幕比例**（铺满 / 完整 / 拉伸可选）；**分辨率** 原始 / 720P / 1080P / 2K / 2.5K / 4K / 8K，**帧率 0~240**（0=不限），画质 20~95；**低延迟模式**（解码跟不上就丢旧帧，只显示最新画面）；**超频模式**（电脑端并行编码+最高优先级，榨干机器）；**不在同一 Wi-Fi 也能用**（见 [docs/REMOTE.md](docs/REMOTE.md)） |
| 🖱 指针 | **触控板 + 空鼠二合一**：手指滑动移动指针；一键切「空鼠」后左右晃手机=左右、抬/放手机=上下；底部左键 / 巨型鼠标滚轮 / 右键 |
| ⌨ 键盘 | 手机当键盘：中文输入法 + 40 个功能键 + 快捷键组合（Ctrl+C/V、Alt+Tab、Win+D…） |
| 🎤 麦克风 | 手机麦克风 → 电脑音箱（原生 AudioRecord 16kHz） |
| 🔊 听筒 | 电脑声音 → 手机听筒/外放（WASAPI 回环采集） |
| 🎮 手柄 | **真 Xbox 360 手柄**（ViGEmBus 虚拟手柄）：Xbox 布局、左右摇杆、ABXY、十字键、肩键、扳机；**游戏震动回传手机** |
| 📈 传感器 | 陀螺仪/加速度/光线/距离/磁场 实时数值 + 按环境光自动调暗 |

## 连接方式

| 方式 | 实测 |
| --- | --- |
| **数据线（推荐）** | `adb reverse` 隧道，1080p 21~24fps、2.5~3 MB/s、WebSocket 往返 **8~31ms** |
| Wi-Fi | 手机 `http://<主机IP>:8787/`，2.4G 下 19~21fps、往返 56ms |
| 蓝牙 | 走蓝牙共享网络，带宽 1~2 Mbps，只适合应急（画质 30、50% 分辨率） |

## 结构

```
server.py        主机端服务（HTTP + WebSocket + 抓屏 + 输入注入 + 音频 + 手柄）
agent.py         守护进程：开机自启、插线检测、adb reverse、自动打开手机 App
mouse.py         Win32 SendInput（绝对/相对移动、鼠标加速开关、键位组合）
wgc.py           Windows Graphics Capture 抓屏（windows-capture）
vdd.py           Parsec 虚拟显示器（扩展屏模式，IOCTL 控制）
audio.py         声音双向：手机麦克风→电脑、电脑→手机（soundcard / WASAPI）
gamepad.py       虚拟 Xbox 360 手柄（ViGEmBus + vgamepad），震动回传
usb.py           adb 封装（无窗口调用、设备轮询）
auth.py          配对与鉴权（6 位配对码 + 长期令牌，局域网连接受它管）
wsproto.py       极简 WebSocket 服务端（RFC 6455，带帧长/掩码/分片/Origin 校验）
client/index.html 手机端 UI（投屏 canvas + 7 个模式面板）
client/manifest.json + icon-*.png  PWA 清单和图标（iOS「添加到主屏幕」用）
ios/             iOS 端：Xcode 工程骨架 + 原生桥（没 Mac 编不了，先放着）
android-build/   自建 APK：MainActivity + 传感器/麦克风/音频播放/震动原生桥 + 一键打包脚本
```

## 安装（两半都要装）

**最省事的方式**（免安装版）：解压 → 双击 `启动手机副屏.cmd`，插上数据线就完事，全程不用装 Python、不用联网。
（用轻量包的话：双击 `一键安装.cmd` 装依赖，再双击 `启动手机副屏.cmd`。）

启动窗口最后会打出 **配对码**（6 位数字）。用**数据线**的手机不需要它；用 **Wi-Fi** 的手机第一次连要输一次，
之后这台手机就被记住了（想再查配对码：双击 `查看配对码.cmd`）。

手动方式：

- **电脑端**：Python 服务 + 守护进程 → 见 [docs/INSTALL.md](docs/INSTALL.md)
- **手机端**：装 `release/PhoneMonitor.apk`（或自己用 `android-build/build_apk.py` 打包）
- **手柄驱动**：`driver/ViGEmBusSetup_x64.msi`（管理员装一次，不装就只能键盘模拟）

## 快速开始

```bash
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt

# 主机端
.venv\Scripts\python server.py --mode mirror      # 镜像主屏
.venv\Scripts\python agent.py                     # 守护：插线自动投屏

# 手机端：浏览器打开 http://<主机IP>:8787/
# 想要传感器/麦克风/震动/手柄 → 用 android-build/build_apk.py 打包安装 APK
```

## 打包 APK

`android-build/build_apk.py` 只用 **build-tools（aapt2/d8/apksigner）+ android.jar + JDK**，
不需要 Android Studio（脚本里会调用本机路径，按需修改开头的常量）。

## 超频模式（榨干机器）

面板里有一个「超频模式」开关。打开后：

- **电脑端**：JPEG 编码改成多线程并行（PIL 底层 libjpeg 是 C 实现会释放 GIL，多核真能提速），
  进程优先级提到 HIGH_PRIORITY_CLASS，抓屏/编码线程提到 THREAD_PRIORITY_HIGHEST
- **手机端**：强制走低延迟跳帧，关掉画布插值

实测（本机 1920×1080 显示器 + GDI 抓屏，fps=0 不限速）：

| 配置 | 关 | 开 | 提升 |
| --- | --- | --- | --- |
| 1080P q60 | 33.7 | 31.0 | 基本没变（瓶颈在抓屏） |
| 2K q60 | 20.2 | 28.4 | **+40%** |
| 4K q95 | 9.8 | 15.2 | **+56%** |
| 8K q95 | 4.2 | 5.1 | **+22%** |

> ⚠️ **温馨提醒：仅在散热器和冰箱下使用 🧊**
> 超频模式会让电脑和手机满载运行、发热明显。

真相也得说清楚：**瓶颈在电脑端的抓屏 + JPEG 编码，不在手机。**
手机端只是接收和显示，把手机 CPU/GPU 拉满不会让帧率变高——所以这个「超频」是
让**电脑**并行编码跑满，手机端只做了减少开销的配套。想要更高的帧率，最有效的还是
把分辨率/画质降一档（1080P q60 是最平衡的档位）。

## 手机满载（真烧机）

面板里还有一个「**手机满载（真烧机）**」开关。打开后：

- **CPU**：按 
avigator.hardwareConcurrency 开对应数量的 Web Worker，每个跑死循环浮点运算
- **GPU**：离屏 canvas + WebGL 跑一个 128 次迭代的全屏 fragment shader，持续绘制
- 不持久化：刷新页面自动关（防止忘了关一直烫）

> 🔥 **手机会迅速发烫、掉电飞快。温馨提醒：仅在散热器和冰箱下使用 🧊**

**必须说清楚**：这个模式只占满手机算力，**不会让帧率变高**。
帧是电脑编码好再推过来的，瓶颈在电脑端（8K q95 单帧 386ms）。
手机只是接收端——CPU/GPU 再满也变不出新帧。
想要帧率高，最有效的还是降分辨率/画质。

## 手机端为什么帧率上不去（实测数据）

用手机上报的诊断数据（面板信息栏里能看到「实际显示 X fps · 解码 Y ms」）：

| 输出高度 | 手机解码耗时 | 实际显示 |
| --- | --- | --- |
| 1080P | 48~62 ms | 20 fps |
| 900 | 45 ms | 30 fps |
| **786（= 手机画布高度）** | **22 ms** | **29 fps** |
| 480 | 32 ms | 28 fps |

手机是接收端，解码一帧 1080P JPEG 要 50~60ms，所以 1080P 最高也就 20fps 左右。
**手机画布只有 786 高**（dpr 限制在 2），1080P 的图在手机上被缩小显示——
多出来的 40% 像素白解了。

面板里有个 **「按手机屏幕自动适配（推荐）」** 按钮：点一下会把输出高度对齐到
手机实际显示的高度（比如 786），画质肉眼几乎没区别，解码快一倍。
手机旋转时会自动重算，点别的分辨率档位就退出自动模式。

## 远程访问（不在同一个 Wi-Fi）

主机端是一个带配对鉴权的 HTTP/WebSocket 服务，**只要手机和电脑网络能通就能用**。
这个项目不租中转服务器，所以跨网要自己搭一条通道——下面这些方案都**免费**：

- **Tailscale**（推荐）：装好登录，电脑和手机就像在同一个局域网，手机填 http://100.x.x.x:8787/
- **ZeroTier**：同上
- **路由器端口映射**：有公网 IP 就能直接连
- **frp**：有云服务器才考虑

详细步骤和「暴露到公网前必看的安全提醒」见 [docs/REMOTE.md](docs/REMOTE.md)。

## 测试

仓库里带两个**纯离线**测试，不碰硬件、不用装任何依赖，Python 3.8 也能跑：

`ash
python tests/test_wsproto.py     # WebSocket 协议健壮性（掩码/帧长/分片/控制帧/Origin）
python tests/test_auth.py        # 配对鉴权（令牌/撤销/持久化/限流/回环放行）
`

CI 在 windows-latest 上跑 Python 3.8 和 3.12 两套（.github/workflows/tests.yml）。

要真机、真服务的端到端脚本放在 dev/ 下不进仓库，清单见 [tests/README.md](tests/README.md)。

## 依赖

- Python: `windows-capture`, `Pillow`, `numpy`, `soundcard`, `vgamepad`
- 驱动（可选）: [ViGEmBus](https://github.com/nefarius/ViGEmBus)（手柄功能需要，BSD-3-Clause）
- HTTPS（可选）: `cryptography`（自签本地 CA，只有 iPhone 用麦克风/传感器时才需要）
- 配对鉴权：纯标准库（`hmac`/`secrets`/`json`），不需要额外依赖
- 扩展屏模式复用本机已安装的 Parsec 虚拟显示器驱动

## 说明 / 已知限制

- 手柄需要 ViGEmBus 内核驱动（安装需管理员）。
- 部分国产系统会把手机底部左侧电容键吃掉，App 拦不到；右侧返回键=右键，音量键可当左/右键。
- 手机锁屏后系统会暂停网页定时器，麦克风/空鼠会停。
- 帧率能设到 168，但**实际能跑多少取决于电脑和网络**：抓屏（WGC/GDI）+ JPEG 编码 + 无线传输三道关。
  实测一台普通 Win 主机 1080P 大约 30~40 fps，2K/2.5K 约 20~25 fps；想更高就降分辨率或降画质。
  面板信息栏里的「当前码率 · fps」是**实际**值，可以拿来对账。
- 分辨率选得比显示器还高是**放大**，只会更糊更卡，没有额外细节——2K/2.5K 只在 2K/2.5K 显示器上才有意义。
- 配对令牌是"这台设备长期有效"，不是"每次连接都要确认"。公用电脑/多人共用的 Wi-Fi 下，
  建议定期删 `.auth/tokens.json` 让所有人重新配对。
- 服务本身跑在你的用户账户下，配对只挡住"谁能连"，挡不住"你的账户本身能做什么"。

## License

MIT
