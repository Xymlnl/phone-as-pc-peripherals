# 安装 / 使用教程（从零开始）

整套东西分**两半**，两半都要：

| 端 | 是什么 | 装在哪 |
| --- | --- | --- |
| **电脑端** | Python 服务（`server.py`）+ 守护进程（`agent.py`） | Windows 11 主机 |
| **手机端** | 自建的 App（`android-build/` 打包出 `PhoneMonitor.apk`） | 安卓手机 |

> 只装一半能用一部分功能：只有电脑端 → 手机浏览器能投屏；只有手机端 → 打开只会一直等主机。

---

## 0. 环境要求

| 项目 | 推荐 | 最低 |
| --- | --- | --- |
| 系统 | Windows 10 / 11 64 位 | **Windows 7 SP1**（能跑，见下面的「老系统说明」） |
| Python | **免安装版不用装**（自带 3.8.10） | 轻量包：**3.10**（Win10/11）；Win7 只能用免安装版 |
| 手机 | 装了 `PhoneMonitor.apk` 的安卓手机 | **Android 7.0** |
| 扩展屏 | 本机装了 Parsec 虚拟显示器驱动 | 不装就用镜像模式，功能完整 |
| 手柄 | ViGEmBus 驱动（包里有） | 不装不影响其它功能 |

### 老系统说明（Windows 7 / 8 / 8.1）

1. **抓屏会自动换后端**：老系统没有 Windows Graphics Capture（WGC），程序检测不到就
   自动退回 **GDI BitBlt**，画质一样，帧率低一些。不用手动设，想知道当前用的哪个看
   `/api/status` 的 `capture_backend` 字段（`wgc` / `gdi`）。
2. **只能镜像主屏，不能扩展屏**：虚拟显示器驱动（Parsec VDD）要求 Win10 1903+。
3. **直接下免安装版**：里面自带 Python 3.8.10 和全部依赖，不用自己装、不用联网
   （Python 3.9 起就不再支持 Windows 7，所以免安装版只能在 3.8 上跑，
   代价是**没有虚拟手柄**）。
4. **建议参数**：`--fps 20 --quality 50`（老机器 CPU 抓屏更吃资源）。
5. 手柄 / 声音要用各自驱动，装不上也不影响投屏和键鼠操作。

### 手动指定抓屏后端

```bat
.venv\Scripts\python.exe server.py --capture auto   :: 默认：能用 WGC 就用
.venv\Scripts\python.exe server.py --capture gdi    :: 强制 GDI（老系统/排查问题）
.venv\Scripts\python.exe server.py --capture wgc    :: 强制 WGC（不可用会直接报错）
```

---

## 1. 电脑端

### 方式 0：安装包（最省事，推荐）

下载 `PhoneMonitor-Setup.exe`（约 34 MB）→ 双击 → 点「开始安装」→ 桌面就有图标。
默认装到 `%LOCALAPPDATA%\Programs\PhoneMonitor`，不需要管理员权限，控制面板里能正常卸载。

> 也可以选「绿色免安装」：下 `PhoneMonitor-Portable.zip`，**整个文件夹解压出来**，
> 双击 `启动手机副屏.cmd` 就能用，什么都不往系统里写。

* 包里自带 Python 3.8.10 和全部依赖，不用装 Python、不用联网
* 安装包本身需要 .NET Framework 4.5+（Win7 打过系统更新一般都有；没有就用免安装版 zip）
* 启动完窗口会打出 **配对码**（6 位数字）：数据线不用它，Wi-Fi 第一次连要输一次
* `一键安装.cmd` 在免安装版里会直接告诉你"已经装好了"
* 代价：Python 3.8 上**没有虚拟手柄**（手柄要 3.9+，请用轻量包）；
  抓屏走 GDI，扩展屏需要 Win10 1903+（也用轻量包）

### 方式 A：一键安装（轻量包，需要自己装 Python）

