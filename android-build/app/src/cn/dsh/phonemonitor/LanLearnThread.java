package cn.dsh.phonemonitor;

/**
 * 通过数据线连上以后，顺便在后台广播找一下电脑的 Wi-Fi 地址，
 * 这样手机设置面板里就能看到 "http://192.168.x.x:8787/" 这个地址。
 */
public class LanLearnThread extends Thread {

    private final MainActivity activity;

    public LanLearnThread(MainActivity activity) {
        this.activity = activity;
        setName("lan-learn");
        setDaemon(true);
    }

    @Override
    public void run() {
        try {
            Thread.sleep(1500);
            String found = Discovery.findHost(1500);
            if (found != null && !found.startsWith("127.0.0.1")) {
                activity.postDiscovered(found);
            }
        } catch (Exception ignored) {
        }
    }
}