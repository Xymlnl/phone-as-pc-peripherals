"""USB / ADB helpers: plug in the cable and the phone opens the viewer.

The server listens on a TCP port.  ``adb reverse`` maps that port onto the
phone's own 127.0.0.1, so the phone browser talks to the PC through the USB
cable without any Wi-Fi, port forwarding or firewall rules.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time

ADB_CANDIDATES = [
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools", "platform-tools", "adb.exe"),
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "platform-tools", "adb.exe"),
    r"F:\dsh综合\tools\platform-tools\adb.exe",
]

# never let adb.exe flash a console window when the agent polls it in the background
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
RUN_FLAGS = {"creationflags": CREATE_NO_WINDOW} if CREATE_NO_WINDOW else {}


def find_adb():
    env = os.environ.get("ADB")
    if env and os.path.isfile(env):
        return env
    for cand in ADB_CANDIDATES:
        cand = os.path.abspath(cand)
        if os.path.isfile(cand):
            return cand
    found = shutil.which("adb")
    return found


APP_PACKAGE = "cn.dsh.phonemonitor"


class Adb:
    def __init__(self, exe=None, quiet=True):
        self.exe = exe or find_adb()
        self.quiet = quiet

    @property
    def available(self):
        return bool(self.exe and os.path.isfile(self.exe))

    def run(self, *args, timeout=15):
        if not self.available:
            return 1, "", "adb not found"
        try:
            p = subprocess.run([self.exe] + list(args), capture_output=True,
                               timeout=timeout, text=True,
                               encoding="utf-8", errors="replace", **RUN_FLAGS)
            return p.returncode, p.stdout or "", p.stderr or ""
        except subprocess.TimeoutExpired:
            return 1, "", "timeout"
        except Exception as exc:  # pragma: no cover
            return 1, "", str(exc)

    # -- queries -----------------------------------------------------------
    def devices(self):
        """-> list of (serial, state)."""
        code, out, _ = self.run("devices")
        result = []
        for line in out.splitlines()[1:]:
            line = line.strip()
            if not line or "\t" not in line:
                continue
            serial, state = line.split("\t")[:2]
            result.append((serial.strip(), state.strip()))
        return result

    def online_serials(self):
        return [s for s, st in self.devices() if st == "device"]

    # -- actions -----------------------------------------------------------
    def reverse(self, serial, port):
        code, out, err = self.run("-s", serial, "reverse", "tcp:%d" % port, "tcp:%d" % port)
        return code == 0

    def remove_reverse(self, serial, port):
        self.run("-s", serial, "reverse", "--remove", "tcp:%d" % port)

    def open_url(self, serial, url):
        code, out, err = self.run(
            "-s", serial, "shell", "am", "start", "-a", "android.intent.action.VIEW",
            "-d", url, timeout=20)
        return code == 0

    def has_app(self, serial):
        code, out, _ = self.run("-s", serial, "shell", "pm", "list", "packages", APP_PACKAGE)
        return APP_PACKAGE in (out or "")

    def open_viewer(self, serial, url=None):
        """Launch our own app when it is installed, else fall back to a browser."""
        if self.has_app(serial):
            code, _, _ = self.run("-s", serial, "shell", "am", "start", "-n",
                                  APP_PACKAGE + "/.MainActivity", timeout=20)
            if code == 0:
                return True
        if url:
            return self.open_url(serial, url)
        return False

    def wake(self, serial):
        self.run("-s", serial, "shell", "input", "keyevent", "KEYCODE_WAKEUP")
        self.run("-s", serial, "shell", "wm", "dismiss-keyguard")

    def keep_screen_on(self, serial):
        # while charging the device keeps the display on; also raise the timeout
        self.run("-s", serial, "shell", "svc", "power", "stayon", "true")
        self.run("-s", serial, "shell", "settings", "put", "system", "screen_off_timeout", "1800000")

    def rotate_landscape(self, serial):
        self.run("-s", serial, "shell", "settings", "put", "system", "accelerometer_rotation", "0")
        self.run("-s", serial, "shell", "settings", "put", "system", "user_rotation", "1")


class UsbWatcher(threading.Thread):
    """Polls adb; whenever a device shows up it wires adb reverse and launches
    the viewer page on the phone."""

    def __init__(self, port, adb: Adb, url=None, on_device=None, interval=2.0):
        super().__init__(daemon=True, name="usb-watcher")
        self.port = port
        self.adb = adb
        self.url = url or ("http://127.0.0.1:%d/" % port)
        self.on_device = on_device
        self.interval = interval
        self.stop_flag = threading.Event()
        self.ready_serials = set()

    def run(self):
        while not self.stop_flag.is_set():
            try:
                serials = self.adb.online_serials() if self.adb.available else []
                for serial in serials:
                    if serial in self.ready_serials:
                        continue
                    if self.adb.reverse(serial, self.port):
                        self.ready_serials.add(serial)
                        self.adb.wake(serial)
                        self.adb.keep_screen_on(serial)
                        if self.url:
                            time.sleep(0.4)
                            self.adb.open_viewer(serial, self.url)
                        if self.on_device:
                            self.on_device(serial)
                # drop devices that went away
                gone = self.ready_serials - set(serials)
                for serial in gone:
                    self.ready_serials.discard(serial)
            except Exception:
                pass
            self.stop_flag.wait(self.interval)

    def stop(self):
        self.stop_flag.set()


def lan_addresses():
    """Best-effort list of this machine's IPv4 addresses."""
    addresses = []
    try:
        p = subprocess.run(["ipconfig"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=8, **RUN_FLAGS)
        for line in p.stdout.splitlines():
            line = line.strip()
            if "IPv4" in line and ":" in line:
                addr = line.split(":")[-1].strip()
                if addr and addr not in addresses:
                    addresses.append(addr)
    except Exception:
        pass
    return addresses