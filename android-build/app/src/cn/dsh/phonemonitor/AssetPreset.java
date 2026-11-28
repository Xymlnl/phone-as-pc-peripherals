package cn.dsh.phonemonitor;

/** 等待页加载完后把上次用过的地址填进输入框。 */
public class AssetPreset implements Runnable {

    private final MainActivity activity;
    private final String host;

    public AssetPreset(MainActivity activity, String host) {
        this.activity = activity;
        this.host = host;
    }

    @Override
    public void run() {
        activity.presetHost(host);
    }
}