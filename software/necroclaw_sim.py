#!/usr/bin/env python3
"""Bootable Desktop 3D WebGL2/Three.js Simulator Launcher for NecroClaw by TH3D Studio.

Run:
  python software/necroclaw_sim.py                  # Native NecroClaw.exe WebView2 desktop app + 120 Hz API (:8088)
  python software/necroclaw_sim.py --browser        # Fall back to Edge/Chrome --app= window
  python software/necroclaw_sim.py --headless       # Headless 120 Hz API server only
  python software/necroclaw_sim.py --self-test      # Exercise 3D + v1 HTTP endpoints & exit 0
  python software/necroclaw_sim.py --tk             # Legacy 2D Tkinter simulator fallback
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from necroclaw_machine import (
    CHUTE_KEEP_D,
    CHUTE_KEEP_X,
    D_MAX_MM,
    LCD_H,
    LCD_W,
    X_MAX_MM,
    Y_MAX_MM,
    NecroClawMachine,
    start_api_server,
)

DEFAULT_PORT = 8088
SIM_HZ = 120.0
NATIVE_DESKTOP_EXE = (
    Path(__file__).resolve().parent.parent
    / "app"
    / "NecroClawDesktop"
    / "bin"
    / "Release"
    / "net9.0-windows"
    / "NecroClaw.exe"
)
APP_BROWSERS = (
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
)

LCD_SCALE = 4
LCD_BG = "#9bbc0f"
LCD_PX = "#0f380f"


def bind_api_server(machine: NecroClawMachine, host: str = "127.0.0.1", preferred_port: int = DEFAULT_PORT, max_tries: int = 20):
    """Bind HTTP server starting at preferred_port, falling back to next free or ephemeral port."""
    if preferred_port == 0:
        return start_api_server(machine, host=host, port=0)
    last_err = None
    for port in range(preferred_port, preferred_port + max_tries):
        try:
            return start_api_server(machine, host=host, port=port)
        except OSError as exc:
            last_err = exc
    print(f"[NecroClaw Sim] Preferred ports {preferred_port}-{preferred_port + max_tries - 1} unavailable ({last_err}); using ephemeral port.")
    return start_api_server(machine, host=host, port=0)


def start_sim_thread(machine: NecroClawMachine, stop_event: threading.Event, hz: float = SIM_HZ) -> threading.Thread:
    """Start daemon 120 Hz physics simulation loop with 1 ms Windows timer resolution."""
    period = 1.0 / hz

    def _loop() -> None:
        winmm = None
        if sys.platform == "win32":
            try:
                import ctypes
                winmm = ctypes.windll.winmm
                winmm.timeBeginPeriod(1)
            except Exception:
                winmm = None
        try:
            last_ts = time.monotonic()
            next_tick = last_ts + period
            while not stop_event.is_set():
                now = time.monotonic()
                dt = min(0.05, max(0.001, now - last_ts))
                last_ts = now
                machine.step_sim(dt)
                sleep_for = next_tick - time.monotonic()
                if sleep_for > 0:
                    stop_event.wait(sleep_for)
                    next_tick += period
                else:
                    next_tick = time.monotonic() + period
        finally:
            if winmm is not None:
                try:
                    winmm.timeEndPeriod(1)
                except Exception:
                    pass

    t = threading.Thread(target=_loop, name="necroclaw-sim-120hz", daemon=True)
    t.start()
    return t


def launch_app_window(
    url: str,
    port: int = DEFAULT_PORT,
    force_browser: bool = False,
) -> subprocess.Popen | None:
    """Launch native NecroClaw.exe desktop app by default, or Edge/Chrome --app= fallback."""
    if not force_browser and sys.platform == "win32" and NATIVE_DESKTOP_EXE.is_file():
        try:
            print(f"[NecroClaw Sim] Launching native desktop app: {NATIVE_DESKTOP_EXE}", flush=True)
            return subprocess.Popen(
                [str(NATIVE_DESKTOP_EXE), "--port", str(port), "--url", url],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError as exc:
            print(f"[NecroClaw Sim] Native desktop app failed to start ({exc}); falling back to browser.", flush=True)

    for exe in APP_BROWSERS:
        if os.path.isfile(exe):
            try:
                subprocess.Popen(
                    [exe, f"--app={url}", "--window-size=1600,960"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return None
            except OSError:
                continue
    webbrowser.open(url)
    return None


def _http_get(url: str, timeout: float = 5.0) -> tuple[int, str, bytes]:
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return resp.status, resp.headers.get("Content-Type", ""), resp.read()


def _http_post_json(url: str, payload: dict, timeout: float = 5.0) -> tuple[int, dict]:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def run_self_test(api_key: str = "") -> int:
    """Start server on ephemeral port, exercise all 3D + v1 HTTP endpoints, exit 0."""
    machine = NecroClawMachine(api_key=api_key, require_auth=bool(api_key))
    stop_event = threading.Event()
    srv = bind_api_server(machine, preferred_port=0)
    port = srv.server_address[1]
    base = f"http://127.0.0.1:{port}"
    sim_thread = start_sim_thread(machine, stop_event, hz=SIM_HZ)

    try:
        # Let simulation tick a few 60 Hz frames
        time.sleep(0.15)

        # 1. Existing /api/v1/status
        code, ctype, raw = _http_get(f"{base}/api/v1/status")
        assert code == 200 and "application/json" in ctype
        status = json.loads(raw.decode("utf-8"))
        assert status["ok"] is True and status["name"] == "NecroClaw"

        # 2. /sim3d HTML
        code, ctype, raw = _http_get(f"{base}/sim3d")
        assert code == 200 and "text/html" in ctype and len(raw) > 0

        # 3. /api/v1/sim_manifest
        code, ctype, raw = _http_get(f"{base}/api/v1/sim_manifest")
        assert code == 200 and "application/json" in ctype
        manifest = json.loads(raw.decode("utf-8"))
        assert isinstance(manifest, dict) and "parts" in manifest and len(manifest["parts"]) > 0

        # 4. /api/v1/stl/claw-cage.stl
        code, ctype, raw = _http_get(f"{base}/api/v1/stl/claw-cage.stl")
        assert code == 200 and "application/octet-stream" in ctype and len(raw) > 84

        # 5. /api/v1/sim_state
        code, ctype, raw = _http_get(f"{base}/api/v1/sim_state")
        assert code == 200 and "application/json" in ctype
        state = json.loads(raw.decode("utf-8"))
        required_keys = (
            "x", "d", "y", "e", "swing_x", "swing_d",
            "spool_rad", "pulley_x_rad", "pulley_d_rad",
            "wheel_x_rad", "wheel_d_rad", "screw_rad",
            "paddle_deg", "mode", "hud_mode", "phase", "player", "last_winner",
            "time_left", "turn_seconds", "queue", "wins", "plays", "homed",
            "can_drop", "win_armed", "stop_x", "stop_y", "stop_z", "grip_ma",
            "drop_mm", "muted", "rgb_color", "sfx_seq", "sfx_name", "lcd_b64",
            "uart_tail", "prizes",
        )
        missing = [k for k in required_keys if k not in state]
        assert not missing, f"sim_state missing keys: {missing}"
        lcd_bytes = base64.b64decode(state["lcd_b64"])
        assert len(lcd_bytes) == 1024, f"Expected 1024 LCD bytes, got {len(lcd_bytes)}"
        assert isinstance(state["prizes"], list) and len(state["prizes"]) > 0
        expected_kinds = {"gachapon", "chrome_skull", "silk_spool", "zombie_duck", "mystery_cube", "trophy"}
        got_kinds = {p["kind"] for p in state["prizes"]}
        assert expected_kinds.issubset(got_kinds), f"Missing expected prize kinds: {expected_kinds - got_kinds}"
        for k in ("z", "rx", "ry", "rz"):
            assert k in state["prizes"][0], f"prize missing {k}"

        # Verify HTTP/1.1 + exact Content-Length keep-alive response
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            conn.request("GET", "/api/v1/sim_state")
            resp = conn.getresponse()
            body = resp.read()
            assert resp.version == 11, f"Expected HTTP/1.1, got version={resp.version}"
            cl = resp.getheader("Content-Length")
            assert cl is not None and int(cl) == len(body), f"Bad Content-Length: {cl} vs {len(body)}"
            # Reuse same socket for second keep-alive request
            conn.request("GET", "/api/v1/status")
            resp2 = conn.getresponse()
            body2 = resp2.read()
            assert resp2.status == 200 and int(resp2.getheader("Content-Length")) == len(body2)
        finally:
            conn.close()

        # 6. /api/v1/sim_input actions
        seq_before = state["sfx_seq"]
        code, res = _http_post_json(f"{base}/api/v1/sim_input", {"action": "enc_click"})
        assert code == 200 and res["ok"] is True and res["hud_mode"] == "MENU"
        code, res = _http_post_json(f"{base}/api/v1/sim_input", {"action": "enc_turn", "delta": 2})
        assert code == 200 and res["ok"] is True and res["sfx_seq"] > seq_before
        code, res = _http_post_json(f"{base}/api/v1/sim_input", {"action": "win_switch"})
        assert code == 200 and res["ok"] is True
        code, res = _http_post_json(f"{base}/api/v1/sim_input", {"action": "respawn"})
        assert code == 200 and res["ok"] is True
        code, res = _http_post_json(f"{base}/api/v1/sim_input", {"action": "power_cycle"})
        assert code == 200 and res["ok"] is True and res["hud_mode"] == "BOOT"

        # Verify traversal rejection
        try:
            _http_get(f"{base}/api/v1/stl/..%2FREADME.md")
            raise AssertionError("Expected 404 on STL traversal")
        except urllib.error.HTTPError as exc:
            assert exc.code in (400, 404)

        print(f"[PASS] NecroClaw 3D self-test passed on port {port} ({len(manifest['parts'])} manifest parts, {len(raw)} bytes checked)")
        return 0
    finally:
        stop_event.set()
        sim_thread.join(timeout=2.0)
        srv.shutdown()
        srv.server_close()


def _run_tk_gui(machine: NecroClawMachine, port: int) -> None:
    """Legacy 2D Tkinter hardware & 12864 LCD simulator fallback."""
    import tkinter as tk

    class NecroClawSimGUI:
        def __init__(self) -> None:
            self.m = machine
            self.root = tk.Tk()
            self.root.title("NecroClaw 2D Legacy Simulator — TH3D Studio")
            self.root.configure(bg="#111614")
            self.root.resizable(False, False)

            top = tk.Frame(self.root, bg="#111614")
            top.pack(fill="x", padx=12, pady=(10, 4))
            tk.Label(
                top,
                text="NECROCLAW  //  Six Dead Enders. One Undead Arcade.  (TH3D Studio)",
                fg="#39ff6a",
                bg="#111614",
                font=("Consolas", 13, "bold"),
            ).pack(side="left")
            tk.Label(
                top,
                text=f"REST API: http://127.0.0.1:{port}",
                fg="#8ba896",
                bg="#111614",
                font=("Consolas", 10),
            ).pack(side="right")

            self.rgb_bar = tk.Canvas(self.root, width=920, height=18, bg="#080b0a", highlightthickness=1, highlightbackground="#25362e")
            self.rgb_bar.pack(padx=12, pady=(0, 8))
            self.rgb_leds = [
                self.rgb_bar.create_oval(16 + i * 60, 3, 28 + i * 60, 15, fill="#26cc22", outline="#101815")
                for i in range(15)
            ]

            body = tk.Frame(self.root, bg="#111614")
            body.pack(padx=12, pady=4)

            left = tk.Frame(body, bg="#171f1c", bd=1, relief="solid", padx=10, pady=10)
            left.grid(row=0, column=0, sticky="ns", padx=(0, 10))

            tk.Label(left, text="STOCK ENDER 3 12864 ST7920 LCD (EXP1)", fg="#a8c9b4", bg="#171f1c", font=("Consolas", 9, "bold")).pack()
            self.lcd_canvas = tk.Canvas(
                left,
                width=LCD_W * LCD_SCALE,
                height=LCD_H * LCD_SCALE,
                bg=LCD_BG,
                highlightthickness=3,
                highlightbackground="#344a3d",
            )
            self.lcd_canvas.pack(pady=6)
            self.lcd_img = tk.PhotoImage(width=LCD_W * LCD_SCALE, height=LCD_H * LCD_SCALE)
            self.lcd_canvas.create_image(0, 0, anchor="nw", image=self.lcd_img)

            enc = tk.Frame(left, bg="#171f1c")
            enc.pack(pady=4)
            tk.Button(enc, text="< CCW (Q)", width=11, command=lambda: self.m.encoder_turn(-1), bg="#22302b", fg="#e6f5ea").grid(row=0, column=0, padx=4)
            tk.Button(enc, text="KNOB CLICK (Enter)", width=20, command=self.m.encoder_click, bg="#39ff6a", fg="#08120c", font=("Consolas", 9, "bold")).grid(row=0, column=1, padx=4)
            tk.Button(enc, text="CW > (E)", width=11, command=lambda: self.m.encoder_turn(1), bg="#22302b", fg="#e6f5ea").grid(row=0, column=2, padx=4)

            self.sfx_lbl = tk.Label(left, text="PIEZO (PA14): IDLE   |   GPIO27 WIN LATCH: ARMED=NO", fg="#8ba896", bg="#171f1c", font=("Consolas", 9))
            self.sfx_lbl.pack(pady=(6, 8))

            ctrl = tk.LabelFrame(left, text="Hardware & Test Controls", fg="#39ff6a", bg="#171f1c", font=("Consolas", 9, "bold"), padx=6, pady=6)
            ctrl.pack(fill="x", pady=4)
            row1 = tk.Frame(ctrl, bg="#171f1c")
            row1.pack(fill="x", pady=2)
            tk.Button(row1, text="+ Queue Player", command=self._add_demo_player, bg="#22302b", fg="#e6f5ea").pack(side="left", expand=True, fill="x", padx=2)
            tk.Button(row1, text="Trigger Win Switch (P)", command=self.m.trigger_win_switch, bg="#2d4a22", fg="#d8ffd0").pack(side="left", expand=True, fill="x", padx=2)
            row2 = tk.Frame(ctrl, bg="#171f1c")
            row2.pack(fill="x", pady=2)
            tk.Button(row2, text="Respawn Prizes", command=self.m.respawn_prizes, bg="#22302b", fg="#e6f5ea").pack(side="left", expand=True, fill="x", padx=2)
            tk.Button(row2, text="Power Cycle", command=self.m.power_cycle, bg="#22302b", fg="#e6f5ea").pack(side="left", expand=True, fill="x", padx=2)
            tk.Button(row2, text="HOME ALL", command=self.m.home_all, bg="#22302b", fg="#39ff6a").pack(side="left", expand=True, fill="x", padx=2)
            tk.Button(row2, text="E-STOP", command=self.m.emergency_stop, bg="#6e1722", fg="#ffffff").pack(side="left", expand=True, fill="x", padx=2)

            pad = tk.Frame(left, bg="#171f1c")
            pad.pack(pady=4)
            tk.Button(pad, text="FWD", width=8, command=lambda: self.m.move_active("operator", "forward"), bg="#22302b", fg="#e6f5ea").grid(row=0, column=1, pady=1)
            tk.Button(pad, text="LEFT", width=8, command=lambda: self.m.move_active("operator", "left"), bg="#22302b", fg="#e6f5ea").grid(row=1, column=0, padx=2)
            tk.Button(pad, text="DROP", width=8, command=lambda: self.m.drop_active("operator"), bg="#39ff6a", fg="#08120c", font=("Consolas", 9, "bold")).grid(row=1, column=1, padx=2)
            tk.Button(pad, text="RIGHT", width=8, command=lambda: self.m.move_active("operator", "right"), bg="#22302b", fg="#e6f5ea").grid(row=1, column=2, padx=2)
            tk.Button(pad, text="BACK", width=8, command=lambda: self.m.move_active("operator", "back"), bg="#22302b", fg="#e6f5ea").grid(row=2, column=1, pady=1)

            right = tk.Frame(body, bg="#171f1c", bd=1, relief="solid", padx=10, pady=10)
            right.grid(row=0, column=1, sticky="ns")
            tk.Label(right, text="GANTRY PIT (TOP-DOWN) & HOIST (SIDE)", fg="#a8c9b4", bg="#171f1c", font=("Consolas", 9, "bold")).pack()
            self.pit = tk.Canvas(right, width=340, height=340, bg="#0b100e", highlightthickness=2, highlightbackground="#2e4036")
            self.pit.pack(pady=6)
            self.side = tk.Canvas(right, width=340, height=130, bg="#0b100e", highlightthickness=2, highlightbackground="#2e4036")
            self.side.pack(pady=4)
            self.uart_lbl = tk.Label(right, text="", fg="#7cd995", bg="#0b0f0d", justify="left", anchor="nw", width=47, height=5, font=("Consolas", 8))
            self.uart_lbl.pack(fill="x", pady=(4, 0))

            self.root.bind("<Left>", lambda e: self.m.move_active("operator", "left"))
            self.root.bind("<Right>", lambda e: self.m.move_active("operator", "right"))
            self.root.bind("<Up>", lambda e: self.m.move_active("operator", "forward"))
            self.root.bind("<Down>", lambda e: self.m.move_active("operator", "back"))
            self.root.bind("a", lambda e: self.m.move_active("operator", "left"))
            self.root.bind("d", lambda e: self.m.move_active("operator", "right"))
            self.root.bind("w", lambda e: self.m.move_active("operator", "forward"))
            self.root.bind("s", lambda e: self.m.move_active("operator", "back"))
            self.root.bind("<space>", lambda e: self.m.drop_active("operator"))
            self.root.bind("q", lambda e: self.m.encoder_turn(-1))
            self.root.bind("e", lambda e: self.m.encoder_turn(1))
            self.root.bind("<Return>", lambda e: self.m.encoder_click())
            self.root.bind("p", lambda e: self.m.trigger_win_switch())

            self._demo_n = 1

        def _add_demo_player(self) -> None:
            self.m.join_queue(f"viewer{self._demo_n}")
            self._demo_n += 1

        def _render_lcd_image(self) -> None:
            buf = self.m.fb.buf
            rows = []
            for y in range(LCD_H):
                row_off = y * LCD_W
                px_tokens = []
                for x in range(LCD_W):
                    c = LCD_PX if buf[row_off + x] else LCD_BG
                    px_tokens.extend([c] * LCD_SCALE)
                row_str = "{" + " ".join(px_tokens) + "}"
                rows.extend([row_str] * LCD_SCALE)
            self.lcd_img.put(" ".join(rows))

        def _render_pit(self) -> None:
            c = self.pit
            c.delete("all")
            pad = 24
            w = 340 - 2 * pad
            h = 340 - 2 * pad

            def to_xy(x_mm: float, d_mm: float) -> tuple[float, float]:
                return pad + (x_mm / X_MAX_MM) * w, pad + h - (d_mm / D_MAX_MM) * h

            c.create_rectangle(pad, pad, pad + w, pad + h, outline="#3c5246", width=2)
            kx0, ky0 = to_xy(0, CHUTE_KEEP_D)
            kx1, ky1 = to_xy(CHUTE_KEEP_X, 0)
            c.create_rectangle(kx0, ky0, kx1, ky1, fill="#2b191c", outline="#ff4559", dash=(4, 3))
            c.create_text((kx0 + kx1) / 2, (ky0 + ky1) / 2, text="CHUTE\nKEEPOUT", fill="#ff7383", font=("Consolas", 8))

            fx0, fy0 = to_xy(0, 0)
            fx1, fy1 = to_xy(X_MAX_MM, 0)
            c.create_line(fx0, fy0, fx1, fy1, fill="#5ec2ff", width=3)

            for pr in self.m.prizes:
                if pr.won:
                    continue
                px, py = to_xy(pr.x, pr.d)
                r = (pr.radius / X_MAX_MM) * w
                c.create_oval(px - r, py - r, px + r, py + r, fill=pr.color, outline="#0a0e0c", width=1)

            gx, gy = to_xy(self.m.x, self.m.d)
            c.create_line(pad, gy, pad + w, gy, fill="#2e4a3d", width=3)
            r_claw = (64.4 / X_MAX_MM) * w * (1.0 - 0.35 * (self.m.e / 8.4))
            c.create_oval(gx - r_claw, gy - r_claw, gx + r_claw, gy + r_claw, outline="#39ff6a", width=2)
            c.create_oval(gx - 5, gy - 5, gx + 5, gy + 5, fill="#ffcf4a", outline="#000")

        def _render_side(self) -> None:
            c = self.side
            c.delete("all")
            c.create_rectangle(20, 12, 320, 20, fill="#3c5246", outline="#587a68")
            c.create_rectangle(20, 114, 320, 122, fill="#5c4c22", outline="#8f7836")
            cx = 20 + (self.m.x / X_MAX_MM) * 300
            drop_px = 6 + (self.m.y / Y_MAX_MM) * 70
            c.create_line(cx - 3, 20, cx - 3, 20 + drop_px, fill="#cccccc", width=2)
            c.create_line(cx + 3, 20, cx + 3, 20 + drop_px, fill="#cccccc", width=2)
            y_head = 20 + drop_px
            c.create_rectangle(cx - 10, y_head, cx + 10, y_head + 12, fill="#ffcf4a", outline="#000")
            spread = 14 - (self.m.e / 8.4) * 8
            c.create_line(cx - 9, y_head + 12, cx - spread, y_head + 24, fill="#ffcf4a", width=2)
            c.create_line(cx + 9, y_head + 12, cx + spread, y_head + 24, fill="#ffcf4a", width=2)
            c.create_text(170, 12, anchor="s", text=f"HOIST Y={self.m.y:.0f}mm  E={self.m.e:.1f}mm  PHASE={self.m.drop_phase}", fill="#a8c9b4", font=("Consolas", 8))

        def _tick(self) -> None:
            self._render_lcd_image()
            self._render_pit()
            self._render_side()
            for led in self.rgb_leds:
                self.rgb_bar.itemconfig(led, fill=self.m.rgb_color)
            mute_tag = "MUTED" if self.m.buzzer_muted else self.m.last_sfx
            self.sfx_lbl.config(text=f"PIEZO (PA14): {mute_tag:6s}  |  GPIO27 WIN LATCH: ARMED={'YES' if self.m.win_armed else 'NO'}")
            self.uart_lbl.config(text="\n".join(list(self.m.uart_log)[-5:]))
            self.root.after(50, self._tick)

        def run(self) -> None:
            self.root.after(50, self._tick)
            self.root.mainloop()

    NecroClawSimGUI().run()


def main() -> int:
    ap = argparse.ArgumentParser(description="NecroClaw Full 3D Desktop Simulator Launcher")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"HTTP REST API port (default {DEFAULT_PORT})")
    ap.add_argument("--api-key", default="", help="Optional API key to enforce on external POST routes")
    ap.add_argument("--headless", action="store_true", help="Run 120 Hz sim + HTTP server without opening a GUI window")
    ap.add_argument("--browser", action="store_true", help="Fall back to Edge/Chrome --app= window instead of native NecroClaw.exe")
    ap.add_argument("--self-test", action="store_true", help="Run automated HTTP smoke checks against 3D + v1 routes and exit 0")
    ap.add_argument("--tk", action="store_true", help="Launch legacy 2D Tkinter simulator fallback")
    args = ap.parse_args()

    if args.self_test:
        return run_self_test(api_key=args.api_key)

    machine = NecroClawMachine(api_key=args.api_key, require_auth=bool(args.api_key))
    stop_event = threading.Event()
    srv = bind_api_server(machine, preferred_port=args.port)
    port = srv.server_address[1]
    sim_url = f"http://127.0.0.1:{port}/sim3d"
    sim_thread = start_sim_thread(machine, stop_event, hz=SIM_HZ)

    def _request_stop(signum, frame):
        stop_event.set()

    for sig_name in ("SIGINT", "SIGTERM"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                signal.signal(sig, _request_stop)
            except (ValueError, OSError):
                pass

    print(f"[NecroClaw Sim] 3D WebGL Simulator: {sim_url}", flush=True)
    print(f"[NecroClaw Sim] HTTP REST API:      http://127.0.0.1:{port}/api/v1/status", flush=True)

    try:
        if args.tk:
            _run_tk_gui(machine, port)
        elif args.headless:
            while not stop_event.is_set():
                stop_event.wait(0.25)
        else:
            native_proc = launch_app_window(sim_url, port=port, force_browser=args.browser)
            while not stop_event.is_set():
                if native_proc is not None and native_proc.poll() is not None:
                    break
                stop_event.wait(0.25)
    except KeyboardInterrupt:
        pass
    finally:
        stop_event.set()
        sim_thread.join(timeout=2.0)
        srv.shutdown()
        srv.server_close()
    print("[NecroClaw Sim] Exited cleanly.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
