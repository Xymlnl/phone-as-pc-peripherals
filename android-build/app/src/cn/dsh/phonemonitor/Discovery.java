package cn.dsh.phonemonitor;

import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.InetAddress;

/**
 * 局域网自动发现主机：向 8788 端口发一个 UDP 广播，主机端会回自己的端口号。
 * 这样手机不用手输 IP，换网络也能自己找到电脑。
 */
public class Discovery {

    public static final int DISCOVERY_PORT = 8788;
    private static final String MAGIC = "DSH-PHONE-MONITOR?";

    /** 返回 "ip:port"，找不到返回 null。 */
    public static String findHost(int timeoutMs) {
        DatagramSocket socket = null;
        try {
            socket = new DatagramSocket();
            socket.setBroadcast(true);
            socket.setSoTimeout(400);
            byte[] payload = MAGIC.getBytes("UTF-8");
            InetAddress broadcast = InetAddress.getByName("255.255.255.255");
            socket.send(new DatagramPacket(payload, payload.length, broadcast, DISCOVERY_PORT));

            long deadline = System.currentTimeMillis() + timeoutMs;
            byte[] buffer = new byte[512];
            while (System.currentTimeMillis() < deadline) {
                DatagramPacket answer = new DatagramPacket(buffer, buffer.length);
                try {
                    socket.receive(answer);
                } catch (Exception timeout) {
                    continue;
                }
                String text = new String(answer.getData(), 0, answer.getLength(), "UTF-8");
                int port = 8787;
                int index = text.indexOf("\"port\":");
                if (index >= 0) {
                    int start = index + 7;
                    int end = start;
                    while (end < text.length() && Character.isDigit(text.charAt(end))) {
                        end++;
                    }
                    if (end > start) {
                        port = Integer.parseInt(text.substring(start, end));
                    }
                }
                String host = answer.getAddress().getHostAddress();
                return host + ":" + port;
            }
        } catch (Exception ignored) {
            // 广播被系统限制或没有网络：交给上层继续重试
        } finally {
            if (socket != null) {
                socket.close();
            }
        }
        return null;
    }
}