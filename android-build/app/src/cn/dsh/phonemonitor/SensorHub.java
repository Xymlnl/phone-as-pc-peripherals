package cn.dsh.phonemonitor;

import android.content.Context;
import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;
import android.os.SystemClock;
import android.view.Surface;
import android.view.WindowManager;
import android.view.Display;

/**
 * 传感器汇总：陀螺仪/加速度/光线/距离/磁场。
 *
 * 页面通过 PMBridge.sensorJson() 轮询，所以不需要往 JS 里推事件（省电、也不会刷屏）。
 * 用具名类实现回调：d8 遇到匿名内部类会崩，这是这台机器上的老问题。
 */
public class SensorHub implements SensorEventListener {

    private final SensorManager manager;
    private Sensor gyro;
    private Sensor accel;
    private Sensor light;
    private Sensor proximity;
    private Sensor magnetic;
    private Sensor rotation;
    private Sensor linear;

    private final float[] gyroV = new float[3];
    private final float[] accelV = new float[3];
    private final float[] magV = new float[3];
    private float lightV = -1f;
    private float proxV = -1f;
    private long gyroTs = 0;
    private long accelTs = 0;
    private volatile int accelN = 0;
    private final float[] rotVecV = new float[4];
    private final float[] linV = new float[3];
    private long linTs = 0;
    private volatile boolean rotVecOk = false;
    private long rotVecTs = 0;
    private volatile boolean running = false;

    private final Context appContext;
    private final float[] remap = new float[9];

    public SensorHub(Context context) {
        appContext = context.getApplicationContext();
        manager = (SensorManager) context.getSystemService(Context.SENSOR_SERVICE);
        if (manager != null) {
            gyro = manager.getDefaultSensor(Sensor.TYPE_GYROSCOPE);
            accel = manager.getDefaultSensor(Sensor.TYPE_ACCELEROMETER);
            light = manager.getDefaultSensor(Sensor.TYPE_LIGHT);
            proximity = manager.getDefaultSensor(Sensor.TYPE_PROXIMITY);
            magnetic = manager.getDefaultSensor(Sensor.TYPE_MAGNETIC_FIELD);
            rotation = manager.getDefaultSensor(Sensor.TYPE_ROTATION_VECTOR);
            linear = manager.getDefaultSensor(Sensor.TYPE_LINEAR_ACCELERATION);
        }
    }

    public static boolean available(Context context) {
        SensorManager m = (SensorManager) context.getSystemService(Context.SENSOR_SERVICE);
        return m != null && m.getDefaultSensor(Sensor.TYPE_GYROSCOPE) != null;
    }

    public void start() {
        if (manager == null || running) {
            return;
        }
        running = true;
        try {
            if (gyro != null) {
                manager.registerListener(this, gyro, SensorManager.SENSOR_DELAY_GAME);
            }
            if (accel != null) {
                manager.registerListener(this, accel, SensorManager.SENSOR_DELAY_GAME);
            }
            if (light != null) {
                manager.registerListener(this, light, SensorManager.SENSOR_DELAY_NORMAL);
            }
            if (proximity != null) {
                manager.registerListener(this, proximity, SensorManager.SENSOR_DELAY_NORMAL);
            }
            if (magnetic != null) {
                manager.registerListener(this, magnetic, SensorManager.SENSOR_DELAY_UI);
            }
            if (rotation != null) {
                manager.registerListener(this, rotation, SensorManager.SENSOR_DELAY_GAME);
            }
            if (linear != null) {
                manager.registerListener(this, linear, SensorManager.SENSOR_DELAY_GAME);
            }
        } catch (Exception ignored) {
        }
    }

    public void stop() {
        running = false;
        try {
            if (manager != null) {
                manager.unregisterListener(this);
            }
        } catch (Exception ignored) {
        }
    }

