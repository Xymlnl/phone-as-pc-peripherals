package cn.dsh.phonemonitor;

import android.content.Context;
import android.media.AudioAttributes;
import android.media.AudioFormat;
import android.media.AudioManager;
import android.media.AudioTrack;
import android.os.Build;
import android.util.Base64;

import java.util.ArrayDeque;

/**
 * 原生 PCM 播放：把电脑的声音放到手机听筒或外放。
 *
 * 听筒模式需要把音频模式切到 MODE_IN_COMMUNICATION 并关掉免提，
 * 否则 Android 一律走外放（WebView 里的 AudioContext 无法控制这个）。
 */
public class PcmPlayer {

    public static final int RATE = 16000;

    private final Context context;
    private final AudioManager am;
    private final ArrayDeque<short[]> queue = new ArrayDeque<short[]>();
    private AudioTrack track;
    private Thread writer;
    private volatile boolean running = false;
    private volatile boolean earpiece = false;
    private volatile float volume = 1.0f;
    private volatile String error = null;
    private volatile long played = 0;
    private int maxQueue = 40;  // 40 × 40ms = 1.6s

    public PcmPlayer(Context context) {
        this.context = context;
        this.am = (AudioManager) context.getSystemService(Context.AUDIO_SERVICE);
    }

    public synchronized boolean start(boolean useEarpiece) {
        if (running) {
            setEarpiece(useEarpiece);
            return true;
        }
        earpiece = useEarpiece;
        try {
            int min = AudioTrack.getMinBufferSize(RATE, AudioFormat.CHANNEL_OUT_MONO,
                    AudioFormat.ENCODING_PCM_16BIT);
            if (min <= 0) {
                min = RATE * 2;
            }
            if (Build.VERSION.SDK_INT >= 21) {
                AudioAttributes attrs = new AudioAttributes.Builder()
                        .setUsage(earpiece ? AudioAttributes.USAGE_VOICE_COMMUNICATION
                                : AudioAttributes.USAGE_MEDIA)
                        .setContentType(earpiece ? AudioAttributes.CONTENT_TYPE_SPEECH
                                : AudioAttributes.CONTENT_TYPE_MUSIC)
                        .build();
                track = new AudioTrack(attrs, new AudioFormat.Builder()
                        .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                        .setSampleRate(RATE)
                        .setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                        .build(), min * 2, AudioTrack.MODE_STREAM, AudioManager.AUDIO_SESSION_ID_GENERATE);
            } else {
                track = new AudioTrack(AudioManager.STREAM_VOICE_CALL, RATE,
                        AudioFormat.CHANNEL_OUT_MONO, AudioFormat.ENCODING_PCM_16BIT,
                        min * 2, AudioTrack.MODE_STREAM);
            }
            track.setVolume(volume);
            track.play();
            applyRoute(earpiece);
            synchronized (queue) {
                queue.clear();
            }
            running = true;
            played = 0;
            writer = new Thread(new PcmWriter(this));
            writer.setName("pcm-player");
            writer.setDaemon(true);
            writer.start();
            error = null;
            return true;
        } catch (Exception exc) {
            error = "播放初始化失败: " + exc.getMessage();
            stop();
            return false;
        }
    }

    public synchronized void stop() {
        running = false;
        Thread t = writer;
        writer = null;
        if (t != null) {
            try {
                t.join(500);
            } catch (InterruptedException ignored) {
            }
        }
        AudioTrack tr = track;
        track = null;
        if (tr != null) {
            try {
                tr.stop();
            } catch (Exception ignored) {
            }
            try {
                tr.release();
            } catch (Exception ignored) {
            }
        }
        synchronized (queue) {
            queue.clear();
        }
        applyRoute(false);
        restoreMode();
    }

    private void applyRoute(boolean useEarpiece) {
        try {
            if (am == null) {
                return;
            }
            if (useEarpiece) {
                am.setMode(AudioManager.MODE_IN_COMMUNICATION);
                am.setSpeakerphoneOn(false);
            } else {
                am.setSpeakerphoneOn(true);
                am.setMode(AudioManager.MODE_NORMAL);
            }
        } catch (Exception ignored) {
        }
    }

    private void restoreMode() {
        try {
            if (am != null) {
                am.setSpeakerphoneOn(false);
                am.setMode(AudioManager.MODE_NORMAL);
            }
        } catch (Exception ignored) {
        }
    }

    public void setEarpiece(boolean useEarpiece) {
        earpiece = useEarpiece;
        applyRoute(useEarpiece);
    }

    public void setVolume(float v) {
        volume = Math.max(0f, Math.min(1f, v));
        AudioTrack tr = track;
        if (tr != null) {
            try {
                tr.setVolume(volume);
            } catch (Exception ignored) {
            }
        }
    }

    /** base64 的 s16le mono 16k PCM。 */
    public void push(String b64) {
        if (!running || b64 == null || b64.length() == 0) {
            return;
        }
        byte[] raw;
        try {
            raw = Base64.decode(b64, Base64.NO_WRAP);
        } catch (Exception exc) {
            return;
        }
        int n = raw.length / 2;
        if (n <= 0) {
            return;
        }
        short[] pcm = new short[n];
        for (int i = 0; i < n; i++) {
            int lo = raw[i * 2] & 0xff;
            int hi = raw[i * 2 + 1];
            pcm[i] = (short) ((hi << 8) | lo);
        }
        synchronized (queue) {
            while (queue.size() >= maxQueue) {
                queue.pollFirst();
            }
            queue.addLast(pcm);
            queue.notifyAll();
        }
    }

    void pump() {
        while (running) {
            short[] chunk;
            synchronized (queue) {
                chunk = queue.pollFirst();
                if (chunk == null) {
                    try {
                        queue.wait(120);
                    } catch (InterruptedException ignored) {
                    }
                    continue;
                }
            }
            AudioTrack tr = track;
            if (tr == null) {
                continue;
            }
            try {
                int written = tr.write(chunk, 0, chunk.length);
                if (written > 0) {
                    played += written;
                }
            } catch (Exception exc) {
                error = "写入音频失败: " + exc.getMessage();
                break;
            }
        }
    }

    public boolean isRunning() {
        return running;
    }

    public String error() {
        return error;
    }

    public long played() {
        return played;
    }

    public boolean isEarpiece() {
        return earpiece;
    }
}