/**
 * NecroClaw 3D Simulator — HUD Controller, 12864 ST7920 LCD Decoder,
 * RTX Control Bindings & WebAudio Piezo Engine.
 *
 * Exports:
 *   createHudAudio({
 *     onState, onLcdCanvas, onCameraPreset, onLcdTheme,
 *     onToggleRayTrace, onToggleAutoPt, onToggleWorld, onToggleGlass, onSnap
 *   }) -> { start(), stop(), getLcdCanvas(), setMuted(bool), updateRenderStatus(info) }
 */

const LCD_W = 128;
const LCD_H = 64;

const LCD_THEMES = {
  green: { bg: [143, 184, 52], fg: [14, 38, 11], cssBg: "#8fb834", cssFg: "#0e260b", label: "GREEN" },
  amber: { bg: [232, 162, 46], fg: [34, 18, 4], cssBg: "#e8a22e", cssFg: "#221204", label: "AMBER" },
};

// Authentic piezo square-wave chiptune patterns matching STM32 buzzer.cpp cues
const SFX_PATTERNS = {
  BOOT:  [[392, 0.08], [523, 0.08], [659, 0.08], [784, 0.16]],
  COIN:  [[988, 0.07], [1319, 0.14]],
  DROP:  [[440, 0.06], [349, 0.06], [262, 0.10]],
  CLICK: [[1240, 0.025]],
  WIN:   [[523, 0.08], [659, 0.08], [784, 0.08], [1047, 0.12], [784, 0.07], [1047, 0.24]],
  MISS:  [[330, 0.11], [277, 0.11], [220, 0.22]],
  FAULT: [[180, 0.14], [0, 0.05], [140, 0.18], [0, 0.05], [180, 0.14]],
  HOME:  [[587, 0.06], [880, 0.10]],
  BEEP:  [[880, 0.05]],
};

