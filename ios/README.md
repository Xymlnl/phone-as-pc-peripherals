# iOS 端：现状、限制，以及真·原生 App 怎么造

## 一句话结论

| 方案 | 现在能不能用 | 要花什么 |
| --- | --- | --- |
| **加到主屏幕（PWA）** | ✅ **现在就能用，已做好并测过** | 0 成本，iPhone 上 30 秒 |
| 真·原生 App（App Store） | 代码骨架已给（`ios/` 目录），但**没编译验证过** | 一台 Mac + Xcode + 99 美元/年 |
| 真·原生 App（自签/侧载） | 同上 | 一台 Mac 或一台 Windows + AltStore/SideStore，每 7 天重签一次 |

**没有 Mac 就做不出 iOS App** —— 这不是懒，是硬限制：iOS 的安装包必须用 Apple 的
`codesign` 签名、必须是 macOS 上的 Xcode 工具链产出。Windows 上无论如何都签不出来。

---

## 一、现在就能用的办法：加到主屏幕

手机端页面本来就是网页。**先装一次证书**（不然 iOS 不给麦克风和传感器权限）：

1. Safari 打开 `http://电脑IP:8787/ca.crt` 下载根证书（这一步用 http 就行）
2. 设置 → 通用 → VPN与设备管理 → 安装描述文件
3. 设置 → 通用 → 关于本机 → **证书信任设置** → 打开 `PhoneMonitor Local CA`

然后用 **Safari** 打开 `https://电脑IP:8789`（**https，端口 8789**，主机端默认已开），然后：

1. 点底部中间的 **分享** 按钮（方框 + 向上箭头）
2. 往下滑，点 **添加到主屏幕**
3. 名字保持「手机副屏」，点 **添加**

之后桌面上会多一个图标，点开是**全屏、没有地址栏、没有 Safari 工具栏**的界面，
跟 App 的观感一致。页面里已经做了 iOS 检测，第一次用会弹一条提示告诉你怎么加。

### iOS 上能用 / 不能用的功能

| 功能 | iOS 网页版 | 原因 |
| --- | --- | --- |
| 投屏（看电脑画面） | ✅ | 就是收 JPEG 画到 canvas |
| 触摸操作 / 触控板 | ✅ | 标准 Touch 事件 |
| 键盘输入 | ✅ | 标准 input 事件 |
| Xbox 手柄面板 | ✅ | 纯网页 + WebSocket，电脑端装 ViGEmBus 就行 |
| 画质 / 帧率 / 缩放调节 | ✅ | 发消息给电脑端 |
| 空鼠（手机当空中鼠标） | ✅ | `DeviceOrientation`/`DeviceMotion`，https + 用户授权后可用 |
| 传感器面板 | ✅ | 同上；没有光线/距离/磁场（浏览器不提供） |
| 麦克风（手机麦 → 电脑音箱） | ✅ | `getUserMedia` + Web Audio 重采样 16k 送给电脑端 |
| 听筒 / 扬声器（电脑声音 → 手机） | ✅ | Web Audio 播放电脑端推来的 PCM（网页只有外放，没有听筒） |
| 震动回馈 | ❌ | iOS Safari 没有 `navigator.vibrate` |
| 锁定横竖屏 | ❌ | `screen.orientation.lock()` iOS 不支持 |
| 从相册选图传到电脑 | ❌ | 需要原生 `<input type=file>` 授权 + 原生桥 |

> **HTTPS 已经内置了**：主机端启动时默认多开一个 HTTPS 端口（`--https`，默认 8789，
> 可以 `--https-port` 改），用 `certs.py` 自签一个本地 CA + 服务器证书，
> 证书里自动带上本机所有 IP，IP 变了会自动重签。
> 这样 `getUserMedia`、`DeviceOrientation` 在 iPhone 上就都放行了 ——
> 上面那四个 ✅ 就是这么来的，全在 `client/webnative.js` 里用网页 API 实现，
> 安卓 App 里仍然优先走原生桥（`window.PMBridge`），两边互不影响。
>
> 剩下真做不到的只有两个：**震动**（iOS Safari 没有 `navigator.vibrate`）和
> **锁定横竖屏**（iOS Safari 没有 `screen.orientation.lock()`）。要这两个只能用原生 App。