    @Override
    public void onSensorChanged(SensorEvent event) {
        int type = event.sensor.getType();
        if (type == Sensor.TYPE_GYROSCOPE) {
            gyroV[0] = event.values[0];
            gyroV[1] = event.values[1];
            gyroV[2] = event.values[2];
            gyroTs = event.timestamp;
        } else if (type == Sensor.TYPE_ACCELEROMETER) {
            accelN++;
            accelV[0] = event.values[0];
            accelV[1] = event.values[1];
            accelV[2] = event.values[2];
            accelTs = event.timestamp;
        } else if (type == Sensor.TYPE_LIGHT) {
            lightV = event.values[0];
        } else if (type == Sensor.TYPE_PROXIMITY) {
            proxV = event.values[0];
        } else if (type == Sensor.TYPE_MAGNETIC_FIELD) {
            magV[0] = event.values[0];
            magV[1] = event.values[1];
            magV[2] = event.values[2];
        } else if (type == Sensor.TYPE_LINEAR_ACCELERATION) {
            linV[0] = event.values[0];
            linV[1] = event.values[1];
            linV[2] = event.values[2];
            linTs = event.timestamp;
        } else if (type == Sensor.TYPE_ROTATION_VECTOR) {
            int n = Math.min(event.values.length, 4);
            for (int i = 0; i < n; i++) {
                rotVecV[i] = event.values[i];
            }
            rotVecOk = true;
            rotVecTs = event.timestamp;
        }
    }

    @Override
    public void onAccuracyChanged(Sensor sensor, int accuracy) {
    }

    /**
     * 世界坐标系里的"向上"线性加速度（m/s²），正值=手机正在往上加速，
     * 负值=往下加速。空鼠靠它实现"把手机往上抬 → 指针往上"。
     */
    private float linearUp() {
        long now = SystemClock.elapsedRealtimeNanos();
        if (linTs <= 0 || (now - linTs) > 1000000000L) {
            return 0f;
        }
        double ax = accelV[0], ay = accelV[1], az = accelV[2];
        double n = Math.sqrt(ax * ax + ay * ay + az * az);
        if (n < 0.5) {
            return 0f;
        }
        // 静止时加速度计读到的方向就是"上"
        double ux = ax / n, uy = ay / n, uz = az / n;
        double up = linV[0] * ux + linV[1] * uy + linV[2] * uz;
        return (float) up;
    }

    /** 给页面轮询用：一次拿到所有传感器状态（JSON 字符串）。 */
    public String json() {
        long now = SystemClock.elapsedRealtimeNanos();
        boolean gyroFresh = gyroTs > 0 && (now - gyroTs) < 1000000000L;
        float gx = gyroFresh ? deg(gyroV[0]) : 0f;
        float gy = gyroFresh ? deg(gyroV[1]) : 0f;
        float gz = gyroFresh ? deg(gyroV[2]) : 0f;
        String tilt = accelTilt();
        float[] ori = orientation();
        return "{\"ok\":" + (gyro != null)
                + ",\"hasGyro\":" + (gyro != null)
                + ",\"hasLight\":" + (light != null)
                + ",\"hasProx\":" + (proximity != null)
                + ",\"hasAccel\":" + (accel != null)
                + ",\"accelN\":" + accelN
                + ",\"hasLinear\":" + (linear != null)
                + ",\"lu\":" + r(linearUp())
                + ",\"gx\":" + r(gx) + ",\"gy\":" + r(gy) + ",\"gz\":" + r(gz)
                + ",\"ax\":" + r(accelV[0]) + ",\"ay\":" + r(accelV[1]) + ",\"az\":" + r(accelV[2])
                + ",\"mx\":" + r(magV[0]) + ",\"my\":" + r(magV[1]) + ",\"mz\":" + r(magV[2])
                + ",\"rotvec\":" + rotVecOk
                + ",\"rotation\":" + displayRotation()
                + ",\"yaw\":" + r(ori[0]) + ",\"pitch\":" + r(ori[1]) + ",\"roll\":" + r(ori[2])
                + ",\"light\":" + r(lightV) + ",\"prox\":" + r(proxV)
                + ",\"tilt\":" + tilt + "}";
    }

