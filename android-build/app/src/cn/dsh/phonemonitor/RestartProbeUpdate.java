package cn.dsh.phonemonitor;

/** "重新寻找"按钮 / 网络恢复时重启探测（切回 UI 线程）。 */
public class RestartProbeUpdate implements Runnable {

    private final MainActivity activity;

    public RestartProbeUpdate(MainActivity activity) {
        this.activity = activity;
    }

    @Override
    public void run() {
        activity.applyRestartProbe();
    }
}