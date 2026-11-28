# 手机副屏 · Phone Monitor

把 **小米 5s Plus（Android 8）** 变成 Windows 11 主机的**副屏 + 触控板 + 空中鼠标 + 键盘 + 麦克风 + 听筒 + Xbox 手柄**，
全部走自己写的代码：主机端一个 Python 服务，手机端一个自建 APK（原生传感器/麦克风/震动）+ 内嵌网页。

> Turn an old Android phone into a second screen / trackpad / air mouse / keyboard / microphone /
> speaker / Xbox controller for a Windows PC. Everything is hand-written: a Python host service,
> a self-built Android APK (native sensors, mic, vibration) and a WebView UI.

| 指针（触控板 + 空鼠） | 手柄（真 Xbox） |
| --- | --- |
| ![指针](docs/pointer.png) | ![手柄](docs/gamepad.png) |
| 键盘 | 传感器 |
| ![键盘](docs/keyboard.png) | ![传感器](docs/sensors.png) |

## 功能

| 模式 | 说明 |
| --- | --- |
| 🖥 投屏 | 1080p 实时镜像/扩展屏（Windows Graphics Capture + JPEG over WebSocket），触摸直接操作电脑 |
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
wsproto.py       极简 WebSocket 服务端
client/index.html 手机端 UI（投屏 canvas + 7 个模式面板）
android-build/   自建 APK：MainActivity + 传感器/麦克风/音频播放/震动原生桥 + 一键打包脚本
```

## 安装（两半都要装）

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

## 依赖

- Python: `windows-capture`, `Pillow`, `numpy`, `soundcard`, `vgamepad`
- 驱动（可选）: [ViGEmBus](https://github.com/nefarius/ViGEmBus)（手柄功能需要，BSD-3-Clause）
- 扩展屏模式复用本机已安装的 Parsec 虚拟显示器驱动

## 说明 / 已知限制

- 手柄需要 ViGEmBus 内核驱动（安装需管理员）。
- MIUI 会把手机底部左侧电容键吃掉，App 拦不到；右侧返回键=右键，音量键可当左/右键。
- 手机锁屏后系统会暂停网页定时器，麦克风/空鼠会停。

## License

MIT
