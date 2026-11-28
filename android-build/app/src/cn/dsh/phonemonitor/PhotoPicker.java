package cn.dsh.phonemonitor;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.net.Uri;
import android.util.Base64;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;

/**
 * 让用户从系统相册/文件里挑一张图，缩到合适大小后以 base64 JPEG 交给页面，
 * 页面把它当手柄界面的背景。
 *
 * 为什么不用 <input type=file>：WebView 默认不处理文件选择，要额外接 WebChromeClient；
 * 走 JS 桥更简单，而且能顺便在原生里压缩，避免 base64 太大塞不进 localStorage。
 */
public class PhotoPicker {

    public static final int REQUEST_CODE = 2001;
    private static final int MAX_SIDE = 1440;
    private static final int QUALITY = 85;

    private static volatile String lastResult = null;

    public static void start(Activity activity) {
        lastResult = null;
        try {
            Intent intent = new Intent(Intent.ACTION_GET_CONTENT);
            intent.setType("image/*");
            intent.addCategory(Intent.CATEGORY_OPENABLE);
            activity.startActivityForResult(intent, REQUEST_CODE);
        } catch (Exception exc) {
            lastResult = "ERROR:" + exc.getMessage();
        }
    }

    public static void handleResult(Activity activity, int requestCode, int resultCode, Intent data) {
        if (requestCode != REQUEST_CODE) {
            return;
        }
        if (resultCode != Activity.RESULT_OK || data == null || data.getData() == null) {
            lastResult = "CANCEL";
            return;
        }
        Uri uri = data.getData();
        InputStream in = null;
        try {
            in = activity.getContentResolver().openInputStream(uri);
            BitmapFactory.Options opts = new BitmapFactory.Options();
            opts.inJustDecodeBounds = true;
            BitmapFactory.decodeStream(in, null, opts);
            if (in != null) {
                in.close();
            }
            in = null;

            int sample = 1;
            int maxSide = Math.max(opts.outWidth, opts.outHeight);
            while (maxSide / sample > MAX_SIDE * 2) {
                sample *= 2;
            }
            BitmapFactory.Options opts2 = new BitmapFactory.Options();
            opts2.inSampleSize = Math.max(1, sample);
            in = activity.getContentResolver().openInputStream(uri);
            Bitmap bmp = BitmapFactory.decodeStream(in, null, opts2);
            if (bmp == null) {
                lastResult = "ERROR:解码失败";
                return;
            }
            // 再按比例缩到 MAX_SIDE 以内
            int w = bmp.getWidth();
            int h = bmp.getHeight();
            int big = Math.max(w, h);
            if (big > MAX_SIDE) {
                float scale = (float) MAX_SIDE / big;
                Bitmap scaled = Bitmap.createScaledBitmap(bmp, Math.round(w * scale),
                        Math.round(h * scale), true);
                if (scaled != bmp) {
                    bmp.recycle();
                }
                bmp = scaled;
            }
            ByteArrayOutputStream buf = new ByteArrayOutputStream();
            bmp.compress(Bitmap.CompressFormat.JPEG, QUALITY, buf);
            bmp.recycle();
            lastResult = Base64.encodeToString(buf.toByteArray(), Base64.NO_WRAP);
        } catch (Exception exc) {
            lastResult = "ERROR:" + exc.getMessage();
        } finally {
            try {
                if (in != null) {
                    in.close();
                }
            } catch (Exception ignored) {
            }
        }
    }

    /** 页面轮询来取结果；取过一次就清空。返回空串表示还没好。 */
    public static String takeResult() {
        String value = lastResult;
        if ("CANCEL".equals(value)) {
            lastResult = null;
            return "CANCEL";
        }
        if (value == null) {
            return "";
        }
        lastResult = null;
        return value;
    }
}
