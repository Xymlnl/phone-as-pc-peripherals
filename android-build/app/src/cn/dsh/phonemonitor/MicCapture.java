package cn.dsh.phonemonitor;

import android.media.AudioFormat;
import android.media.AudioRecord;
import android.media.MediaRecorder;
import android.util.Base64;

/**
 * 原生麦克风采集（16 kHz / 单声道 / 16 bit）。
 *
 * 页面每 60~100ms 调一次 PMBridge.micRead()，把攒下的 PCM 用 base64 取走，
 * 再通过 WebSocket 发给主机。走原生而不是 getUserMedia，是因为
 * WebView 的 getUserMedia 在 http://局域网IP 这种非安全上下文里根本拿不到。
 */
public class MicCapture {

    public static final int RATE = 16000;

    private AudioRecord record;
    private Thread thread;
    private volatile boolean running = false;
    private final byte[] buffer = new byte[RATE * 2 * 2];  // 最多缓存 2 秒
    private int head = 0;   // 写入位置
    private int tail = 0;   // 读取位置
    private int count = 0;  // 已缓存字节数
    private volatile String error = null;
    private volatile long lastTs = 0;
    private volatile float level = 0f;

    public synchronized boolean start() {
        if (running) {
            return true;
        }
        int min = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO,
                AudioFormat.ENCODING_PCM_16BIT);
        if (min <= 0) {
            min = RATE;
        }
        try {
            record = new AudioRecord(MediaRecorder.AudioSource.MIC, RATE,
                    AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, min * 4);
            if (record.getState() != AudioRecord.STATE_INITIALIZED) {
                error = "麦克风初始化失败（可能没有录音权限）";
                record.release();
                record = null;
                return false;
            }
            synchronized (this) {
                head = tail = count = 0;
            }
            running = true;
            record.startRecording();
            thread = new Thread(new MicLoop(this));
            thread.setName("mic-loop");
            thread.setDaemon(true);
            thread.start();
            error = null;
            return true;
        } catch (Exception exc) {
            error = "麦克风打开失败: " + exc.getMessage();
            stop();
            return false;
        }
    }

    public void stop() {
        running = false;
        Thread t = thread;
        thread = null;
        if (t != null) {
            try {
                t.join(600);
            } catch (InterruptedException ignored) {
            }
        }
        AudioRecord rec = record;
        record = null;
        if (rec != null) {
            try {
                rec.stop();
            } catch (Exception ignored) {
            }
            try {
                rec.release();
            } catch (Exception ignored) {
            }
        }
        synchronized (this) {
            head = tail = count = 0;
        }
    }

    public boolean isRunning() {
        return running;
    }

    void pump() {
        AudioRecord rec = record;
        if (rec == null) {
            return;
        }
        byte[] chunk = new byte[640];
        while (running) {
            int read;
            try {
                read = rec.read(chunk, 0, chunk.length);
            } catch (Exception exc) {
                error = "读取麦克风失败: " + exc.getMessage();
                break;
            }
            if (read <= 0) {
                continue;
            }
            push(chunk, read);
        }
    }

    private void push(byte[] data, int len) {
        float peak = 0f;
        for (int i = 0; i + 1 < len; i += 2) {
            int lo = data[i] & 0xff;
            int hi = data[i + 1];
            int v = (short) ((hi << 8) | lo);
            float a = Math.abs(v) / 32768f;
            if (a > peak) {
                peak = a;
            }
        }
        level = peak;
        lastTs = System.currentTimeMillis();
        synchronized (this) {
            for (int i = 0; i < len; i++) {
                if (count >= buffer.length) {
                    // 满了就丢最老的，保证低延迟
                    tail = (tail + 1) % buffer.length;
                    count--;
                }
                buffer[head] = data[i];
                head = (head + 1) % buffer.length;
                count++;
            }
        }
    }

    /** 取走攒下的 PCM，base64 编码；没有数据返回空串。 */
    public String readBase64(int maxBytes) {
        byte[] out;
        synchronized (this) {
            int n = Math.min(count, maxBytes);
            if (n <= 0) {
                return "";
            }
            out = new byte[n];
            for (int i = 0; i < n; i++) {
                out[i] = buffer[tail];
                tail = (tail + 1) % buffer.length;
            }
            count -= n;
        }
        return Base64.encodeToString(out, Base64.NO_WRAP);
    }

    public String error() {
        return error;
    }

    public long lastTs() {
        return lastTs;
    }

    public float level() {
        return level;
    }
}