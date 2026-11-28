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