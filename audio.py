"""Audio bridge: phone microphone -> PC speakers, and PC audio -> phone earpiece.

Everything is PCM s16le mono @ 16 kHz, base64 in JSON text frames on the existing
WebSocket, so no extra ports / no extra protocol work.

  phone -> PC : {"t": "amic", "d": "<b64>"}       (client to server)
  PC -> phone : {"t": "aspk", "d": "<b64>"}       (server to client)

soundcard (WASAPI) is used for playback and for loopback capture of the default
output device.  numpy is used for the int16 / float32 conversion.
"""
from __future__ import annotations

import base64
import collections
import sys
import threading
import time
import traceback
import warnings

import numpy as np

try:
    import soundcard as sc
    from soundcard import SoundcardRuntimeWarning
except Exception:  # pragma: no cover - soundcard missing
    sc = None
    SoundcardRuntimeWarning = Warning

warnings.filterwarnings("ignore", category=SoundcardRuntimeWarning)

SAMPLE_RATE = 16000
CHUNK = 640           # 40 ms
SPK_QUEUE_MAX = 10    # keep < 0.5 s buffered for low latency


def _log(*args):
    print("[audio]", *args, file=sys.stderr, flush=True)


def _b64(payload: bytes) -> str:
    return base64.b64encode(payload).decode("ascii")


def available() -> bool:
    return sc is not None


def list_devices():
    if sc is None:
        return {"ok": False, "error": "没有 soundcard 模块", "speakers": [], "loopbacks": []}
    speakers, loopbacks, mics = [], [], []
    try:
        for spk in sc.all_speakers():
            speakers.append(spk.name)
    except Exception as exc:
        _log("枚举扬声器失败:", exc)
    try:
        for mic in sc.all_microphones(include_loopback=True):
            (loopbacks if getattr(mic, "isloopback", False) else mics).append(mic.name)
    except Exception as exc:
        _log("枚举麦克风失败:", exc)
    return {"ok": True, "speakers": speakers, "loopbacks": loopbacks, "mics": mics}


