//
//  WebViewController.swift
//  手机当电脑外设 · iOS 端
//
//  把电脑端发过来的同一套网页塞进 WKWebView，并补上 window.PMBridge 原生桥。
//  网页里所有原生调用都写成 `window.PMBridge && ...`，所以桥不存在时自动跳过，
//  因此这个壳子一跑起来就能投屏 / 触摸操作 / 打字。
//
//  注意：这份代码是照着安卓 Java 桥的接口写的，作者这边没有 macOS，
//        没有在 Xcode 里编译验证过。第一次编译可能要修几处类型/API 小问题。
//

import UIKit
import WebKit
import CoreMotion
import AVFoundation

final class WebViewController: UIViewController {

    // MARK: - 配置

    /// 电脑端地址。第一次进来会让用户填，之后记在 UserDefaults。
    private var host: String {
        get { UserDefaults.standard.string(forKey: "host") ?? "" }
        set { UserDefaults.standard.set(newValue, forKey: "host") }
    }
    private var port: String {
        get { UserDefaults.standard.string(forKey: "port") ?? "8787" }
        set { UserDefaults.standard.set(newValue, forKey: "port") }
    }

    private var webView: WKWebView!
    private let motion = CMMotionManager()
    private let impact = UIImpactFeedbackGenerator(style: .medium)

    // 传感器最新读数，推给 JS 缓存，JS 侧 PMBridge.sensorJson() 同步取回
    private var sensorPayload = "{}"
    private var sensorTimer: Timer?

    // MARK: - 生命周期

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .black
        setupWebView()
        addMenuButton()

