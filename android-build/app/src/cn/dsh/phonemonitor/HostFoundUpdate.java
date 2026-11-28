package cn.dsh.phonemonitor;

/** 找到主机后切到画面页（切回 UI 线程，WebView 只能在主线程调用）。 */
public class HostFoundUpdate implements Runnable {

    private final MainActivity activity;
    private final String hostPort;

    public HostFoundUpdate(MainActivity activity, String hostPort) {
        this.activity = activity;
        this.hostPort = hostPort;
    }

    @Override
    public void run() {
        activity.applyHostFound(hostPort);
    }
}