class AudioBridge:
    """Owns the two audio directions and keeps them mutually exclusive."""

    def __init__(self, app):
        self.app = app
        self.lock = threading.RLock()
        self.mic_on = False          # phone mic -> PC speakers
        self.spk_on = False          # PC output -> phone
        self.mic_queue = collections.deque()
        self.mic_thread = None
        self.spk_thread = None
        self.spk_stop = threading.Event()
        self.speaker_name = None     # PC output used for phone-mic playback
        self.loopback_name = None    # PC output captured for the phone
        self.sender = None           # client send_json function when spk_on
        self.level = 0.0             # last mic level 0..1 (for the phone meter)
        self.spk_sent = 0
        self.mic_frames = 0
        self.error = None

    # -- helpers -----------------------------------------------------------
    def _speaker(self, name=None):
        if sc is None:
            raise RuntimeError("没有 soundcard 模块")
        if name:
            return sc.get_speaker(name)
        spk = sc.default_speaker()
        if spk is None:
            raise RuntimeError("系统没有可用的播放设备")
        return spk

    def _loopback(self, name=None):
        if sc is None:
            raise RuntimeError("没有 soundcard 模块")
        if name:
            return sc.get_microphone(id=name, include_loopback=True)
        spk = sc.default_speaker()
        mic = sc.get_microphone(id=str(spk.name), include_loopback=True)
        if mic is None:
            raise RuntimeError("默认输出设备不支持回环采集")
        return mic

    def state(self):
        with self.lock:
            return {"available": available(), "mic_on": self.mic_on, "spk_on": self.spk_on,
                    "speaker": self.speaker_name, "loopback": self.loopback_name,
                    "level": round(self.level, 3), "error": self.error,
                    "spk_sent": self.spk_sent, "mic_frames": self.mic_frames}

    # -- phone mic -> PC speakers -----------------------------------------
    def start_mic(self, spk_name=None):
        if sc is None:
            self.error = "没有 soundcard 模块"
            return False
        self.stop_spk()
        with self.lock:
            self.speaker_name = spk_name
            self.mic_queue.clear()
            self.mic_on = True
            self.error = None
            self.mic_frames = 0
            self.mic_thread = threading.Thread(target=self._player_loop, daemon=True,
                                               name="audio-player")
            self.mic_thread.start()
        _log("手机麦克风 -> 电脑 已开启，播放到:", self.speaker_name or "默认输出")
        return True

    def stop_mic(self):
        with self.lock:
            self.mic_on = False
            self.mic_queue.clear()
            self.level = 0.0
        if self.mic_thread is not None:
            self.mic_thread.join(timeout=1.0)
            self.mic_thread = None
        return True

    def feed(self, pcm: bytes):
        """PCM s16le mono 16k from the phone."""
        if not self.mic_on or not pcm:
            return
        data = np.frombuffer(pcm, dtype=np.int16)
        if data.size == 0:
            return
        try:
            self.level = float(min(1.0, np.abs(data).max() / 32768.0 * 3.0))
        except Exception:
            pass
        with self.lock:
            if len(self.mic_queue) >= SPK_QUEUE_MAX:
                self.mic_queue.popleft()   # drop the oldest to stay in sync
            self.mic_queue.append(data)

    def _player_loop(self):
        try:
            spk = self._speaker(self.speaker_name)
            with spk.player(samplerate=SAMPLE_RATE, channels=1, blocksize=CHUNK) as player:
                while self.mic_on:
                    with self.lock:
                        chunk = self.mic_queue.popleft() if self.mic_queue else None
                    if chunk is None:
                        time.sleep(0.005)
                        continue
                    buf = chunk.astype(np.float32) / 32768.0
                    player.play(buf.reshape(-1, 1) if buf.ndim == 1 else buf)
                    self.mic_frames += chunk.size
        except Exception as exc:
            self.error = "播放失败: %s" % exc
            _log("播放线程异常:", exc)
            traceback.print_exc()
            self.mic_on = False

    # -- PC output -> phone ------------------------------------------------
    def start_spk(self, sender, loop_name=None):
        if sc is None:
            self.error = "没有 soundcard 模块"
            return False
        self.stop_mic()
        with self.lock:
            self.loopback_name = loop_name
            self.sender = sender
            self.spk_stop.clear()
            self.spk_on = True
            self.error = None
            self.spk_sent = 0
            self.spk_thread = threading.Thread(target=self._capture_loop, daemon=True,
                                               name="audio-capture")
            self.spk_thread.start()
        _log("电脑声音 -> 手机 已开启，采集:", self.loopback_name or "默认输出(回环)")
        return True

    def stop_spk(self):
        with self.lock:
            if not self.spk_on:
                return True
            self.spk_on = False
            self.spk_stop.set()
        if self.spk_thread is not None:
            self.spk_thread.join(timeout=1.5)
            self.spk_thread = None
        self.sender = None
        return True

    def _capture_loop(self):
        try:
            mic = self._loopback(self.loopback_name)
            sender = self.sender
            with mic.recorder(samplerate=SAMPLE_RATE, channels=1, blocksize=CHUNK) as rec:
                while self.spk_on and not self.spk_stop.is_set():
                    data = rec.record(numframes=CHUNK)
                    if data is None or len(data) == 0:
                        continue
                    mono = data[:, 0] if data.ndim > 1 else data
                    pcm = np.clip(mono * 32767.0, -32768, 32767).astype(np.int16)
                    if sender is not None:
                        try:
                            ok = sender({"t": "aspk", "d": _b64(pcm.tobytes()), "sr": SAMPLE_RATE})
                            if not ok:
                                break
                        except Exception:
                            break
                    self.spk_sent += pcm.size
        except Exception as exc:
            self.error = "采集失败: %s" % exc
            _log("采集线程异常:", exc)
            traceback.print_exc()
        finally:
            self.spk_on = False

    # -- control -----------------------------------------------------------
    def handle(self, ev, send_json):
        kind = ev.get("k")
        on = bool(ev.get("on"))
        dev = ev.get("dev")
        try:
            if kind == "mic":
                ok = self.start_mic(dev) if on else self.stop_mic()
            elif kind == "spk":
                ok = self.start_spk(send_json, dev) if on else self.stop_spk()
            elif kind == "off":
                self.stop_mic()
                self.stop_spk()
                ok = True
            else:
                send_json({"t": "audio", "k": kind, "ok": False, "error": "未知类型"})
                return
        except Exception as exc:
            self.error = str(exc)
            send_json({"t": "audio", "k": kind, "on": on, "ok": False, "error": str(exc)})
            return
        send_json({"t": "audio", "k": kind, "on": self.mic_on if kind == "mic" else self.spk_on,
                   "ok": bool(ok), "state": self.state()})

    def shutdown(self):
        try:
            self.stop_mic()
        except Exception:
            pass
        try:
            self.stop_spk()
        except Exception:
            pass