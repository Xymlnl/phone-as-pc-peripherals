/* 手机当电脑外设 · 网页原生能力（给 iOS / 没有原生桥的浏览器用）
 *
 * 安卓 App 里页面通过 window.PMBridge 调原生；
 * iPhone 上没有桥，就靠这里用网页 API 顶上：
 *   - 传感器 / 空鼠：DeviceOrientation + DeviceMotion（iOS 13+ 要用户授权，且必须 https）
 *   - 麦克风：getUserMedia 采集 → 重采样 16k 单声道 s16le → 交给页面发 amic
 *   - 听筒/外放：Web Audio 把电脑推来的 aspk PCM 播放出来
 *
 * 用不了的两件事（不是没做，是浏览器根本不给）：
 *   - 震动：iOS Safari 没有 navigator.vibrate
 *   - 锁定横竖屏：iOS Safari 没有 screen.orientation.lock()
 */
(function () {
  "use strict";

  var MIC_RATE = 16000;          // 主机端要 SAMPLE_RATE=16000
  var SENSOR_HZ = 60;

  var ua = navigator.userAgent || "";
  var isIOS = /iPad|iPhone|iPod/.test(ua) ||
    (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  var secure = (function () {
    try {
      if (window.isSecureContext === true) return true;
    } catch (e) {}
    return location.protocol === "https:" || location.hostname === "localhost" ||
      location.hostname === "127.0.0.1";
  })();

  function log() {
    try { console.log.apply(console, ["[web]"].concat([].slice.call(arguments))); } catch (e) {}
  }

  // ---------------------------------------------------------------- 传感器
  var sen = {
    on: false, perm: null, err: null,
    ori: null, mot: null, oriAt: 0, motAt: 0,
    bound: false
  };

  function onOrientation(e) {
    sen.ori = { alpha: e.alpha, beta: e.beta, gamma: e.gamma, absolute: !!e.absolute };
    sen.oriAt = Date.now();
  }
  function onMotion(e) {
    sen.mot = {
      rr: e.rotationRate,           // deg/s
      acc: e.acceleration,          // 去掉重力的加速度（g）
      accG: e.accelerationIncludingGravity,
      interval: e.interval
    };
    sen.motAt = Date.now();
  }

  function bindSensorEvents() {
    if (sen.bound) return;
    sen.bound = true;
    window.addEventListener("deviceorientation", onOrientation, true);
    window.addEventListener("devicemotion", onMotion, true);
  }

  function unbindSensorEvents() {
    if (!sen.bound) return;
    sen.bound = false;
    window.removeEventListener("deviceorientation", onOrientation, true);
    window.removeEventListener("devicemotion", onMotion, true);
  }

  function sensorStart(cb) {
    function done(ok, err) {
      sen.on = !!ok;
      sen.err = err || null;
      if (cb) cb(!!ok, err || null);
    }
    if (!window.DeviceOrientationEvent && !window.DeviceMotionEvent) {
      done(false, "浏览器没有传感器接口");
      return;
    }
    bindSensorEvents();

    // iOS 13+ 必须在用户点击里申请权限
    var needPerm = (typeof DeviceOrientationEvent !== "undefined" &&
                    typeof DeviceOrientationEvent.requestPermission === "function");
    if (!needPerm) { done(true); return; }

    DeviceOrientationEvent.requestPermission().then(function (r) {
      sen.perm = r;
      if (r !== "granted") { done(false, "没给传感器权限"); return; }
      if (typeof DeviceMotionEvent !== "undefined" &&
          typeof DeviceMotionEvent.requestPermission === "function") {
        return DeviceMotionEvent.requestPermission().then(function () { done(true); })
          .catch(function () { done(true); });   // 只有朝向权限也能用一部分
      }
      done(true);
    }).catch(function (e) {
      done(false, "传感器权限申请失败：" + (e && e.message ? e.message : e));
    });
  }

  function sensorStop() {
    sen.on = false;
    unbindSensorEvents();
  }

  function num(v, d) {
    return (typeof v === "number" && isFinite(v)) ? v : (d || 0);
  }

  // 把 iOS 的 alpha/beta/gamma 折算成安卓那套 yaw/pitch/roll
  function sensorJson() {
    var o = sen.ori || {};
    var m = sen.mot || {};
    var fresh = (Date.now() - sen.oriAt) < 1500 || (Date.now() - sen.motAt) < 1500;
    if (!fresh) {
      return JSON.stringify({ ok: false, web: true, err: sen.err || "还没收到传感器数据" });
    }
    var rr = m.rr || {};
    var gx = num(rr.alpha);
    var gy = num(rr.beta);
    var gz = num(rr.gamma);
    var accG = m.accG || {};
    var ax = num(accG.x), ay = num(accG.y), az = num(accG.z);

    // 「线性加速度往上」：把去掉重力的加速度投影到重力反方向，再换成 m/s²
    var ua3 = m.acc || {};
    var ux = num(ua3.x), uy = num(ua3.y), uz = num(ua3.z);
    var gn = Math.sqrt(ax * ax + ay * ay + az * az);
    var lu = 0;
    if (gn > 0.1) {
      lu = -(ux * ax + uy * ay + uz * az) / gn * 9.80665;
    }

    return JSON.stringify({
      ok: true, web: true,
      hasGyro: !!m.rr, hasAccel: !!m.accG, hasLinear: !!m.acc, accelN: 1,
      hasLight: false, hasProx: false,
      gx: round(gx), gy: round(gy), gz: round(gz),
      ax: round(ax), ay: round(ay), az: round(az),
      mx: 0, my: 0, mz: 0,
      lu: round(lu),
      rotvec: false, rotation: 0,
      yaw: round(num(o.alpha)), pitch: round(num(o.beta)), roll: round(num(o.gamma)),
      light: -1, prox: -1,
      tilt: ""
    });
  }

  function round(v) {
    return Math.round(v * 100) / 100;
  }

  // ---------------------------------------------------------------- 麦克风
  var mic = {
    on: false, err: null, stream: null, ctx: null, src: null, node: null, sink: null,
    chunk: [], pending: null, pendingLen: 0, level: 0, ratio: 0, frames: 0
  };

  function int16ToB64(i16) {
    var bytes = new Uint8Array(i16.buffer, i16.byteOffset, i16.byteLength);
    var out = "";
    var step = 0x8000;
    for (var i = 0; i < bytes.length; i += step) {
      out += String.fromCharCode.apply(null, bytes.subarray(i, Math.min(i + step, bytes.length)));
    }
    return btoa(out);
  }

  function downsample(input, inRate, outRate) {
    if (outRate >= inRate) return input;
    var ratio = inRate / outRate;
    var n = Math.floor(input.length / ratio);
    var out = new Float32Array(n);
    for (var i = 0; i < n; i++) {
      var start = Math.floor(i * ratio);
      var end = Math.min(input.length, Math.floor((i + 1) * ratio));
      var sum = 0, cnt = 0;
      for (var j = start; j < end; j++) { sum += input[j]; cnt++; }
      out[i] = cnt ? (sum / cnt) : 0;
    }
    return out;
  }

  function micStart(cb) {
    function fail(err) {
      mic.on = false;
      mic.err = err;
      if (cb) cb(false, err);
    }
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      fail(secure ? "浏览器不支持网页麦克风" : "需要 https：电脑端用 --https 启动，手机用 https:// 打开");
      return;
    }
    if (location.protocol === "http:" && !secure) {
      fail("http 页面浏览器不给麦克风权限，需要 https");
      return;
    }
    var constraints = {
      audio: {
        channelCount: 1, echoCancellation: false,
        noiseSuppression: false, autoGainControl: false
      }
    };
    navigator.mediaDevices.getUserMedia(constraints).catch(function () {
      return navigator.mediaDevices.getUserMedia({ audio: true });   // 老设备退一步
    }).then(function (stream) {
      var AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) { fail("浏览器没有 Web Audio"); return; }
      var ctx = new AC();
      var src = ctx.createMediaStreamSource(stream);
      var node = ctx.createScriptProcessor(4096, 1, 1);
      var gain = ctx.createGain();
      gain.gain.value = 0;                  // 别把麦克风原声再放出来
      mic.stream = stream;
      mic.ctx = ctx;
      mic.src = src;
      mic.node = node;
      mic.sink = gain;
      mic.ratio = ctx.sampleRate / MIC_RATE;
      mic.pending = new Int16Array(MIC_RATE);   // 1 秒的缓冲
      mic.pendingLen = 0;
      mic.frames = 0;

      node.onaudioprocess = function (e) {
        if (!mic.on) return;
        var input = e.inputBuffer.getChannelData(0);
        var ds = downsample(input, ctx.sampleRate, MIC_RATE);
        var peak = 0;
        for (var i = 0; i < ds.length; i++) {
          var v = Math.max(-1, Math.min(1, ds[i]));
          var a = v < 0 ? -v : v;
          if (a > peak) peak = a;
          if (mic.pendingLen >= mic.pending.length) break;
          mic.pending[mic.pendingLen++] = v < 0 ? v * 0x8000 : v * 0x7FFF;
        }
        mic.level = mic.level * 0.6 + peak * 0.4;
        mic.frames += ds.length;
      };
      src.connect(node);
      node.connect(gain);
      gain.connect(ctx.destination);
      if (ctx.state === "suspended") ctx.resume();
      mic.on = true;
      mic.err = null;
      if (cb) cb(true, null);
    }).catch(function (e) {
      var msg = e && e.name === "NotAllowedError" ? "你拒绝了麦克风权限" :
        (e && e.message ? e.message : String(e));
      fail(msg);
    });
  }

  function micStop() {
    mic.on = false;
    try { if (mic.node) mic.node.onaudioprocess = null; } catch (e) {}
    try { if (mic.node) mic.node.disconnect(); } catch (e) {}
    try { if (mic.sink) mic.sink.disconnect(); } catch (e) {}
    try { if (mic.src) mic.src.disconnect(); } catch (e) {}
    try { if (mic.ctx) mic.ctx.close(); } catch (e) {}
    try {
      if (mic.stream) {
        mic.stream.getTracks().forEach(function (t) { t.stop(); });
      }
    } catch (e) {}
    mic.stream = mic.ctx = mic.src = mic.node = mic.sink = null;
    mic.pendingLen = 0;
    mic.level = 0;
  }

  // 页面每 60ms 调一次，把攒的采样取走
  function micRead() {
    if (!mic.on || mic.pendingLen <= 0) return "";
    var data = mic.pending.subarray(0, mic.pendingLen);
    var b64 = int16ToB64(data);
    mic.pendingLen = 0;
    return b64;
  }

  function micInfo() {
    return JSON.stringify({
      ok: true, web: true, on: mic.on,
      level: Math.round(Math.min(1, mic.level * 3) * 1000) / 1000,
      frames: mic.frames,
      err: mic.err
    });
  }

  // ---------------------------------------------------------------- 听筒/外放
  var spk = {
    on: false, err: null, ctx: null, node: null, sink: null,
    ring: null, rpos: 0, wpos: 0, avail: 0, played: 0, level: 0, sr: 16000
  };

  function spkStart(cb) {
    var AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) {
      spk.err = "浏览器没有 Web Audio";
      if (cb) cb(false, spk.err);
      return;
    }
    try {
      var ctx = new AC();
      var node = ctx.createScriptProcessor(4096, 0, 1);
      spk.ctx = ctx;
      spk.node = node;
      spk.ring = new Float32Array(Math.max(ctx.sampleRate, MIC_RATE) * 4);
      spk.rpos = spk.wpos = spk.avail = 0;
      spk.played = 0;
      spk.level = 0;
      node.onaudioprocess = function (e) {
        var out = e.outputBuffer.getChannelData(0);
        var ring = spk.ring, n = ring.length;
        var peak = 0;
        for (var i = 0; i < out.length; i++) {
          if (spk.avail > 0) {
            var v = ring[spk.rpos];
            spk.rpos = (spk.rpos + 1) % n;
            spk.avail--;
            out[i] = v;
            var a = v < 0 ? -v : v;
            if (a > peak) peak = a;
          } else {
            out[i] = 0;
          }
        }
        spk.played += out.length;
        spk.level = spk.level * 0.7 + peak * 0.3;
      };
      node.connect(ctx.destination);
      if (ctx.state === "suspended") ctx.resume();
      spk.on = true;
      spk.err = null;
      if (cb) cb(true, null);
    } catch (e) {
      spk.err = e && e.message ? e.message : String(e);
      if (cb) cb(false, spk.err);
    }
  }

  function spkStop() {
    spk.on = false;
    try { if (spk.node) { spk.node.onaudioprocess = null; spk.node.disconnect(); } } catch (e) {}
    try { if (spk.ctx) spk.ctx.close(); } catch (e) {}
    spk.ctx = spk.node = null;
    spk.ring = null;
    spk.rpos = spk.wpos = spk.avail = 0;
    spk.level = 0;
  }

  // 电脑推来一段 PCM（base64 s16le 单声道 16k）
  function spkPush(b64, sr) {
    if (!spk.on || !b64) return 0;
    var raw;
    try { raw = atob(b64); } catch (e) { return 0; }
    if (!raw.length) return 0;
    var n = raw.length >> 1;
    var ratio = spk.ctx.sampleRate / (sr || MIC_RATE);
    var need = Math.ceil(n * ratio) + 4;
    var ring = spk.ring, cap = ring.length;
    var peak = 0;
    function put(v) {
      if (spk.avail >= cap) {                 // 满了就丢掉最老的，保持实时
        spk.rpos = (spk.rpos + 1) % cap;
        spk.avail--;
      }
      ring[spk.wpos] = v;
      spk.wpos = (spk.wpos + 1) % cap;
      spk.avail++;
      var a = v < 0 ? -v : v;
      if (a > peak) peak = a;
    }
    var outN = Math.floor(n * ratio);
    for (var i = 0; i < outN; i++) {
      var pos = i / ratio;
      var i0 = Math.floor(pos);
      var frac = pos - i0;
      var i1 = Math.min(n - 1, i0 + 1);
      var s0 = ((raw.charCodeAt(i0 * 2) & 0xFF) | (raw.charCodeAt(i0 * 2 + 1) << 8));
      var s1 = ((raw.charCodeAt(i1 * 2) & 0xFF) | (raw.charCodeAt(i1 * 2 + 1) << 8));
      if (s0 > 32767) s0 -= 65536;
      if (s1 > 32767) s1 -= 65536;
      put((s0 + (s1 - s0) * frac) / 32768);
    }
    spk.level = spk.level * 0.7 + peak * 0.3;
    return outN;
  }

  function spkInfo() {
    return JSON.stringify({
      ok: true, web: true, on: spk.on,
      played: spk.played, level: Math.round(Math.min(1, spk.level * 2) * 1000) / 1000,
      earpiece: false, err: spk.err
    });
  }

  // ---------------------------------------------------------------- 对外
  window.WEBNATIVE = {
    isIOS: isIOS,
    secure: secure,
    has: {
      sensor: !!(window.DeviceOrientationEvent || window.DeviceMotionEvent),
      mic: !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia),
      spk: !!(window.AudioContext || window.webkitAudioContext)
    },
    sensor: { start: sensorStart, stop: sensorStop, json: sensorJson, state: sen },
    mic: { start: micStart, stop: micStop, read: micRead, info: micInfo, state: mic },
    spk: { start: spkStart, stop: spkStop, push: spkPush, info: spkInfo, state: spk },
    // 给自检用的
    stats: function () {
      return {
        isIOS: isIOS, secure: secure, sensorsOn: sen.on,
        micOn: mic.on, micFrames: mic.frames, micLevel: mic.level,
        spkOn: spk.on, spkPlayed: spk.played, spkAvail: spk.avail,
        err: { sensor: sen.err, mic: mic.err, spk: spk.err }
      };
    }
  };
  log("网页原生能力就绪", WEBNATIVE.has, "secure=" + secure, "iOS=" + isIOS);
})();