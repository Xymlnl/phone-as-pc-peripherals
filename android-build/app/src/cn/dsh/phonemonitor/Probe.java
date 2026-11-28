package cn.dsh.phonemonitor;

import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.net.URL;

/** 判断某个 "ip:port" 上真的有我们的服务在跑。 */
public class Probe {

    /** 只判断端口通不通（快，但 adb reverse 会"假通"，所以只用它做初筛）。 */
    public static boolean connectHost(String hostPort, int timeoutMs) {
        String[] parts = split(hostPort);
        if (parts == null) {
            return false;
        }
        return connect(parts[0], parseInt(parts[1], 8787), timeoutMs);
    }

    public static boolean connect(String host, int port, int timeoutMs) {
        Socket socket = new Socket();
        try {
            socket.connect(new InetSocketAddress(host, port), timeoutMs);
            return true;
        } catch (Exception e) {
            return false;
        } finally {
            try {
                socket.close();
            } catch (Exception ignored) {
            }
        }
    }

    /** 真正问一次 /api/status，返回 ok:true 才算主机在。 */
    public static boolean httpOk(String hostPort, int timeoutMs) {
        String[] parts = split(hostPort);
        if (parts == null) {
            return false;
        }
        int port = parseInt(parts[1], 8787);
        HttpURLConnection conn = null;
        try {
            URL url = new URL("http://" + parts[0] + ":" + port + "/api/status");
            conn = (HttpURLConnection) url.openConnection();
            conn.setConnectTimeout(timeoutMs);
            conn.setReadTimeout(timeoutMs);
            conn.setRequestMethod("GET");
            conn.setUseCaches(false);
            conn.setRequestProperty("Connection", "close");
            int code = conn.getResponseCode();
            if (code != 200) {
                return false;
            }
            InputStream in = conn.getInputStream();
            byte[] buffer = new byte[128];
            int read = in.read(buffer);
            if (read <= 0) {
                return false;
            }
            String text = new String(buffer, 0, read, "UTF-8");
            return text.indexOf("\"ok\": true") >= 0 || text.indexOf("\"ok\":true") >= 0;
        } catch (Exception e) {
            return false;
        } finally {
            if (conn != null) {
                conn.disconnect();
            }
        }
    }

    private static String[] split(String hostPort) {
        if (hostPort == null) {
            return null;
        }
        String host = hostPort;
        String port = "8787";
        int colon = hostPort.lastIndexOf(':');
        if (colon > 0) {
            host = hostPort.substring(0, colon);
            port = hostPort.substring(colon + 1);
        }
        if (host.length() == 0) {
            return null;
        }
        return new String[]{host, port};
    }

    private static int parseInt(String text, int fallback) {
        try {
            return Integer.parseInt(text);
        } catch (NumberFormatException e) {
            return fallback;
        }
    }
}