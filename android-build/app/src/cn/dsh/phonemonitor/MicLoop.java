package cn.dsh.phonemonitor;

/** 麦克风采集循环（具名类：d8 对匿名内部类会崩）。 */
public class MicLoop implements Runnable {

    private final MicCapture owner;

    public MicLoop(MicCapture owner) {
        this.owner = owner;
    }

    @Override
    public void run() {
        owner.pump();
    }
}