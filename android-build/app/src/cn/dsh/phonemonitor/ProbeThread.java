package cn.dsh.phonemonitor;

/**
 * 后台一直找主机：先试数据线（adb reverse 的 127.0.0.1），再试上次用过的地址，
 * 最后在局域网里广播发现。找到就把界面切到真正的画面页。
 *
 * 为了启动快：超时都压短，每轮之间只等 0.8 秒。
 */
public class ProbeThread extends Thread {

    private static final int USB_TIMEOUT = 700;
    private static final int SAVED_TIMEOUT = 700;
    private static final int DISCOVERY_TIMEOUT = 700;
    private static final long ROUND_PAUSE = 800;

    private final MainActivity activity;
    private volatile boolean stopped = false;

    public ProbeThread(MainActivity activity) {
        this.activity = activity;
        setName("host-probe");
        setDaemon(true);
    }

    public void stopProbe() {
        stopped = true;
    }

    @Override
    public void run() {
        int round = 0;
        while (!stopped && !activity.isFinishing()) {
            round++;

            // 1) 数据线：adb reverse 通了的话 127.0.0.1 就是电脑
            activity.postStatus("正在检查数据线通道…", round);
            if (Probe.httpOk(MainActivity.USB_HOST, USB_TIMEOUT)) {
                activity.onHostFound(MainActivity.USB_HOST);
                return;
            }

            // 2) 上次用过的地址（可能是 Wi-Fi 的 IP）
            String saved = activity.savedHost();
            if (saved != null && !saved.equals(MainActivity.USB_HOST)) {
                if (Probe.httpOk(saved, SAVED_TIMEOUT)) {
                    activity.onHostFound(saved);
                    return;
                }
            }

            // 3) 局域网广播发现（主机端 UDP 8788 会回应）
            activity.postStatus("正在局域网里寻找电脑…", round);
            String found = Discovery.findHost(DISCOVERY_TIMEOUT);
            if (found != null) {
                activity.postDiscovered(found);
                if (Probe.httpOk(found, 700)) {
                    activity.onHostFound(found);
                    return;
                }
            }

            activity.postStatus("还没找到主机：电脑要先进桌面（开机后 20~60 秒），手机和电脑要在同一网络/数据线插好",
                    round);
            try {
                Thread.sleep(ROUND_PAUSE);
            } catch (InterruptedException e) {
                return;
            }
        }
    }
}