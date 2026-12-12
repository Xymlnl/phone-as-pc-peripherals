package cn.dsh.phonemonitor;

import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebView;
import android.webkit.WebViewClient;

/**
 * 页面加载回调（单独一个类，避免匿名内部类让旧版 d8 打 dex 时崩溃）
 */
public class PageClient extends WebViewClient {

    private final MainActivity activity;

    public PageClient(MainActivity activity) {
        this.activity = activity;
    }

    @Override
    public void onPageStarted(WebView view, String url, android.graphics.Bitmap icon) {
        // 挂/摘桥只在 loadTrusted() 和 onPageLoaded() 里做。
        // onPageStarted 是异步派发的，url 可能还是上一次导航的；在这里摘桥会和正在跑的
        // 页面抢 window.PMBridge（老设备上表现为"连上又掉"）。这里只记日志。
        android.util.Log.i("PM", "page started: " + url);
    }

    @Override
    @SuppressWarnings("deprecation")
    public boolean shouldOverrideUrlLoading(WebView view, String url) {
        if (activity.isTrustedUrl(url)) {
            return false;
        }
        activity.onBlockedNavigation(url);
        return true;
    }

    @Override
    public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
        if (request == null || !request.isForMainFrame()) {
            return false;
        }
        String url = request.getUrl() == null ? "" : request.getUrl().toString();
        if (activity.isTrustedUrl(url)) {
            return false;
        }
        activity.onBlockedNavigation(url);
        return true;
    }

    @Override
    public void onPageFinished(WebView view, String url) {
        activity.onPageLoaded(url);
    }

    @Override
    @SuppressWarnings("deprecation")
    public void onReceivedError(WebView view, int errorCode, String description, String failingUrl) {
        activity.onLoadFailed(failingUrl);
    }

    @Override
    public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
        if (request != null && request.isForMainFrame()) {
            activity.onLoadFailed(request.getUrl().toString());
        }
    }
}