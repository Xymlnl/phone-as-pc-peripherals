package cn.dsh.phonemonitor;

/** 屏幕方向切换必须回到 UI 线程（JS 桥是后台线程）。 */
public class OrientationUpdate implements Runnable {

    private final MainActivity activity;
    private final String which;

    public OrientationUpdate(MainActivity activity, String which) {
        this.activity = activity;
        this.which = which;
    }

    @Override
    public void run() {
        activity.applyScreenOrientation(which);
    }
}