---

## 二、要真 App 的话，怎么造

### 需要的东西

1. **一台 Mac**（macOS 12+ 即可，黑苹果也行），装 Xcode 15+
2. Apple ID：
   - 免费 Apple ID：能装到自己手机上，**但 7 天后过期**，要重新连电脑签一次
   - 开发者账号（688 元/年）：有效期 1 年，可以 TestFlight / 上架
3. 手机上要**信任**你的开发者证书（设置 → 通用 → VPN与设备管理）

### 代码结构（本目录）

```
ios/
  README.md              ← 你正在看的
  project.yml            ← XcodeGen 配置（也可以用 Xcode 手动建工程）
  PhoneMonitor/
    AppDelegate.swift    ← 启动、导航到 WebView
    WebViewController.swift ← WKWebView + 原生桥（传感器/震动/朝向）
    Info.plist           ← ATS 允许 http、麦克风/运动权限说明
```

思路很简单：**把现在这套网页原封不动塞进 WKWebView**，然后补一个
`window.PMBridge` 原生桥（网页里已经在用 `window.PMBridge &&` 判断了，
没有桥的时候所有原生功能自动跳过，所以塞进去立刻就能投屏）。

原生桥要实现的接口（跟安卓的 Java 桥一一对应）：

| JS 侧调用 | 作用 | iOS 实现 |
| --- | --- | --- |
| `PMBridge.sensorJson()` | 返回陀螺仪/加速度计最新读数（JSON 字符串） | CoreMotion `CMMotionManager` 推给 JS 缓存 |
| `PMBridge.setOrientation(v)` | 锁定横/竖屏 | `UIWindowScene.requestGeometryUpdate` |
| `PMBridge.buzz(ms)` / `buzzAmp(a)` | 震动 | `UIImpactFeedbackGenerator` |
| `PMBridge.micStart()` / `micStop()` | 手机麦克风 → 电脑 | `AVAudioEngine` 采 PCM，base64 推给 JS（**未实现，留了 TODO**） |
| `PMBridge.playStart()` / `play()` | 电脑声音 → 手机 | `AVAudioPlayerNode`（**未实现，留了 TODO**） |
| `PMBridge.pickImage()` | 相册选图 | `PHPickerViewController`（**未实现，留了 TODO**） |

### 编译

```bash
brew install xcodegen        # 可选，用 project.yml 生成 .xcodeproj
cd ios && xcodegen generate
open PhoneMonitor.xcodeproj  # 选自己的手机，Run
```

或者不用 XcodeGen：Xcode 里新建一个 "App" 工程，把 `PhoneMonitor/` 里的
`.swift` 和 `Info.plist` 拖进去，Bundle Identifier 随便填（比如
`cn.dsh.phonemonitor`），Signing 选自己的 Apple ID，Run。

### 上架 App Store 会遇到的坑（说实话版）

- **4.2 最低功能要求**：纯网页壳会被拒。必须有实打实的原生功能（传感器、音频、
  震动这些正好是加分项），并且不能只是"打开一个网站"。
- **2.5.2 后台运行**：投屏类 App 不能在后台常驻，锁屏就断。
- **审核周期** 1~3 天，第一次提交经常要来回改。
- 所以现实路径是：自己签着用，或者走 TestFlight 给朋友用，别指望上架。

---

## 三、没有 iPhone 也能验证的部分

- PWA 的 manifest / 图标 / 元信息：已用无头浏览器按 iPhone UA 跑过，提示条正常弹出、
  页面正常连上电脑端、`/manifest.json`、`/apple-touch-icon.png` 都是 200。
- 真正的 iOS 设备这里没有，所以"手机上啥样"需要你自己点一下确认。