    /**
     * 设备朝向（度）：yaw=左右转（罗盘方位）、pitch=前后俯仰、roll=左右翻滚。
     * 空鼠就用 yaw/pitch 的增量，跟手机怎么拿没关系。
     */
    private final float[] rot = new float[9];
    private final float[] oriV = new float[3];

    private float[] orientation() {
        oriV[0] = oriV[1] = oriV[2] = 0f;
        long now = SystemClock.elapsedRealtimeNanos();
        if (rotVecOk && rotVecTs > 0 && (now - rotVecTs) < 2000000000L) {
            try {
                SensorManager.getRotationMatrixFromVector(rot, rotVecV);
                applyDisplayRotation();
                SensorManager.getOrientation(remap, oriV);
                oriV[0] = deg(oriV[0]);
                oriV[1] = deg(oriV[1]);
                oriV[2] = deg(oriV[2]);
                return oriV;
            } catch (Exception ignored) {
            }
        }
        if (magV[0] == 0f && magV[1] == 0f && magV[2] == 0f) {
            return oriV;
        }
        try {
            if (SensorManager.getRotationMatrix(rot, null, accelV, magV)) {
                applyDisplayRotation();
                SensorManager.getOrientation(remap, oriV);
                oriV[0] = deg(oriV[0]);
                oriV[1] = deg(oriV[1]);
                oriV[2] = deg(oriV[2]);
            }
        } catch (Exception ignored) {
        }
        return oriV;
    }

    /**
     * 重力方向换算成"手机往哪边倾"：横屏使用，返回 [-1..1] 的水平/垂直倾斜量，
     * 用来做"倾斜滚动"和水平仪，比原始加速度好用。
     */
    private String accelTilt() {
        double ax = accelV[0];
        double ay = accelV[1];
        double az = accelV[2];
        double norm = Math.sqrt(ax * ax + ay * ay + az * az);
        if (norm < 0.1) {
            return "[0,0]";
        }
        double roll = Math.atan2(ax, Math.sqrt(ay * ay + az * az)) * 180.0 / Math.PI;
        double pitch = Math.atan2(ay, Math.sqrt(ax * ax + az * az)) * 180.0 / Math.PI;
        return "[" + r((float) roll) + "," + r((float) pitch) + "]";
    }

    private int displayRotation() {
        try {
            WindowManager wm = (WindowManager) appContext.getSystemService(Context.WINDOW_SERVICE);
            return wm.getDefaultDisplay().getRotation() * 90;
        } catch (Exception ignored) {
            return -1;
        }
    }

    /** 把设备坐标系的旋转矩阵重映射到"屏幕坐标系"：横屏时屏幕的上下就是 y 轴。 */
    private void applyDisplayRotation() {
        System.arraycopy(rot, 0, remap, 0, 9);
        int rotation = 0;
        try {
            WindowManager wm = (WindowManager) appContext.getSystemService(Context.WINDOW_SERVICE);
            Display display = wm.getDefaultDisplay();
            rotation = display.getRotation();
        } catch (Exception ignored) {
        }
        try {
            if (rotation == Surface.ROTATION_90) {
                SensorManager.remapCoordinateSystem(rot, SensorManager.AXIS_Y,
                        SensorManager.AXIS_MINUS_X, remap);
            } else if (rotation == Surface.ROTATION_270) {
                SensorManager.remapCoordinateSystem(rot, SensorManager.AXIS_MINUS_Y,
                        SensorManager.AXIS_X, remap);
            } else if (rotation == Surface.ROTATION_180) {
                SensorManager.remapCoordinateSystem(rot, SensorManager.AXIS_MINUS_X,
                        SensorManager.AXIS_MINUS_Y, remap);
            }
        } catch (Exception ignored) {
        }
    }

    private static float deg(float rad) {
        return (float) (rad * 180.0 / Math.PI);
    }

    private static float r(float v) {
        if (Float.isNaN(v) || Float.isInfinite(v)) {
            return 0f;
        }
        return Math.round(v * 100f) / 100f;
    }
}