package cn.dsh.phonemonitor;

/** 把发现的电脑地址更新到等待页上（切回 UI 线程）。 */
public class AddressUpdate implements Runnable {

    private final MainActivity activity;
    private final String hostPort;

    public AddressUpdate(MainActivity activity, String hostPort) {
        this.activity = activity;
        this.hostPort = hostPort;
    }

    @Override
    public void run() {
        activity.applyDiscovered(hostPort);
    }
}