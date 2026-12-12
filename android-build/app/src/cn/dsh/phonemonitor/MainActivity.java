package cn.dsh.phonemonitor;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.SharedPreferences;
import android.os.Build;
import android.os.Bundle;
import android.util.Log;
import android.view.View;
import android.view.WindowManager;
import android.webkit.WebSettings;
import android.webkit.WebView;

import org.json.JSONObject;

/**
 * 手机副屏 —— 把主机画面投到手机。
 *
 * 启动时先显示"正在寻找主机"，后台线程不停探测：
 *   1. 数据线通道（adb reverse 后的 127.0.0.1:8787）
 *   2. 上次用过的地址
 *   3. 局域网 UDP 广播自动发现
 * 找到之后才加载真正的画面页，所以不会再停在系统那个"绿安卓"错误页上；
 * 开机那几十秒服务还没起来时，它会自己等着。
 */
public class MainActivity extends Activity {

    public static final String USB_HOST = "127.0.0.1:8787";

    private static final String PREFS = "phonemonitor";
    private static final String KEY_HOST = "last_host";
    private static final String KEY_LAST_URL = "last_url";
    private static final String KEY_LAN_HOST = "lan_host";

    private WebView web;
    private ProbeThread probe;
    private volatile boolean viewerLoaded = false;
    private volatile boolean splashShowing = true;
    private volatile String lastFoundHost = null;
    private volatile String currentMode = "viewer";
    private volatile int buzzCount = 0;
    private Bridge bridge;
    private volatile String trustedOrigin = null;   // App 自己加载过的那个源
    private volatile boolean bridgeAttached = false;

    private SensorHub sensors;
    private MicCapture mic;
    private PcmPlayer player;
    private static final int REQ_MIC = 1001;

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        applyFullscreen();

        web = new WebView(this);
        web.setBackgroundColor(0xff000000);
        try {
            // 正式包（debuggable=false）不开远程调试：否则别人插上数据线就能
            // 通过调试协议直接操作这个 WebView
            boolean debuggable = (getApplicationInfo().flags
                    & android.content.pm.ApplicationInfo.FLAG_DEBUGGABLE) != 0;
            if (Build.VERSION.SDK_INT >= 19) {
                WebView.setWebContentsDebuggingEnabled(debuggable);
            }
        } catch (Exception ignored) {
        }
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setUseWideViewPort(false);
        s.setLoadWithOverviewMode(false);
        s.setSupportZoom(false);
        s.setBuiltInZoomControls(false);
        s.setDisplayZoomControls(false);
        s.setCacheMode(WebSettings.LOAD_NO_CACHE);
        // 只需要读 APK 里的 assets；不允许 file:// 页面发起跨域请求
        s.setAllowFileAccess(true);
        s.setAllowContentAccess(false);
        try {
            s.setAllowFileAccessFromFileURLs(false);
        } catch (Exception ignored) {
        }
        try {
            s.setAllowUniversalAccessFromFileURLs(false);
        } catch (Exception ignored) {
        }
        s.setJavaScriptCanOpenWindowsAutomatically(false);
        s.setSupportMultipleWindows(false);
        if (Build.VERSION.SDK_INT >= 21) {
            s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        }
        bridge = new Bridge(this);
        // 不在 onCreate 里挂桥：等确认是可信页面（onPageStarted）再挂
        web.setWebViewClient(new PageClient(this));
        setContentView(web);

        sensors = new SensorHub(this);
        mic = new MicCapture();
        player = new PcmPlayer(this);

