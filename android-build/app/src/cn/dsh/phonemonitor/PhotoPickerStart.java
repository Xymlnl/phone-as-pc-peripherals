package cn.dsh.phonemonitor;

/** 在 UI 线程打开图片选择器。 */
public class PhotoPickerStart implements Runnable {

    private final MainActivity activity;

    public PhotoPickerStart(MainActivity activity) {
        this.activity = activity;
    }

    @Override
    public void run() {
        PhotoPicker.start(activity);
    }
}