function decodeBase64ToBytes(b64) {
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

class PiezoAudio {
  constructor() {
    this.ctx = null;
    this.muted = false;
    this.unlocked = false;
  }

  unlock() {
    if (this.unlocked) return;
    try {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return;
      if (!this.ctx) this.ctx = new AC();
      if (this.ctx.state === "suspended") this.ctx.resume().catch(() => {});
      this.unlocked = true;
    } catch {
      // ignore if audio unavailable
    }
  }

  setMuted(m) {
    this.muted = Boolean(m);
  }

  play(name) {
    if (this.muted || !this.ctx || this.ctx.state !== "running") return;
    const key = String(name || "").toUpperCase();
    const seq = SFX_PATTERNS[key] || SFX_PATTERNS.BEEP;
    let t = this.ctx.currentTime + 0.005;
    for (const [freq, dur] of seq) {
      if (freq > 0) {
        const osc = this.ctx.createOscillator();
        const gain = this.ctx.createGain();
        osc.type = "square";
        osc.frequency.setValueAtTime(freq, t);
        gain.gain.setValueAtTime(0.05, t);
        gain.gain.exponentialRampToValueAtTime(0.001, t + dur);
        osc.connect(gain);
        gain.connect(this.ctx.destination);
        osc.start(t);
        osc.stop(t + dur + 0.005);
      }
      t += dur + 0.015;
    }
  }
}

export function createHudAudio({
  onState,
  onLcdCanvas,
  onCameraPreset,
  onLcdTheme,
  onToggleRtx,
  onToggleRayTrace,
  onToggleAutoPt,
  onToggleWorld,
  onToggleGlass,
  onSnap,
} = {}) {
  const hudCanvas = document.getElementById("lcd-hud");
  const hudCtx = hudCanvas ? hudCanvas.getContext("2d", { alpha: false }) : null;
  const imgData = hudCtx ? hudCtx.createImageData(LCD_W, LCD_H) : null;

  // Shared canvas passed to Three.js CanvasTexture (updated in place every frame)
  const texCanvas = document.createElement("canvas");
  texCanvas.width = LCD_W;
  texCanvas.height = LCD_H;
  const texCtx = texCanvas.getContext("2d", { alpha: false });

  const audio = new PiezoAudio();
  let themeKey = "green";
  let lastLcdB64 = "";
  let lastSfxSeq = null;
  let polling = false;
  let inFlight = false;
  let timerId = null;
  let demoCounter = 1;
  let knobAngle = 0;
  let latestVkbNative = false;
  let latestVkbActive = false;
  let latestVkbEnabled = true;
  let latestBusyMotion = false;
  let seenBootId = null;
  let lastDomUpdateMs = 0;
  let lastDomKey = "";
  const heldDirs = new Set();
  let jogKeepAliveId = null;
  let gpTriggerPrev = false;
  let gpTimerId = null;
  let gpLastMs = 0;
  let gpSentZero = true;
  let isDesktopFullscreen = false;
  const fallbackStick = {
    connected: false,
    name: "",
    speedPct: 100,
    sniper: false,
    active: false,
    trigger: false,
  };

  function paintPlaceholderLcd() {
    if (!hudCtx || !imgData) return;
    const th = LCD_THEMES[themeKey];
    const d = imgData.data;
    for (let i = 0; i < LCD_W * LCD_H; i++) {
      const p = i * 4;
      d[p] = th.bg[0];
      d[p + 1] = th.bg[1];
      d[p + 2] = th.bg[2];
      d[p + 3] = 255;
    }
    hudCtx.putImageData(imgData, 0, 0);
    hudCtx.fillStyle = th.cssFg;
    hudCtx.font = "bold 11px monospace";
    hudCtx.fillText("NECROCLAW", 26, 26);
    hudCtx.font = "9px monospace";
    hudCtx.fillText("TH3D STUDIO", 30, 42);
    texCtx.drawImage(hudCanvas, 0, 0);
    texCanvas._lcdDirty = true;
  }

  function decodeAndPaintLcd(b64) {
    if (!b64 || !hudCtx || !imgData) return;
    if (b64 === lastLcdB64) return;
    lastLcdB64 = b64;
    let bytes;
    try {
      bytes = decodeBase64ToBytes(b64);
    } catch {
      return;
    }
    if (bytes.length < 1024) return;
    const th = LCD_THEMES[themeKey];
    const d = imgData.data;
    for (let y = 0; y < LCD_H; y++) {
      const rowByteOffset = y * 16;
      const rowPxOffset = y * LCD_W;
      for (let bx = 0; bx < 16; bx++) {
        const b = bytes[rowByteOffset + bx];
        for (let bit = 0; bit < 8; bit++) {
          const on = (b & (0x80 >> bit)) !== 0;
          const p = (rowPxOffset + bx * 8 + bit) * 4;
          const c = on ? th.fg : th.bg;
          d[p] = c[0];
          d[p + 1] = c[1];
          d[p + 2] = c[2];
          d[p + 3] = 255;
        }
      }
    }
    hudCtx.putImageData(imgData, 0, 0);
    texCtx.drawImage(hudCanvas, 0, 0);
    texCanvas._lcdDirty = true;
  }

  function setText(id, text) {
    const el = document.getElementById(id);
    if (el && el.textContent !== text) el.textContent = text;
  }

  function updateRenderStatus(info = {}) {
    const badge = document.getElementById("rtx-badge");
    const fill = document.getElementById("rtx-conv-fill");
    const isPt = info.mode === "pathtrace";
    const isFast = info.mode === "fast";
    if (badge) {
      badge.classList.toggle("pathtrace", isPt);
      badge.classList.toggle("rtx-off", isFast);
    }

    if (info.gpuName) setText("rtx-gpu-label", info.gpuName);
    const modeLabel = isPt
      ? "PATH TRACING"
      : (isFast ? "RTX OFF • TURBO" : (info.statusLabel || "REALTIME RTX"));
    setText("rtx-mode-label", modeLabel);

    if (isPt) {
      const spp = Math.max(0, Math.round(info.samples || 0));
      const label = info.converged
        ? `CONVERGED • ${spp} SPP`
        : (spp === 0 && info.isCompiling ? "COMPILING…" : `${spp} SPP`);
      setText("rtx-spp-label", label);
      if (fill) {
        const cap = Math.max(1, info.maxSamples || 256);
        const pct = Math.min(100, Math.max(4, (spp / cap) * 100));
        fill.style.width = `${pct}%`;
      }
    } else {
      const fpsText = typeof info.fps === "number" && info.fps > 0
        ? `${Math.round(info.fps)} FPS`
        : (isFast ? "MAX FPS" : "60HZ HDR");
      setText("rtx-spp-label", fpsText);
      if (fill) fill.style.width = "100%";
    }

    const rtxBtn = document.getElementById("btn-rtx");
    if (rtxBtn) {
      rtxBtn.classList.toggle("active-green", !isFast);
      rtxBtn.textContent = isFast ? "RTX: OFF (R)" : "RTX: ON (R)";
    }
    const rtBtn = document.getElementById("btn-raytrace");
    if (rtBtn) {
      rtBtn.classList.toggle("active", isPt);
      rtBtn.textContent = isPt ? "PATH TRACE ● (T)" : "PATH TRACE (T)";
    }
    const autoBtn = document.getElementById("btn-autopt");
    if (autoBtn && typeof info.autoPt === "boolean") {
      autoBtn.classList.toggle("active-green", info.autoPt && !isFast);
      autoBtn.textContent = info.autoPt ? "AUTO-PT: ON" : "AUTO-PT";
    }
    const worldBtn = document.getElementById("btn-world");
    if (worldBtn && info.env) {
      const label = info.env === "studio" ? "STUDIO" : "GARAGE";
      worldBtn.textContent = `WORLD: ${label}`;
      worldBtn.classList.toggle("active-cyan", info.env === "studio");
    }
    const glassBtn = document.getElementById("btn-glass");
    if (glassBtn && typeof info.cutaway === "boolean") {
      glassBtn.textContent = info.cutaway ? "GLASS: CUT" : "GLASS: ON";
      glassBtn.classList.toggle("active-cyan", info.cutaway);
    }
  }

  function updateDom(st) {
    setText("conn-label", "LIVE 60HZ");
    setText("phase-pill", st.phase && st.phase !== "IDLE" ? st.phase : (st.mode || "ATTRACT"));
    setText("val-mode", st.hud_mode || st.mode || "ATTRACT");
    setText("val-time", st.time_left > 0 ? `${st.time_left}s` : "--");
    const qLen = Array.isArray(st.queue) ? st.queue.length : 0;
    setText("val-qwp", `${qLen}/${st.wins ?? 0}/${st.plays ?? 0}`);
    setText("val-xd", `${Math.round(st.x ?? 0)} / ${Math.round(st.d ?? 0)}`);

    const clawY = Number(st.claw_y ?? st.y ?? 0);
    const beltSlack = Number(st.belt_slack ?? Math.max(0, Number(st.y ?? 0) - clawY));
    const yEl = document.getElementById("val-y");
    if (yEl) {
      const yText = beltSlack > 1.5
        ? `${Math.round(clawY)} +${Math.round(beltSlack)}`
        : `${Math.round(clawY)} mm`;
      if (yEl.textContent !== yText) yEl.textContent = yText;
      const yCls = beltSlack > 1.5 ? "v cyan" : "v";
      if (yEl.className !== yCls) yEl.className = yCls;
      yEl.title = beltSlack > 1.5
        ? `Claw ${clawY.toFixed(1)} mm · Spool ${Number(st.y ?? 0).toFixed(1)} mm · Belt Slack +${beltSlack.toFixed(1)} mm`
        : `Hoist ${clawY.toFixed(1)} mm (belt taut)`;
    }

    const gripStage = String(st.grip_stage || "IDLE").toUpperCase();
    const eEl = document.getElementById("val-e");
    if (eEl) {
      const eVal = Number(st.e ?? 0).toFixed(1);
      const eText = gripStage === "HOLD"
        ? `${eVal} HLD`
        : (gripStage === "PEAK" ? `${eVal} PK` : `${eVal} mm`);
      if (eEl.textContent !== eText) eEl.textContent = eText;
      const eCls = gripStage === "HOLD" ? "v warn" : (gripStage === "PEAK" ? "v ok" : "v");
      if (eEl.className !== eCls) eEl.className = eCls;
      eEl.title = `Grip stroke ${eVal} mm · Stage: ${gripStage}`;
    }

    const sway = Math.max(Math.abs(st.swing_x ?? 0), Math.abs(st.swing_d ?? 0));
    setText("val-sway", `${sway.toFixed(1)}°`);

    const arcadeMode = st.arcade_mode !== false;
    const dropMm = Math.round(st.drop_mm ?? 216);
    const gripMa = st.grip_ma ?? 450;
    const cfgEl = document.getElementById("val-cfg");
    if (cfgEl) {
      const cfgText = `${dropMm}/${gripMa}${arcadeMode ? "A" : "H"}`;
      if (cfgEl.textContent !== cfgText) cfgEl.textContent = cfgText;
      cfgEl.title = `Drop ${dropMm} mm · Grip ${gripMa} mA · Mode: ${arcadeMode ? "ARCADE (2-stage hold drop)" : "HONEST (full hold)"}`;
    }
    setText("player-label", st.player ? `P: ${st.player}` : (st.last_winner ? `LAST: ${st.last_winner}` : "NO PLAYER"));
    setText("sfx-label", `SFX: ${st.muted ? "MUTED" : (st.sfx_name || "IDLE")}`);

    const winEl = document.getElementById("val-win");
    if (winEl) {
      winEl.textContent = st.win_armed ? "ARMED" : "SAFE";
      winEl.className = "v " + (st.win_armed ? "ok" : "");
    }

    const modeEl = document.getElementById("val-mode");
    if (modeEl) {
      const m = st.hud_mode || st.mode || "";
      modeEl.className = "v " + (m === "WIN" || m === "PLAY" || m === "ATTRACT" ? "ok" : (m === "FAULT" || m === "MISS" ? "bad" : "warn"));
    }

    const dropOk = document.getElementById("drop-ok-badge");
    if (dropOk) {
      dropOk.textContent = st.can_drop ? "DROP READY" : "CHUTE/BUSY";
      dropOk.style.color = st.can_drop ? "var(--green)" : "var(--amber)";
    }

    const rgbDot = document.getElementById("rgb-dot");
    if (rgbDot && st.rgb_color) {
      rgbDot.style.background = st.rgb_color;
      rgbDot.style.color = st.rgb_color;
    }

    if (st.vkb) {
      latestVkbNative = Boolean(st.vkb.native);
      latestVkbActive = Boolean(st.vkb.active) || fallbackStick.active;
      latestVkbEnabled = st.vkb.enabled !== false;
      const vkbBtn = document.getElementById("btn-vkb");
      if (vkbBtn) {
        const devs = Array.isArray(st.vkb.devices) ? st.vkb.devices : [];
        const nativeConn = Boolean(st.vkb.connected) && devs.length > 0;
        const fbConn = !nativeConn && fallbackStick.connected;
        const anyConn = nativeConn || fbConn;
        const anyActive = nativeConn ? Boolean(st.vkb.active) : fallbackStick.active;
        const anyTrig = nativeConn ? Boolean(st.vkb.trigger) : fallbackStick.trigger;
        const anySniper = nativeConn ? Boolean(st.vkb.sniper) : fallbackStick.sniper;
        const speedPctRaw = nativeConn
          ? (typeof st.vkb.speed_pct === "number" ? st.vkb.speed_pct : 100)
          : fallbackStick.speedPct;
        const speedPct = Math.max(10, Math.min(100, Math.round(speedPctRaw)));

        let label = "🕹️ STICK: NONE";
        if (!latestVkbEnabled) {
          label = "🕹️ STICK: PAUSED";
        } else if (nativeConn) {
          const hasEvoL = devs.some((d) => d.includes("EVO L"));
          const hasEvoR = devs.some((d) => d.includes("EVO R"));
          const hasT16k = devs.some((d) => /T\.?16000|Thrustmaster/i.test(d));
          if (hasEvoL && hasEvoR && hasT16k) {
            label = "🕹️ VKB+T.16000M";
          } else if (hasEvoL && hasEvoR) {
            label = "🕹️ VKB EVO L+R";
          } else if (devs.length >= 2) {
            label = `🕹️ ${devs[0]}+${devs.length - 1}`;
          } else {
            label = `🕹️ ${devs[0]}`;
          }
          label += ` · ${speedPct}%`;
        } else if (fbConn) {
          label = `🕹️ ${fallbackStick.name} · ${speedPct}%`;
        }

        if (latestVkbEnabled && anyConn) {
          if (anySniper) label += " · SNP";
          if (anyTrig) label += " • TRIG";
        }

        vkbBtn.textContent = label;
        vkbBtn.classList.toggle("active-green", latestVkbEnabled && anyConn && (anyActive || anyTrig));
        vkbBtn.classList.toggle("active-cyan", latestVkbEnabled && anyConn && !anyActive && !anyTrig);
      }
    }

    if (Array.isArray(st.uart_tail)) {
      const uartEl = document.getElementById("uart-tail");
      if (uartEl) {
        const tail = st.uart_tail.slice(-4).join("\n");
        if (uartEl.textContent !== tail) uartEl.textContent = tail;
      }
    }

    if (st.lcd_b64) decodeAndPaintLcd(st.lcd_b64);

    if (typeof st.sfx_seq === "number") {
      if (lastSfxSeq === null) {
        lastSfxSeq = st.sfx_seq;
      } else if (st.sfx_seq > lastSfxSeq) {
        lastSfxSeq = st.sfx_seq;
        if (!st.muted) audio.play(st.sfx_name);
      }
    }
  }

  async function postJson(url, payload = {}) {
    audio.unlock();
    try {
      await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
    } catch {
      // ignore transient network glitches
    }
  }

  function simInput(action, extra = {}) {
    return postJson("/api/v1/sim_input", { action, ...extra });
  }

  function rotateKnobVisual(delta) {
    knobAngle += delta * 24;
    const knob = document.getElementById("enc-knob");
    if (knob) knob.style.transform = `rotate(${knobAngle}deg)`;
  }

  function turnEncoder(delta) {
    rotateKnobVisual(delta);
    simInput("enc_turn", { delta, steps: delta });
  }

  function clickEncoder() {
    simInput("enc_click");
  }

  function jog(dir) {
    simInput("move", { dir });
  }

  function computeJogVec() {
    let vx = 0;
    let vd = 0;
    if (heldDirs.has("left")) vx -= 1;
    if (heldDirs.has("right")) vx += 1;
    if (heldDirs.has("forward")) vd += 1;
    if (heldDirs.has("back")) vd -= 1;
    return { vx, vd };
  }

  function pushJogVelocity(autoStart = true) {
    const { vx, vd } = computeJogVec();
    return simInput("jog_vel", { vx, vd, auto_start: autoStart });
  }

  function setDirHeld(dir, down) {
    const had = heldDirs.has(dir);
    if (down && !had) {
      heldDirs.add(dir);
      pushJogVelocity(true);
    } else if (!down && had) {
      heldDirs.delete(dir);
      pushJogVelocity(false);
    }
  }

  function clearHeldDirs() {
    if (heldDirs.size > 0) {
      heldDirs.clear();
      pushJogVelocity(false);
    }
  }

  function drop(autoStart = false) {
    simInput("drop", { auto_start: autoStart });
  }

  function addDemoPlayer() {
    const user = `viewer${demoCounter++}`;
    simInput("queue_join", { user });
  }

  function setMute(muted) {
    audio.setMuted(muted);
    const btn = document.getElementById("mute-btn");
    if (btn) {
      btn.classList.toggle("muted", muted);
      btn.textContent = muted ? "🔇 MUTED" : "🔊 SFX";
    }
    simInput("mute", { muted });
  }

  function toggleTheme() {
    themeKey = themeKey === "green" ? "amber" : "green";
    const th = LCD_THEMES[themeKey];
    const btn = document.getElementById("lcd-theme-btn");
    const bezel = document.getElementById("lcd-bezel");
    if (btn) btn.textContent = th.label;
    if (bezel) bezel.classList.toggle("amber", themeKey === "amber");
    const prev = lastLcdB64;
    lastLcdB64 = "";
    if (prev) decodeAndPaintLcd(prev);
    else paintPlaceholderLcd();
    if (onLcdTheme) onLcdTheme(themeKey === "amber");
  }

  function bindUi() {
    const unlockOnce = () => audio.unlock();
    window.addEventListener("pointerdown", unlockOnce, { passive: true });
    window.addEventListener("keydown", unlockOnce, { passive: true });

    const on = (id, fn) => {
      const el = document.getElementById(id);
      if (el) el.addEventListener("click", fn);
    };

    // Arcade & encoder controls
    on("btn-ccw", () => turnEncoder(-1));
    on("btn-cw", () => turnEncoder(1));
    on("btn-click", () => clickEncoder());
    const bindHoldBtn = (id, dir) => {
      const el = document.getElementById(id);
      if (!el) return;
      el.addEventListener("pointerdown", (e) => {
        audio.unlock();
        try { el.setPointerCapture(e.pointerId); } catch {}
        setDirHeld(dir, true);
      });
      const release = () => setDirHeld(dir, false);
      el.addEventListener("pointerup", release);
      el.addEventListener("pointercancel", release);
      el.addEventListener("lostpointercapture", release);
    };
    bindHoldBtn("btn-fwd", "forward");
    bindHoldBtn("btn-back", "back");
    bindHoldBtn("btn-left", "left");
    bindHoldBtn("btn-right", "right");
    on("btn-drop", () => drop(true));
    on("btn-queue", () => addDemoPlayer());
    on("btn-win", () => simInput("win_switch"));
    on("btn-respawn", () => simInput("respawn"));
    on("btn-pwr", () => simInput("power_cycle"));
    on("btn-home", () => simInput("home"));
    on("btn-estop", () => simInput("estop"));
    on("lcd-theme-btn", () => toggleTheme());
    on("mute-btn", () => setMute(!audio.muted));

    // RTX, VKB/T.16000M & Native Fullscreen controls
    const syncFullscreenUi = (active) => {
      isDesktopFullscreen = Boolean(active);
      const fsBtn = document.getElementById("btn-fullscreen");
      if (fsBtn) {
        fsBtn.classList.toggle("active-cyan", isDesktopFullscreen);
        fsBtn.textContent = isDesktopFullscreen ? "⛶ EXIT (F11)" : "⛶ F11";
      }
    };

    const toggleFullscreen = () => {
      if (window.chrome?.webview?.postMessage) {
        try {
          window.chrome.webview.postMessage({ type: "toggleFullscreen" });
          return;
        } catch {
          // fall through to browser fullscreen API
        }
      }
      if (document.fullscreenElement) {
        document.exitFullscreen?.().catch(() => {});
      } else {
        document.documentElement.requestFullscreen?.().catch(() => {});
      }
    };

    if (window.chrome?.webview?.addEventListener) {
      window.chrome.webview.addEventListener("message", (evt) => {
        const msg = evt?.data;
        if (msg && msg.type === "fullscreenState") {
          syncFullscreenUi(Boolean(msg.fullscreen));
        }
      });
      try {
        window.chrome.webview.postMessage({ type: "queryFullscreen" });
      } catch {
        // ignore
      }
    }
    document.addEventListener("fullscreenchange", () => {
      syncFullscreenUi(Boolean(document.fullscreenElement));
    });

    on("btn-rtx", () => { if (onToggleRtx) onToggleRtx(); });
    on("btn-raytrace", () => { if (onToggleRayTrace) onToggleRayTrace(); });
    on("btn-autopt", () => { if (onToggleAutoPt) onToggleAutoPt(); });
    on("btn-world", () => { if (onToggleWorld) onToggleWorld(); });
    on("btn-glass", () => { if (onToggleGlass) onToggleGlass(); });
    on("btn-vkb", () => simInput("vkb_toggle"));
    on("btn-snap", () => { if (onSnap) onSnap(); });
    on("btn-fullscreen", () => toggleFullscreen());

    window.addEventListener("gamepadconnected", () => {
      audio.unlock();
    });

    // Interactive rotary encoder drag & wheel
    const knob = document.getElementById("enc-knob");
    if (knob) {
      let dragging = false;
      let startY = 0;
      let accum = 0;
      let moved = false;

      knob.addEventListener("pointerdown", (e) => {
        audio.unlock();
        dragging = true;
        moved = false;
        startY = e.clientY;
        accum = 0;
        knob.setPointerCapture(e.pointerId);
      });
      knob.addEventListener("pointermove", (e) => {
        if (!dragging) return;
        const dy = startY - e.clientY;
        startY = e.clientY;
        accum += dy;
        while (Math.abs(accum) >= 14) {
          const step = accum > 0 ? 1 : -1;
          accum -= step * 14;
          moved = true;
          turnEncoder(step);
        }
      });
      const endDrag = (e) => {
        if (!dragging) return;
        dragging = false;
        try { knob.releasePointerCapture(e.pointerId); } catch {}
        if (!moved) clickEncoder();
      };
      knob.addEventListener("pointerup", endDrag);
      knob.addEventListener("pointercancel", endDrag);
      knob.addEventListener("wheel", (e) => {
        e.preventDefault();
        audio.unlock();
        turnEncoder(e.deltaY < 0 ? 1 : -1);
      }, { passive: false });
    }

    // Keyboard shortcuts (smooth continuous held-key jog + instant RTX toggle)
    const keyToDir = (k) => {
      if (k === "arrowleft" || k === "a") return "left";
      if (k === "arrowright" || k === "d") return "right";
      if (k === "arrowup" || k === "w") return "forward";
      if (k === "arrowdown" || k === "s") return "back";
      return null;
    };

    window.addEventListener("keydown", (e) => {
      if (e.target && (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA")) return;
      if (e.key === "F11" || (e.altKey && e.key === "Enter")) {
        e.preventDefault();
        if (!e.repeat) toggleFullscreen();
        return;
      }
      const k = e.key.toLowerCase();
      const dir = keyToDir(k);
      if (dir) {
        e.preventDefault();
        if (!e.repeat) setDirHeld(dir, true);
        return;
      }
      if (e.repeat && (k === " " || k === "r" || k === "t" || k === "g" || k === "c" || k === "enter")) return;
      if (k === " ") { e.preventDefault(); drop(true); }
      else if (k === "q") { turnEncoder(-1); }
      else if (k === "e") { turnEncoder(1); }
      else if (k === "enter") { e.preventDefault(); clickEncoder(); }
      else if (k === "p") { simInput("win_switch"); }
      else if (k === "r") { if (onToggleRtx) onToggleRtx(); }
      else if (k === "t") { if (onToggleRayTrace) onToggleRayTrace(); }
      else if (k === "g") { if (onToggleWorld) onToggleWorld(); }
      else if (k === "c") { if (onToggleGlass) onToggleGlass(); }
      else if (["1", "2", "3", "4", "5", "6", "7", "0"].includes(k)) {
        if (onCameraPreset) onCameraPreset(k);
      }
    });

    window.addEventListener("keyup", (e) => {
      const dir = keyToDir(String(e.key || "").toLowerCase());
      if (dir) setDirHeld(dir, false);
    });
    window.addEventListener("blur", clearHeldDirs);
  }

  // Lightweight Web Gamepad fallback (ONLY active when native Windows winmm poller is off)
  // Supports Thrustmaster T.16000M (VID 044f) & VKB (VID 231d), strictly ignoring 3Dconnexion (beef).
  function shapeFallbackAxis(v) {
    const dz = 0.06;
    const av = Math.abs(v || 0);
    if (av <= dz) return 0;
    const mag = Math.pow((av - dz) / (1 - dz), 1.25);
    return v > 0 ? mag : -mag;
  }

  function classifyGamepad(idRaw) {
    const id = String(idRaw || "").toLowerCase();
    // Strictly exclude 3Dconnexion / SpaceMouse / KMJ virtual joystick (VID 0xBEEF / 0x256F)
    if (/beef|256f|spacemouse|3dconnexion|kmj/.test(id)) return null;
    if (/044f|b10a|thrustmaster|t\.?16000/.test(id)) {
      return { priority: 2, label: "T.16000M FCS", hasThrottle: true };
    }
    if (/231d|vkb|gladiator|gunfighter/.test(id)) {
      let label = "VKB Stick";
      if (/0201|evo\s*l|left/.test(id)) label = "VKB EVO L";
      else if (/0200|evo\s*r|right/.test(id)) label = "VKB EVO R";
      return { priority: 2, label, hasThrottle: true };
    }
    return { priority: 1, label: "Flight Stick", hasThrottle: false };
  }

  function pollGamepadFallback() {
    if (!polling) return;
    if (latestVkbNative || !latestVkbEnabled || document.hidden || !navigator.getGamepads) {
      gpTriggerPrev = false;
      fallbackStick.connected = false;
      fallbackStick.active = false;
      fallbackStick.trigger = false;
      return;
    }
    const now = performance.now();
    const dt = gpLastMs > 0 ? Math.min(0.1, (now - gpLastMs) / 1000) : 0.045;
    gpLastMs = now;
    const pads = navigator.getGamepads() || [];
    const matched = [];
    for (const gp of pads) {
      if (!gp || !gp.connected) continue;
      const info = classifyGamepad(gp.id);
      if (!info) continue;
      if (info.priority >= 2) matched.unshift({ gp, info });
      else matched.push({ gp, info });
    }
    if (!matched.length) {
      gpTriggerPrev = false;
      fallbackStick.connected = false;
      fallbackStick.active = false;
      fallbackStick.trigger = false;
      return;
    }
    let ax = 0;
    let ay = 0;
    let trig = false;
    let sniper = false;
    let speedTrim = 1.0;
    let foundThrottle = false;

    for (const { gp, info } of matched) {
      ax += shapeFallbackAxis(gp.axes?.[0] ?? 0);
      ay += shapeFallbackAxis(gp.axes?.[1] ?? 0);
      if (gp.buttons?.[0]?.pressed) trig = true;
      if (gp.buttons?.[1]?.pressed) sniper = true;
      // T.16000M FCS / VKB mini-throttle slider: axis 3 (or axis 6) in [-1..+1], -1 = full forward (100%)
      if (info.hasThrottle && !foundThrottle && Array.isArray(gp.axes)) {
        const rawSlider = gp.axes.length > 6 ? gp.axes[6] : (gp.axes.length > 3 ? gp.axes[3] : null);
        if (typeof rawSlider === "number" && Number.isFinite(rawSlider)) {
          const norm = Math.max(0, Math.min(1, (1 - rawSlider) * 0.5));
          speedTrim = 0.40 + 0.60 * norm;
          foundThrottle = true;
        }
      }
    }

    const scale = speedTrim * (sniper ? 0.5 : 1.0);
    ax = Math.max(-1, Math.min(1, ax)) * scale;
    ay = Math.max(-1, Math.min(1, ay)) * scale;

    const labels = matched.map((m) => m.info.label);
    const hasL = labels.includes("VKB EVO L");
    const hasR = labels.includes("VKB EVO R");
    fallbackStick.connected = true;
    fallbackStick.name = (hasL && hasR) ? "VKB EVO L+R" : labels[0];
    fallbackStick.speedPct = Math.round(speedTrim * 100);
    fallbackStick.sniper = sniper;
    fallbackStick.trigger = trig;
    fallbackStick.active = Math.abs(ax) > 0.001 || Math.abs(ay) > 0.001;

    const trigEdge = trig && !gpTriggerPrev;
    gpTriggerPrev = trig;
    if (trigEdge) {
      audio.unlock();
      simInput("trigger");
    }
    if (fallbackStick.active) {
      gpSentZero = false;
      simInput("stick", { x: ax, y: ay, dt });
    } else if (!gpSentZero) {
      gpSentZero = true;
      simInput("stick", { x: 0, y: 0, dt });
    }
  }

  async function pollOnce() {
    if (!polling || inFlight) return;
    inFlight = true;
    try {
      const vis = document.hidden ? 0 : 1;
      const res = await fetch(`/api/v1/sim_state?visible=${vis}`, { cache: "no-store" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const st = await res.json();
      if (st.boot_id) {
        if (seenBootId && st.boot_id !== seenBootId) {
          window.location.reload();
          return;
        }
        seenBootId = st.boot_id;
      }
      latestBusyMotion = (st.phase && st.phase !== "IDLE") || Math.abs(st.vx || 0) > 0.5 || Math.abs(st.vd || 0) > 0.5 || Math.abs(st.vy || 0) > 0.5;
      if (onState) onState(st);
      const now = performance.now();
      const domKey = `${st.sfx_seq}|${st.mode}|${st.phase}|${st.hud_mode}|${st.grip_stage}|${st.arcade_mode}`;
      if (domKey !== lastDomKey || now - lastDomUpdateMs >= 50) {
        lastDomKey = domKey;
        lastDomUpdateMs = now;
        updateDom(st);
      } else if (st.lcd_b64) {
        decodeAndPaintLcd(st.lcd_b64);
      }
    } catch {
      setText("conn-label", "OFFLINE");
    } finally {
      inFlight = false;
    }
  }

  paintPlaceholderLcd();
  if (onLcdCanvas) onLcdCanvas(texCanvas);
  bindUi();

  function scheduleNextPoll(elapsedMs = 0) {
    if (!polling) return;
    const active = !document.hidden && (document.hasFocus() || latestVkbActive || heldDirs.size > 0 || latestBusyMotion);
    const targetPeriod = document.hidden ? 250 : (active ? 16 : 60);
    const delay = Math.max(4, targetPeriod - elapsedMs);
    timerId = window.setTimeout(async () => {
      const t0 = performance.now();
      await pollOnce();
      scheduleNextPoll(performance.now() - t0);
    }, delay);
  }

  return {
    start() {
      if (polling) return;
      polling = true;
      gpLastMs = performance.now();
      const t0 = performance.now();
      pollOnce().finally(() => scheduleNextPoll(performance.now() - t0));
      gpTimerId = window.setInterval(pollGamepadFallback, 45);
      jogKeepAliveId = window.setInterval(() => {
        if (heldDirs.size > 0 && !document.hidden) pushJogVelocity(true);
      }, 120);
    },
    stop() {
      polling = false;
      clearHeldDirs();
      if (timerId !== null) {
        clearTimeout(timerId);
        timerId = null;
      }
      if (gpTimerId !== null) {
        clearInterval(gpTimerId);
        gpTimerId = null;
      }
      if (jogKeepAliveId !== null) {
        clearInterval(jogKeepAliveId);
        jogKeepAliveId = null;
      }
    },
    getLcdCanvas() {
      return texCanvas;
    },
    isStickActive() {
      return latestVkbActive;
    },
    setMuted: setMute,
    updateRenderStatus,
  };
}
