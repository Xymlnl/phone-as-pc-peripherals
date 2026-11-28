package cn.dsh.phonemonitor;

/** 把后台线程的状态文本丢回 UI 线程（避免匿名内部类，旧版 d8 会崩）。 */
public class StatusUpdate implements Runnable {

    private final MainActivity activity;
    private final String text;
    private final int round;

    public StatusUpdate(MainActivity activity, String text, int round) {
        this.activity = activity;
        this.text = text;
        this.round = round;
    }

    @Override
    public void run() {
        activity.applyStatus(text, round);
    }
}