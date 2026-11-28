package cn.dsh.phonemonitor;

/** 把"画面页校验结果"切回 UI 线程处理（WebView 回调来自 JavaBridge 线程）。 */
public class ViewerCheckUpdate implements Runnable {

    private final MainActivity activity;
    private final String url;
    private final boolean ok;

    public ViewerCheckUpdate(MainActivity activity, String url, boolean ok) {
        this.activity = activity;
        this.url = url;
        this.ok = ok;
    }

    @Override
    public void run() {
        activity.onViewerChecked(url, ok);
    }
}
