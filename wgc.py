"""Screen capture built on Windows Graphics Capture (WGC).

``windows_capture`` streams BGRA frames from the desktop compositor without the
slow GDI read-back path: capturing a 1920x1080 monitor costs roughly one frame
copy per update instead of a ~30 ms DWM round trip.

The driver thread keeps the newest frame and hands copies out to readers.
"""
from __future__ import annotations

import threading
import time

import numpy as np
import windows_capture as wc


class WgcCapture:
    def __init__(self, monitor_index: int, cursor_capture: bool = True):
        self.monitor_index = monitor_index
        self.cursor_capture = cursor_capture
        self._lock = threading.Lock()
        self._latest = None          # (width, height, ndarray BGRA)
        self._seq = 0
        self._new_frame = threading.Event()
        self._closed = False
        self._control = None
        self._capture = None
        # optional callable: return False to skip the (8 MB) frame copy
        self.copy_policy = None

    # -- lifecycle ---------------------------------------------------------
    def start(self):
        self._capture = wc.WindowsCapture(
            cursor_capture=self.cursor_capture,
            draw_border=False,
            monitor_index=self.monitor_index,
            minimum_update_interval=0,
        )

        @self._capture.event
        def on_frame_arrived(frame, capture_control):
            policy = self.copy_policy
            if policy is not None:
                try:
                    if not policy():
                        return
                except Exception:
                    pass
            src = frame.frame_buffer
            arr = np.empty((frame.height, frame.width, 4), dtype=np.uint8)
            arr[:] = src[:, :, :4]
            with self._lock:
                self._latest = (frame.width, frame.height, arr)
                self._seq += 1
            self._new_frame.set()

        @self._capture.event
        def on_closed():
            self._closed = True
            self._new_frame.set()

        self._control = self._capture.start_free_threaded()
        return self

    @property
    def closed(self) -> bool:
        return self._closed

    def stop(self):
        if self._control is not None:
            try:
                self._control.stop()
            except Exception:
                pass
            self._control = None

    # -- reading -----------------------------------------------------------
    @property
    def seq(self) -> int:
        with self._lock:
            return self._seq

    @property
    def size(self):
        with self._lock:
            if self._latest:
                return self._latest[0], self._latest[1]
        return None

    def latest(self):
        """-> (seq, width, height, ndarray) or None."""
        with self._lock:
            if self._latest is None:
                return None
            w, h, arr = self._latest
            return self._seq, w, h, arr

    def wait_frame(self, since_seq: int, timeout: float = 1.0):
        """Block until a frame newer than *since_seq* exists (or timeout)."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            with self._lock:
                if self._seq > since_seq and self._latest is not None:
                    w, h, arr = self._latest
                    return self._seq, w, h, arr
            if self._closed:
                return None
            self._new_frame.wait(min(0.05, max(0.005, deadline - time.time())))
            self._new_frame.clear()
        return None


def list_monitors():
    """Enumerate monitors in the same order WGC/EnumDisplayMonitors use."""
    from vdd import enum_monitors
    return enum_monitors()