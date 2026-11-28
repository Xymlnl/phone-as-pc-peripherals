package cn.dsh.phonemonitor;

/** PCM 播放循环（具名类）。 */
public class PcmWriter implements Runnable {

    private final PcmPlayer owner;

    public PcmWriter(PcmPlayer owner) {
        this.owner = owner;
    }

    @Override
    public void run() {
        owner.pump();
    }
}