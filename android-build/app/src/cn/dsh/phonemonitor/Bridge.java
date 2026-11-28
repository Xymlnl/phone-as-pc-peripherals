package cn.dsh.phonemonitor;

import android.webkit.JavascriptInterface;

/**
 * 页面和原生之间的桥。
 *
 * 注意：这些方法在后台线程被调用，不能直接碰 UI；
 * 也不能有泛型回调（d8 会崩），所以全部用"返回字符串 + 轮询"的方式。
 */
public class Bridge {

    private final MainActivity activity;

    public Bridge(MainActivity activity) {
        this.activity = activity;
    }

    // ---- 连接 ------------------------------------------------------------
    @JavascriptInterface
    public void setHost(String host) {
        activity.manualHost(host);
    }

    @JavascriptInterface
    public void retry() {
        try {
            activity.restartProbe();
        } catch (Exception ignored) {
        }
    }

    @JavascriptInterface
    public void reconnect() {
        try {
            activity.restartProbe();
        } catch (Exception ignored) {
        }
    }

    @JavascriptInterface
    public void copy() {
        try {
            activity.copyAddress();
        } catch (Exception ignored) {
        }
    }

    @JavascriptInterface
    public void viewerReady() {
        activity.onViewerCheckedAsync("", true);
    }

    @JavascriptInterface
    public void viewerBad() {
        activity.onViewerCheckedAsync("", false);
    }

    // ---- 传感器 ----------------------------------------------------------
    @JavascriptInterface
    public String sensorJson() {
        return activity.sensorJson();
    }

    @JavascriptInterface
    public void sensorOn() {
        activity.sensorOn();
    }

    @JavascriptInterface
    public void sensorOff() {
        activity.sensorOff();
    }

    // ---- 麦克风（手机 -> 电脑） ------------------------------------------
    @JavascriptInterface
    public String micStart() {
        return activity.micStart();
    }

    @JavascriptInterface
    public void micStop() {
        activity.micStop();
    }

    @JavascriptInterface
    public String micRead() {
        return activity.micRead();
    }

    @JavascriptInterface
    public String micInfo() {
        return activity.micInfo();
    }

    // ---- 播放（电脑 -> 手机） --------------------------------------------
    @JavascriptInterface
    public String playStart(boolean earpiece) {
        return activity.playStart(earpiece);
    }

    @JavascriptInterface
    public void playStop() {
        activity.playStop();
    }

    @JavascriptInterface
    public void play(String b64) {
        activity.play(b64);
    }

    @JavascriptInterface
    public void playVolume(float v) {
        activity.playVolume(v);
    }

    @JavascriptInterface
    public String playInfo() {
        return activity.playInfo();
    }

    // ---- 杂项 ------------------------------------------------------------
    @JavascriptInterface
    public void setMode(String mode) {
        try {
            activity.setMode(mode);
        } catch (Exception ignored) {
        }
    }

    @JavascriptInterface
    public void setOrientation(String which) {
        try {
            activity.setScreenOrientation(which);
        } catch (Exception ignored) {
        }
    }

    @JavascriptInterface
    public void buzz(int ms) {
        activity.buzz(ms);
    }

    @JavascriptInterface
    public void buzzAmp(int ms, int amp) {
        activity.buzzAmp(ms, amp);
    }

    /** 打开系统图片选择器（给手柄界面换背景） */
    @JavascriptInterface
    public void pickImage() {
        try {
            activity.pickImage();
        } catch (Exception ignored) {
        }
    }

    /** 轮询取图：空串=还没好，"CANCEL"=用户取消，其它=base64 JPEG */
    @JavascriptInterface
    public String pickedImage() {
        try {
            return activity.pickedImage();
        } catch (Exception exc) {
            return "";
        }
    }

    @JavascriptInterface
    public String deviceInfo() {
        return activity.deviceInfo();
    }
}