装好 [Python 3.10+](https://www.python.org/downloads/)（安装时勾上 **Add python.exe to PATH**），然后：

1. 双击 `一键安装.cmd` —— 自动建独立运行环境、装依赖、自检
2. 双击 `安装手柄驱动.cmd`（想用手柄才需要，要管理员权限）
3. 双击 `启动手机副屏.cmd`

Windows 包里已经内置了 adb，插上数据线就能自动连接，不用另外配。

### 方式 B：手动

```powershell
# 1) 装依赖
cd <项目目录>
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt

# 2) 直接跑（前台，方便看日志）
.venv\Scripts\python server.py --mode mirror

# 3) 让它常驻 + 插线自动投屏
.venv\Scripts\pythonw agent.py
```

- 默认端口 **8787**（HTTP + WebSocket），UDP **8788** 做局域网自动发现
- 防火墙第一次会问是否允许 Python 联网 → 选**允许**（专用+公用都勾上）
- 浏览器打开 `http://127.0.0.1:8787/` 能看到画面就说明电脑端 OK 了

### 1.1 数据线自动连接（推荐）

Windows 免安装包里 **自带 adb**（`tools\platform-tools\adb.exe`），不用另装。
如果你是自己 clone 仓库、没带 adb，可以：

```powershell
# 下载 Android Platform Tools，解压后把路径告诉它
setx ADB_PATH "C:\platform-tools\adb.exe"
```

插上数据线后 `agent.py` 会：`adb devices` → `adb reverse tcp:8787 tcp:8787` →
自动在手机上打开 App。手机第一次会弹「允许 USB 调试」，点允许。

### 1.2 开机自启（可选）

把 `autostart.vbs` 的快捷方式放进：
`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\`

---

## 2. 手机端 App

### 方式 A：直接装打好的 APK（最省事）

```
release/PhoneMonitor.apk
```

传到手机 → 安装（需要允许「安装未知来源应用」）→ 桌面出现「手机副屏」。

> 这个 APK 是用项目里的 debug keystore 签名的，自己用没问题；要发布自行换签名。

### 方式 B：自己打包（不需要 Android Studio）

准备（二选一）：

1. **Android Studio 用户**：装好后把
   `<SDK>\build-tools\34.0.0` 整个复制成 `android-build\build-tools\34.0.0`，
   把 `<SDK>\platforms\android-36` 复制成 `android-build\platform\android-36`
2. **只装 SDK 命令行工具**：
   ```powershell
   sdkmanager "build-tools;34.0.0" "platforms;android-36"
   ```
   然后同上复制两个目录。

还需要 JDK 17+，用环境变量 `JAVA_HOME` 指定（默认找 `C:\Program Files\Java\jdk-17`）。

```powershell
.venv\Scripts\python android-build\build_apk.py
# 产物：android-build\PhoneMonitor.apk
```

装到手机：

```powershell
adb install -r android-build\PhoneMonitor.apk
adb shell pm grant cn.dsh.phonemonitor android.permission.RECORD_AUDIO   # 麦克风权限
```

### 手机端第一次打开

1. 打开 App → 显示「正在寻找主机…」（会显示电脑地址）
2. 数据线插着会自动连；走 Wi-Fi 就在 App 里填 `电脑IP:8787`，或者等它自己广播发现
3. 连上后点左下角**底部细条 ☰** → 弹出 7 个模式

### 第一次连接要配对（v1.4 起）

| 连接方式 | 要不要输配对码 |
| --- | --- |
| 数据线（`adb reverse`，走 127.0.0.1） | ❌ 不用，直接进 |
| Wi-Fi（`http://电脑IP:8787`） | ✅ **第一次要输 6 位配对码**，配对过的手机以后不用再输 |

配对码在**电脑上**看：启动窗口最后那行 `配对码: 123456`；双击 `查看配对码.cmd`；或者电脑浏览器打开 `http://127.0.0.1:8787/` → 点 ☰ → 设置面板顶部的「本机配对码」。

**自己改配对码**：在网页那个「本机配对码」里输入新的 6 位数字点保存（重启也保持；删掉程序目录的 `.auth/paircode` 就恢复随机生成）。
手机页面会弹出一个输入框，填进去点「配对」就连上了。

* 电脑端服务每次重启都会换一个新配对码；**已经配对过的手机不受影响**（手机里存着令牌）。
* 手机清缓存、换浏览器、换手机，才需要重新配对。
* 令牌存在电脑的 `.auth/tokens.json` 里，删掉它就等于让所有设备重新配对。
* 不想要这一层（比如家里只有自己的机器）：启动时加 `--no-auth`，或者固定一个配对码
  `--pair-code 123456`。风险见 [SECURITY.md](SECURITY.md)。

---

## 3. 手柄功能要装驱动（重要）

手柄模式用的是 **ViGEmBus** 虚拟手柄驱动（开源，BSD-3-Clause），这是**内核驱动**，
必须管理员权限装一次：

```
driver/ViGEmBusSetup_x64.msi     ← 双击 → 允许 → 下一步到底 → 重启
```

装好后 Windows 设备管理器里会出现「支持 Windows 的 XBOX 360 手柄」。

> 不装驱动也能用手柄界面，但只是键盘模拟，游戏里的震动回不到手机。
> 装好后手机 App 手柄页会显示「✅ 真 Xbox 手柄已连接」。

## 4. 常见问题

| 现象 | 处理 |
| --- | --- |
| 手机一直「正在寻找主机」 | 电脑端 `server.py` 没跑；或防火墙拦了；或手机不在同一网络 |
| 电脑端报 `bad mode` / 黑屏 | 显示器被断电时自动切虚拟屏失败，先插回显示器或重启服务 |
| 手柄没反应 | 没装 ViGEmBus；或设备管理器里手柄有感叹号 |
| 电量/摄像头常亮 | App 用了麦克风/传感器，退出对应模式即可 |
| 鼠标手感变了 | 指针模式会临时关掉「提高指针精确度」，切回投屏会自动还原（崩了也会在下次启动还原） |
| 弹出「获取打开此 ms-gamebar 链接的应用」 | 系统想打开 Xbox Game Bar 协议但没装 Game Bar。跑一次 `scripts\fix-ms-gamebar.cmd`（只改当前用户注册表，不需要管理员），之后就不弹了；撤销用 `scripts\undo-ms-gamebar.cmd` |

---

## HTTP/HTTPS 和 iPhone 装证书

电脑端启动时默认会多开一个 **HTTPS 端口 8789**（`--https`，可用 `--https-port` 改；
被别的软件占用会自动往后找，真正的地址打印在启动窗口里，也可以在
`http://127.0.0.1:8787/api/status` 的 `https_port` 字段看到）。

* **安卓 App / 电脑自己**：继续用 `http://电脑IP:8787`，不受影响
* **iPhone**：麦克风、陀螺仪这些必须走 https，iOS 才给权限

第一次在 iPhone 上设置：

1. Safari 打开 `http://电脑IP:8787/ca.crt`（注意是 **http**，这一步不用证书）
   → 提示下载描述文件 → 允许
2. 设置 → 通用 → VPN与设备管理 → 点 `PhoneMonitor Local CA` → 安装
3. 设置 → 通用 → 关于本机 → **证书信任设置** → 把 `PhoneMonitor Local CA` 打开
4. Safari 打开 `https://电脑IP:8789` → 分享 → 添加到主屏幕

证书是本机自己签的（存在程序目录的 `.certs\` 里，10 年有效，服务器证书 IP 变了会自动重签）。
不想用 https 就在启动参数里去掉 `--https`，或者设环境变量 `PHONE_MONITOR_NO_HTTPS=1`。

## 附录：iPhone / iPad

iOS 上没有 App Store 版（做 iOS App 必须有 macOS + Xcode 签名）。现在能用的办法是
**加到主屏幕**：

1. 电脑端跑起来，手机和电脑连同一个 Wi-Fi
2. Safari 打开 `http://电脑IP:8787`
3. 点底部分享按钮 → **添加到主屏幕** → 添加
4. 桌面会多一个「手机副屏」图标，点开是全屏、没有地址栏的界面

能用：投屏、指针/触控板、键盘、Xbox 手柄面板、画质帧率调节。

用不了（要读原生硬件）：空鼠、传感器面板、麦克风、听筒/扬声器、震动、横竖屏锁定、相册传图。

想要真·原生 iOS App：仓库 `ios/` 目录里放好了 Xcode 工程骨架和原生桥代码，
有 Mac 的话按 `ios/README.md` 几步就能编出来。