        showSplash();
        restartProbe();
        requestMicPermission();
        // 每次启动都恢复成"跟随手机方向"，避免上次锁在竖屏/横屏出不来
        applyScreenOrientation("auto");
    }

    // ---- WebView 信任边界 ------------------------------------------------
    /** 把 scheme://host:port 归一成一个"源"；非 http(s) 只返回 scheme。 */
    static String originOf(String url) {
        if (url == null) {
            return "";
        }
        try {
            android.net.Uri u = android.net.Uri.parse(url);
            String scheme = u.getScheme();
            if (scheme == null) {
                return "";
            }
            scheme = scheme.toLowerCase();
            if (!scheme.equals("http") && !scheme.equals("https")) {
                return scheme;
            }
            String host = u.getHost();
            if (host == null) {
                return "";
            }
            int port = u.getPort();
            if (port < 0) {
                port = scheme.equals("https") ? 443 : 80;
            }
            return scheme + "://" + host.toLowerCase() + ":" + port;
        } catch (Exception exc) {
            return "";
        }
    }

    /** App 自己决定要加载的地址（别的地址一律不算可信）。 */
    void loadTrusted(String url) {
        trustedOrigin = originOf(url);
        // 先挂桥再加载：页面的 JS 一跑起来就能看到 window.PMBridge，
        // 不用赌 onPageStarted 和页面执行的先后顺序
        syncBridgeFor(url);
        web.loadUrl(url);
    }

    /** 这个地址能不能让 WebView 去（导航白名单）。 */
    public boolean isTrustedUrl(String url) {
        if (url == null || url.isEmpty() || url.equals("about:blank")) {
            return true;
        }
        // 本地页面只认 APK 自己的 assets
        if (url.startsWith("file:///android_asset/")) {
            return true;
        }
        // 只认 http(s)：file / content / intent / mailto 这些既不挂原生桥，
        // 也别在这个 WebView 里打开
        String want = originOf(url);
        if (!want.startsWith("http://") && !want.startsWith("https://")) {
            return false;
        }
        String have = trustedOrigin;
        return have != null && want.equals(have);
    }

    /** 页面切换时决定挂不挂原生桥。 */
    public void syncBridgeFor(String url) {
        boolean trust = isTrustedUrl(url);
        try {
            if (trust && !bridgeAttached) {
                web.addJavascriptInterface(bridge, "PMBridge");
                bridgeAttached = true;
                Log.i("PM", "PMBridge 挂载 " + url);
            } else if (!trust && bridgeAttached) {
                web.removeJavascriptInterface("PMBridge");
                bridgeAttached = false;
                Log.i("PM", "PMBridge 摘除 " + url);
            }
        } catch (Exception exc) {
            Log.w("PM", "挂桥失败: " + exc);
        }
    }

    /** 被拦下的跳转：日志 + 屏幕提示（这个回调本来就在 UI 线程上）。 */
    public void onBlockedNavigation(String url) {
        Log.w("PM", "拦下不受信任的跳转: " + url);
        try {
            android.widget.Toast.makeText(this, "已拦截跳转到陌生地址",
                    android.widget.Toast.LENGTH_SHORT).show();
        } catch (Exception ignored) {
        }
    }

    // ---- 网络探测 --------------------------------------------------------
    public void restartProbe() {
        runOnUiThread(new RestartProbeUpdate(this));
    }

    void applyRestartProbe() {
        stopProbe();
        restartViewer();
    }

    private void restartViewer() {
        stopProbe();
        viewerLoaded = false;
        showSplash();
        probe = new ProbeThread(this);
        probe.start();
    }

    private void stopProbe() {
        if (probe != null) {
            probe.stopProbe();
            probe = null;
        }
    }

    /** 任何线程找到主机后回调 */
    public void onHostFound(String hostPort) {
        runOnUiThread(new HostFoundUpdate(this, hostPort));
    }

    void applyHostFound(String hostPort) {
        Log.i("PM", "host found: " + hostPort + " viewerLoaded=" + viewerLoaded + " finishing=" + isFinishing());
        if (viewerLoaded || isFinishing()) {
            return;
        }
        viewerLoaded = true;
        splashShowing = false;
        lastFoundHost = hostPort;
        saveHost(hostPort);
        String url = "http://" + hostPort + "/?app=1";
        String lan = lanHost();
        if (lan != null) {
            url = url + "&lan=" + android.net.Uri.encode(lan);
        }
        Log.i("PM", "loadUrl " + url);
        loadTrusted(url);
        applyFullscreen();
        if (hostPort.startsWith("127.0.0.1")) {
            // 走数据线时，后台顺便学一下 Wi-Fi 地址，设置面板里就能看到
            new LanLearnThread(this).start();
        }
    }

    /** 发现主机地址后，把它显示在等待页上（方便手动在浏览器打开 / 复制） */
    public void postDiscovered(String hostPort) {
        runOnUiThread(new AddressUpdate(this, hostPort));
    }

    void applyDiscovered(String hostPort) {
        if (hostPort == null || hostPort.length() == 0) {
            return;
        }
        lastFoundHost = hostPort;
        saveHost(hostPort);
        rememberLanHost(hostPort);
        if (!splashShowing || web == null) {
            return;
        }
        try {
            String js = "PMsetAddress(" + org.json.JSONObject.quote(hostPort) + ")";
            web.evaluateJavascript(js, null);
        } catch (Exception ignored) {
        }
    }

    public String lastFoundHost() {
        return lastFoundHost;
    }

    public void copyAddress() {
        String host = lastFoundHost;
        if (host == null) {
            host = savedHost();
        }
        if (host == null) {
            host = USB_HOST;
        }
        String text = "http://" + host + "/";
        try {
            android.content.ClipboardManager cm =
                    (android.content.ClipboardManager) getSystemService(CLIPBOARD_SERVICE);
            cm.setPrimaryClip(android.content.ClipData.newPlainText("手机副屏", text));
        } catch (Exception ignored) {
        }
    }

    public void postStatus(final String text, final int round) {
        runOnUiThread(new StatusUpdate(this, text, round));
    }

    void applyStatus(String text, int round) {
        Log.i("PM", "status " + round + ": " + text);
        if (!splashShowing || web == null) {
            return;
        }
        try {
            String js = "PMsetStatus(" + JSONObject.quote(text) + "," + round + ")";
            web.evaluateJavascript(js, null);
        } catch (Exception ignored) {
        }
    }

    public void manualHost(String host) {
        if (host == null) {
            return;
        }
        String cleaned = host.trim();
        if (cleaned.startsWith("http://")) {
            cleaned = cleaned.substring(7);
        }
        if (cleaned.endsWith("/")) {
            cleaned = cleaned.substring(0, cleaned.length() - 1);
        }
        if (!cleaned.contains(":")) {
            cleaned = cleaned + ":8787";
        }
        if (cleaned.length() == 0) {
            return;
        }
        saveHost(cleaned);
        onHostFound(cleaned);
    }

    // ---- PageClient 回调 -------------------------------------------------
    void onPageLoaded(String url) {
        Log.i("PM", "page loaded: " + url);
        if (url == null || !url.startsWith("http")) {
            applyFullscreen();
            return;
        }
        saveUrl(url);
        // 导航完成后再对齐一次桥：此时 url 是最终地址，不会和下一次导航抢。
        syncBridgeFor(url);
        // WebView 加载失败也会回调 onPageFinished（显示系统错误页），
        // 所以用页面里的标记再确认一次，是真画面页才算连上。
        // 关键：桥不在的时候不要抛 TypeError —— 抛了会被当成"不是画面页"，
        // 然后重启 → 再抛 → 等待页和黑屏来回闪。
        try {
            web.evaluateJavascript(
                    "if(window.__PM_VIEWER__){if(window.PMBridge){PMBridge.viewerReady();}}"
                            + "else if(window.PMBridge){PMBridge.viewerBad();}", null);
        } catch (Exception e) {
            Log.w("PM", "evaluateJavascript failed: " + e);
        }
    }

    /** 从 JavaBridge 线程调过来，必须切回 UI 线程再动 WebView / 窗口 */
    public void onViewerCheckedAsync(String url, boolean ok) {
        try {
            runOnUiThread(new ViewerCheckUpdate(this, url, ok));
        } catch (Exception ignored) {
        }
    }

    void onViewerChecked(String url, boolean ok) {
        try {
            applyViewerChecked(url, ok);
        } catch (Exception exc) {
            Log.w("PM", "viewer check failed: " + exc);
        }
    }

    private void applyViewerChecked(String url, boolean ok) {
        Log.i("PM", "viewer check " + ok + ": " + url);
        if (ok) {
            splashShowing = false;
            viewerLoaded = true;
            stopProbe();
            applyFullscreen();
        } else if (!splashShowing || !viewerLoaded) {
            // 不是画面页：回到等待页重新找
            restartViewer();
        } else {
            restartViewer();
        }
    }

    void onLoadFailed(String failedUrl) {
        Log.i("PM", "load failed: " + failedUrl);
        if (failedUrl == null || !failedUrl.startsWith("http")) {
            return;
        }
        // 画面页打不开了（服务停了 / 换网络了）：回到"等待主机"重新找
        if (!splashShowing) {
            restartViewer();
        }
    }

    // ---- 等待页 ----------------------------------------------------------
    private void showSplash() {
        splashShowing = true;
        String host = savedHost();
        if (host == null) {
            host = "";
        }
        String page = "file:///android_asset/splash.html";
        String lan = lanHost();
        if (lan == null && host.length() > 0 && !host.startsWith("127.0.0.1") && !host.startsWith("localhost")) {
            lan = host;
        }
        if (lan != null) {
            page = page + "?lan=" + android.net.Uri.encode(lan);
        }
        loadTrusted(page);
        final String preset = host;
        web.postDelayed(new AssetPreset(this, preset), 800);
    }

    /** 等待页加载完后把上次用过的地址填进去，并直接显示出来（方便手动找到地址） */
    void presetHost(String host) {
        if (web == null || host == null || host.length() == 0) {
            return;
        }
        if (host.startsWith("127.0.0.1") || host.startsWith("localhost")) {
            return;
        }
        try {
            String js = "var el=document.getElementById('host');if(el){el.value="
                    + org.json.JSONObject.quote(host) + ";}"
                    + "if(window.PMsetAddress){PMsetAddress("
                    + org.json.JSONObject.quote(host) + ");}";
            web.evaluateJavascript(js, null);
        } catch (Exception ignored) {
        }
    }

    private String escapeHtml(String text) {
        if (text == null) {
            return "";
        }
        return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\"", "&quot;");
    }

    // ---- 传感器 / 麦克风 / 播放 ------------------------------------------
    private void requestMicPermission() {
        try {
            if (Build.VERSION.SDK_INT >= 23
                    && checkSelfPermission(android.Manifest.permission.RECORD_AUDIO)
                    != android.content.pm.PackageManager.PERMISSION_GRANTED) {
                requestPermissions(new String[]{android.Manifest.permission.RECORD_AUDIO}, REQ_MIC);
            }
        } catch (Exception ignored) {
        }
    }

    public String sensorJson() {
        try {
            if (sensors == null) {
                return "{\"ok\":false}";
            }
            return sensors.json();
        } catch (Exception exc) {
            return "{\"ok\":false}";
        }
    }

    public void sensorOn() {
        try {
            if (sensors != null) {
                sensors.start();
            }
        } catch (Exception ignored) {
        }
    }

    public void sensorOff() {
        try {
            if (sensors != null) {
                sensors.stop();
            }
        } catch (Exception ignored) {
        }
    }

    public String micStart() {
        try {
            boolean ok = mic != null && mic.start();
            return "{\"ok\":" + ok + ",\"err\":" + JSONObject.quote(mic == null ? "无麦克风" : mic.error()) + "}";
        } catch (Exception exc) {
            return "{\"ok\":false,\"err\":" + JSONObject.quote(String.valueOf(exc)) + "}";
        }
    }

    public void micStop() {
        try {
            if (mic != null) {
                mic.stop();
            }
        } catch (Exception ignored) {
        }
    }

    public String micRead() {
        try {
            return mic == null ? "" : mic.readBase64(3200);
        } catch (Exception exc) {
            return "";
        }
    }

    public String micInfo() {
        if (mic == null) {
            return "{\"on\":false,\"err\":\"无麦克风\"}";
        }
        return "{\"on\":" + mic.isRunning() + ",\"level\":" + mic.level()
                + ",\"err\":" + JSONObject.quote(mic.error()) + "}";
    }

    public String playStart(boolean earpiece) {
        try {
            boolean ok = player != null && player.start(earpiece);
            return "{\"ok\":" + ok + ",\"earpiece\":" + earpiece
                    + ",\"err\":" + JSONObject.quote(player == null ? "无播放器" : player.error()) + "}";
        } catch (Exception exc) {
            return "{\"ok\":false,\"err\":" + JSONObject.quote(String.valueOf(exc)) + "}";
        }
    }

    public void playStop() {
        try {
            if (player != null) {
                player.stop();
            }
        } catch (Exception ignored) {
        }
    }

    public void play(String b64) {
        try {
            if (player != null) {
                player.push(b64);
            }
        } catch (Exception ignored) {
        }
    }

    public void playVolume(float v) {
        try {
            if (player != null) {
                player.setVolume(v);
            }
        } catch (Exception ignored) {
        }
    }

    public String playInfo() {
        if (player == null) {
            return "{\"on\":false}";
        }
        return "{\"on\":" + player.isRunning() + ",\"earpiece\":" + player.isEarpiece()
                + ",\"played\":" + player.played()
                + ",\"err\":" + JSONObject.quote(player.error()) + "}";
    }

    public void buzz(int ms) {
        try {
            android.os.Vibrator v = (android.os.Vibrator) getSystemService(VIBRATOR_SERVICE);
            if (v != null && v.hasVibrator()) {
                v.vibrate(Math.max(1, Math.min(ms, 200)));
                buzzCount++;
            }
        } catch (Exception ignored) {
        }
    }

    /** 带强度的震动（0~255），给游戏手柄回传震动用；系统不支持强度时会自动退化成普通震动。 */
    public void buzzAmp(int ms, int amp) {
        try {
            android.os.Vibrator v = (android.os.Vibrator) getSystemService(VIBRATOR_SERVICE);
            if (v == null || !v.hasVibrator()) {
                return;
            }
            amp = Math.max(1, Math.min(255, amp));
            ms = Math.max(1, Math.min(ms, 400));
            if (Build.VERSION.SDK_INT >= 26) {
                android.os.VibrationEffect eff =
                        android.os.VibrationEffect.createOneShot(ms, amp);
                v.vibrate(eff);
            } else {
                v.vibrate(ms);
            }
            buzzCount++;
        } catch (Exception ignored) {
        }
    }

    public String deviceInfo() {
        String model = Build.MANUFACTURER + " " + Build.MODEL;
        return "{\"model\":" + JSONObject.quote(model)
                + ",\"sdk\":" + Build.VERSION.SDK_INT
                + ",\"gyro\":" + (sensors != null && SensorHub.available(this))
                + ",\"buzz\":" + buzzCount
                + ",\"mode\":" + JSONObject.quote(currentMode)
                + ",\"host\":" + JSONObject.quote(lastFoundHost == null ? "" : lastFoundHost) + "}";
    }

    // ---- 存储 ------------------------------------------------------------
    private SharedPreferences prefs() {
        return getSharedPreferences(PREFS, MODE_PRIVATE);
    }

    public String savedHost() {
        String lan = lanHost();
        if (lan != null) {
            return lan;
        }
        String host = prefs().getString(KEY_HOST, null);
        if (host != null && host.length() > 0) {
            return host;
        }
        String url = prefs().getString(KEY_LAST_URL, null);
        if (url != null && url.contains("://")) {
            String rest = url.substring(url.indexOf("://") + 3);
            int slash = rest.indexOf('/');
            if (slash > 0) {
                rest = rest.substring(0, slash);
            }
            if (rest.length() > 0) {
                return rest;
            }
        }
        return null;
    }

    private void rememberLanHost(String hostPort) {
        if (hostPort == null) {
            return;
        }
        if (hostPort.startsWith("127.0.0.1") || hostPort.startsWith("localhost")) {
            return;
        }
        prefs().edit().putString(KEY_LAN_HOST, hostPort).apply();
    }

    public String lanHost() {
        String lan = prefs().getString(KEY_LAN_HOST, null);
        if (lan != null && lan.length() > 0) {
            return lan;
        }
        return null;
    }

    private void saveHost(String host) {
        prefs().edit().putString(KEY_HOST, host).apply();
    }

    private void saveUrl(String url) {
        prefs().edit().putString(KEY_LAST_URL, url).apply();
    }

    // ---- 全屏 ------------------------------------------------------------
    private void applyFullscreen() {
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_FULLSCREEN);
        View decor = getWindow().getDecorView();
        decor.setSystemUiVisibility(
                View.SYSTEM_UI_FLAG_FULLSCREEN
                        | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                        | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                        | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                        | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                        | View.SYSTEM_UI_FLAG_LAYOUT_STABLE);
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus) {
            applyFullscreen();
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        applyFullscreen();
        if (!viewerLoaded && probe == null) {
            restartViewer();
        }
    }

    public void setScreenOrientation(String which) {
        // JS 桥在后台线程，必须切回 UI 线程
        try {
            runOnUiThread(new OrientationUpdate(this, which));
        } catch (Exception ignored) {
        }
    }

    void applyScreenOrientation(String which) {
        try {
            if ("portrait".equals(which)) {
                setRequestedOrientation(android.content.pm.ActivityInfo.SCREEN_ORIENTATION_PORTRAIT);
            } else if ("landscape".equals(which)) {
                setRequestedOrientation(android.content.pm.ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE);
            } else {
                setRequestedOrientation(android.content.pm.ActivityInfo.SCREEN_ORIENTATION_FULL_SENSOR);
            }
        } catch (Exception ignored) {
        }
    }

    // ---- 手柄背景图：挑图 ----
    public void pickImage() {
        try {
            runOnUiThread(new PhotoPickerStart(this));
        } catch (Exception ignored) {
        }
    }

    public String pickedImage() {
        try {
            return PhotoPicker.takeResult();
        } catch (Exception exc) {
            return "";
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, android.content.Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        try {
            PhotoPicker.handleResult(this, requestCode, resultCode, data);
        } catch (Exception ignored) {
        }
    }

    public void setMode(String mode) {
        currentMode = mode == null ? "viewer" : mode;
    }

    /**
     * 拦截手机底部的实体/电容导航键：
     *   最左（菜单/多任务键）→ 鼠标左键
     *   最右（返回键）      → 鼠标右键
     * 中间 Home 键系统不允许拦截，所以没法用。
     * 只在 触控板/空鼠/键盘/手柄 模式下生效；投屏模式下保持原样。
     */
    @Override
    public boolean dispatchKeyEvent(android.view.KeyEvent event) {
        int code = event.getKeyCode();
        boolean navMode = !"viewer".equals(currentMode) && web != null;
        if (navMode) {
            String btn = null;
            if (code == android.view.KeyEvent.KEYCODE_BACK) {
                btn = "right";                                   // 右侧电容键
            } else if (code == android.view.KeyEvent.KEYCODE_MENU
                    || code == android.view.KeyEvent.KEYCODE_APP_SWITCH) {
                btn = "left";                                    // 左侧电容键（部分系统会被先拦截，App 拿不到）
            } else if (code == android.view.KeyEvent.KEYCODE_VOLUME_UP) {
                btn = "left";                                    // 音量+ = 左键（备用）
            } else if (code == android.view.KeyEvent.KEYCODE_VOLUME_DOWN) {
                btn = "right";                                   // 音量- = 右键（备用）
            }
            if (btn != null) {
                String act = event.getAction() == android.view.KeyEvent.ACTION_DOWN ? "down" : "up";
                web.evaluateJavascript("(window.__PM&&__PM.hwButton)?__PM.hwButton('" + btn + "','"
                        + act + "'):0", null);
                return true;
            }
        }
        return super.dispatchKeyEvent(event);
    }

    @Override
    public void onBackPressed() {
        // 在 触控板 / 空鼠 / 键盘 模式里，返回键当成"鼠标左键"
        if (!"viewer".equals(currentMode) && web != null) {
            web.evaluateJavascript("(window.__PM&&__PM.leftClick)?__PM.leftClick():0", null);
            return;
        }
        if (web != null && web.canGoBack() && !splashShowing) {
            web.goBack();
        } else {
            super.onBackPressed();
        }
    }

    @Override
    protected void onDestroy() {
        stopProbe();
        try {
            if (mic != null) {
                mic.stop();
            }
            if (player != null) {
                player.stop();
            }
            if (sensors != null) {
                sensors.stop();
            }
        } catch (Exception ignored) {
        }
        if (web != null) {
            web.destroy();
        }
        super.onDestroy();
    }
}