        if host.isEmpty {
            askForAddress()
        } else {
            loadPage()
        }
        startMotion()
    }

    override func viewWillAppear(_ animated: Bool) {
        super.viewWillAppear(animated)
        UIApplication.shared.isIdleTimerDisabled = true   // 别锁屏
    }

    override func viewWillDisappear(_ animated: Bool) {
        super.viewWillDisappear(animated)
        UIApplication.shared.isIdleTimerDisabled = false
    }

    // MARK: - WebView

    private lazy var bridgeJS: String = """
    (function () {
      var sensor = '{}';
      var shim = {
        // 原生推数据进来
        pushSensor: function (json) { sensor = json; },
        sensorJson: function () { return sensor; },
        buzz: function (ms) { window.webkit.messageHandlers.pm.postMessage({t: 'buzz', v: ms}); },
        buzzAmp: function (a) { window.webkit.messageHandlers.pm.postMessage({t: 'buzzAmp', v: a}); },
        setOrientation: function (v) { window.webkit.messageHandlers.pm.postMessage({t: 'orient', v: v}); },
        setMode: function (m) { window.webkit.messageHandlers.pm.postMessage({t: 'mode', v: m}); },
        reconnect: function () { window.webkit.messageHandlers.pm.postMessage({t: 'reload'}); },
        // 下面这些 iOS 壳还没实现，先声明成空函数，网页不会报错
        micStart: function () { return false; },
        micStop: function () {},
        playStart: function () { return false; },
        play: function () {},
        playStop: function () {},
        pickImage: function () {}
      };
      window.PMBridge = shim;
      // 兼容安卓那边的命名（如果网页里有判断这个）
      window.iOSBridge = shim;
    })();
    """

    private func setupWebView() {
        let config = WKWebViewConfiguration()
        config.allowsInlineMediaPlayback = true
        config.mediaTypesRequiringUserActionForPlayback = []
        config.ignoresViewportScaleLimits = true

        let userScript = WKUserScript(source: bridgeJS,
                                      injectionTime: .atDocumentStart,
                                      forMainFrameOnly: true)
        config.userContentController.addUserScript(userScript)
        config.userContentController.add(self, name: "pm")

        webView = WKWebView(frame: view.bounds, configuration: config)
        webView.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        webView.backgroundColor = .black
        webView.isOpaque = false
        webView.scrollView.bounces = false
        webView.scrollView.isScrollEnabled = false
        webView.scrollView.contentInsetAdjustmentBehavior = .never
        webView.navigationDelegate = self
        view.addSubview(webView)
    }

    private func loadPage() {
        let urlString = "http://\(host):\(port)/"
        guard let url = URL(string: urlString) else { return }
        webView.load(URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData))
    }

    // MARK: - 地址输入

    private func askForAddress() {
        let alert = UIAlertController(
            title: "电脑地址",
            message: "输入电脑端窗口里显示的 IP 地址，端口默认 8787",
            preferredStyle: .alert)
        alert.addTextField { $0.placeholder = "电脑 IP"; $0.keyboardType = .numbersAndPunctuation }
        alert.addTextField { tf in
            tf.placeholder = "端口 8787"
            tf.text = "8787"
            tf.keyboardType = .numberPad
        }
        alert.addAction(UIAlertAction(title: "连接", style: .default) { [weak self, weak alert] _ in
            guard let self = self else { return }
            let h = alert?.textFields?.first?.text ?? ""
            let p = alert?.textFields?.last?.text ?? "8787"
            if h.isEmpty { return }
            self.host = h.trimmingCharacters(in: .whitespaces)
            self.port = p.isEmpty ? "8787" : p
            self.loadPage()
        })
        present(alert, animated: true)
    }

    private func addMenuButton() {
        let btn = UIButton(type: .system)
        btn.setTitle("⋯", for: .normal)
        btn.titleLabel?.font = .systemFont(ofSize: 26, weight: .bold)
        btn.tintColor = .white
        btn.backgroundColor = UIColor(white: 1, alpha: 0.12)
        btn.layer.cornerRadius = 18
        btn.frame = CGRect(x: view.bounds.width - 52, y: 44, width: 36, height: 36)
        btn.autoresizingMask = [.flexibleLeftMargin, .flexibleBottomMargin]
        btn.addTarget(self, action: #selector(showMenu), for: .touchUpInside)
        view.addSubview(btn)
    }

    @objc private func showMenu() {
        let sheet = UIAlertController(title: nil, message: nil, preferredStyle: .actionSheet)
        sheet.addAction(UIAlertAction(title: "重新连接", style: .default) { [weak self] _ in
            self?.webView.reload()
        })
        sheet.addAction(UIAlertAction(title: "改地址（现在是 \(host):\(port)）", style: .default) { [weak self] _ in
            self?.askForAddress()
        })
        sheet.addAction(UIAlertAction(title: "取消", style: .cancel))
        if let pop = sheet.popoverPresentationController {
            pop.sourceView = view
            pop.sourceRect = CGRect(x: view.bounds.width - 52, y: 62, width: 1, height: 1)
        }
        present(sheet, animated: true)
    }

    // MARK: - 传感器

    private func startMotion() {
        guard motion.isDeviceMotionAvailable else { return }
        motion.deviceMotionUpdateInterval = 1.0 / 50.0
        motion.startDeviceMotionUpdates(to: .main) { [weak self] data, _ in
            guard let self = self, let d = data else { return }
            // 跟安卓桥保持同样的字段名
            let json = String(format:
                "{\"gx\":%.5f,\"gy\":%.5f,\"gz\":%.5f,\"ax\":%.5f,\"ay\":%.5f,\"az\":%.5f,\"yaw\":%.5f,\"pitch\":%.5f,\"roll\":%.5f}",
                d.rotationRate.x, d.rotationRate.y, d.rotationRate.z,
                d.userAcceleration.x, d.userAcceleration.y, d.userAcceleration.z,
                d.attitude.yaw, d.attitude.pitch, d.attitude.roll)
            self.sensorPayload = json
        }
        // 每 100ms 把最新读数塞进网页的缓存里
        sensorTimer = Timer.scheduledTimer(withTimeInterval: 0.1, repeats: true) { [weak self] _ in
            guard let self = self else { return }
            let js = "window.PMBridge && window.PMBridge.pushSensor(\(jsStringLiteral(self.sensorPayload)))"
            self.webView.evaluateJavaScript(js, completionHandler: nil)
        }
    }

    // MARK: - 原生动作

    private func handle(_ body: [String: Any]) {
        switch body["t"] as? String ?? "" {
        case "buzz":
            let ms = body["v"] as? Int ?? 12
            if impact.prepareForImpact() == () { }  // 预热
            impact.impactOccurred(intensity: min(1.0, Double(ms) / 40.0))
        case "buzzAmp":
            let a = body["v"] as? Double ?? 0.5
            impact.impactOccurred(intensity: max(0.1, min(1.0, a)))
        case "orient":
            let v = body["v"] as? String ?? "auto"
            applyOrientation(v)
        case "reload":
            webView.reload()
        default:
            break   // mic / play / pickImage 还没实现
        }
    }

    private func applyOrientation(_ value: String) {
        guard #available(iOS 16.0, *) else { return }
        guard let scene = view.window?.windowScene else { return }
        let mask: UIInterfaceOrientationMask
        switch value {
        case "landscape": mask = .landscape
        case "portrait": mask = .portrait
        default: mask = .all
        }
        let prefs = UIWindowScene.GeometryPreferences.iOS(interfaceOrientations: mask)
        scene.requestGeometryUpdate(prefs) { _ in }
        setNeedsUpdateOfSupportedInterfaceOrientations()
    }
}

// MARK: - WKScriptMessageHandler

extension WebViewController: WKScriptMessageHandler {
    func userContentController(_ userContentController: WKUserContentController,
                               didReceive message: WKScriptMessage) {
        guard let body = message.body as? [String: Any] else { return }
        handle(body)
    }
}

// MARK: - WKNavigationDelegate

extension WebViewController: WKNavigationDelegate {
    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!,
                 withError error: Error) {
        // 电脑端没开 / 地址填错：给个提示，别白屏
        let alert = UIAlertController(title: "连不上电脑",
                                      message: "检查地址和端口，确认电脑端已经启动。\n\n\(error.localizedDescription)",
                                      preferredStyle: .alert)
        alert.addAction(UIAlertAction(title: "改地址", style: .default) { [weak self] _ in
            self?.askForAddress()
        })
        alert.addAction(UIAlertAction(title: "重试", style: .default) { [weak self] _ in
            self?.loadPage()
        })
        present(alert, animated: true)
    }
}

// MARK: - 小工具

/// 把字符串转成合法的 JS 字符串字面量
private func jsStringLiteral(_ s: String) -> String {
    if let data = try? JSONSerialization.data(withJSONObject: [s]),
       let text = String(data: data, encoding: .utf8),
       text.count >= 2 {
        // ["..."] -> "..."
        return String(text.dropFirst().dropLast())
    }
    return "\"\""
}