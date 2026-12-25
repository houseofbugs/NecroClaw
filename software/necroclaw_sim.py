#!/usr/bin/env python3
"""Bootable Desktop Hardware & 12864 LCD Simulator for NecroClaw by TH3D Studio.

Run:
  python software/necroclaw_sim.py                  # Full GUI + HTTP API on :8080
  python software/necroclaw_sim.py --headless       # Headless API server only
  python software/necroclaw_sim.py --self-test      # Build UI, tick 20 frames, exit 0

Keyboard shortcuts:
  Arrow keys / WASD : Move active player's claw
  Space             : Drop claw
  Q                 : Turn rotary knob CCW
  E                 : Turn rotary knob CW
  Enter             : Click rotary knob (open/select Service Menu)
  P                 : Trigger prize chute microswitch (ESP32 GPIO27 ISR)
"""
from __future__ import annotations

import argparse
import sys
import time
import tkinter as tk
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

LCD_SCALE = 4
LCD_BG = "#9bbc0f"
LCD_PX = "#0f380f"


class NecroClawSimGUI:
    def __init__(self, machine: NecroClawMachine, port: int, self_test: bool = False) -> None:
        self.m = machine
        self.self_test = self_test
        self.root = tk.Tk()
        self.root.title("NecroClaw Hardware & 12864 LCD Simulator — TH3D Studio")
        self.root.configure(bg="#111614")
        self.root.resizable(False, False)

        # Header + EZNeo 15-LED RGB Bar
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

        # Main split: Left = 12864 LCD + Controls, Right = Top-down + Side Gantry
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

        # Rotary encoder knob buttons
        enc = tk.Frame(left, bg="#171f1c")
        enc.pack(pady=4)
        tk.Button(enc, text="◀ CCW (Q)", width=11, command=lambda: self.m.encoder_turn(-1), bg="#22302b", fg="#e6f5ea").grid(row=0, column=0, padx=4)
        tk.Button(enc, text="● KNOB CLICK (Enter)", width=20, command=self.m.encoder_click, bg="#39ff6a", fg="#08120c", font=("Consolas", 9, "bold")).grid(row=0, column=1, padx=4)
        tk.Button(enc, text="CW ▶ (E)", width=11, command=lambda: self.m.encoder_turn(1), bg="#22302b", fg="#e6f5ea").grid(row=0, column=2, padx=4)

        self.sfx_lbl = tk.Label(left, text="PIEZO (PA14): IDLE   |   GPIO27 WIN LATCH: ARMED=NO", fg="#8ba896", bg="#171f1c", font=("Consolas", 9))
        self.sfx_lbl.pack(pady=(6, 8))

        # Game & sensor controls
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

        # Operator D-Pad
        pad = tk.Frame(left, bg="#171f1c")
        pad.pack(pady=4)
        tk.Button(pad, text="▲ FWD", width=8, command=lambda: self.m.move_active("operator", "forward"), bg="#22302b", fg="#e6f5ea").grid(row=0, column=1, pady=1)
        tk.Button(pad, text="◀ LEFT", width=8, command=lambda: self.m.move_active("operator", "left"), bg="#22302b", fg="#e6f5ea").grid(row=1, column=0, padx=2)
        tk.Button(pad, text="DROP", width=8, command=lambda: self.m.drop_active("operator"), bg="#39ff6a", fg="#08120c", font=("Consolas", 9, "bold")).grid(row=1, column=1, padx=2)
        tk.Button(pad, text="RIGHT ▶", width=8, command=lambda: self.m.move_active("operator", "right"), bg="#22302b", fg="#e6f5ea").grid(row=1, column=2, padx=2)
        tk.Button(pad, text="▼ BACK", width=8, command=lambda: self.m.move_active("operator", "back"), bg="#22302b", fg="#e6f5ea").grid(row=2, column=1, pady=1)

        # Right side: Top-down gantry + side-view hoist
        right = tk.Frame(body, bg="#171f1c", bd=1, relief="solid", padx=10, pady=10)
        right.grid(row=0, column=1, sticky="ns")
        tk.Label(right, text="GANTRY PIT (TOP-DOWN) & HOIST (SIDE)", fg="#a8c9b4", bg="#171f1c", font=("Consolas", 9, "bold")).pack()
        self.pit = tk.Canvas(right, width=340, height=340, bg="#0b100e", highlightthickness=2, highlightbackground="#2e4036")
        self.pit.pack(pady=6)
        self.side = tk.Canvas(right, width=340, height=130, bg="#0b100e", highlightthickness=2, highlightbackground="#2e4036")
        self.side.pack(pady=4)
        self.uart_lbl = tk.Label(right, text="", fg="#7cd995", bg="#0b0f0d", justify="left", anchor="nw", width=47, height=5, font=("Consolas", 8))
        self.uart_lbl.pack(fill="x", pady=(4, 0))

        # Bind keyboard shortcuts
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
        self._frames = 0
        self._last_ts = time.monotonic()

    def _add_demo_player(self) -> None:
        self.m.join_queue(f"viewer{self._demo_n}")
        self._demo_n += 1

    def _render_lcd_image(self) -> None:
        buf = self.m.fb.buf
        bg_tok = LCD_BG
        fg_tok = LCD_PX
        rows = []
        for y in range(LCD_H):
            row_off = y * LCD_W
            px_tokens = []
            for x in range(LCD_W):
                c = fg_tok if buf[row_off + x] else bg_tok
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

        # Frame
        c.create_rectangle(pad, pad, pad + w, pad + h, outline="#3c5246", width=2)
        # Shaded expanded chute keepout
        kx0, ky0 = to_xy(0, CHUTE_KEEP_D)
        kx1, ky1 = to_xy(CHUTE_KEEP_X, 0)
        c.create_rectangle(kx0, ky0, kx1, ky1, fill="#2b191c", outline="#ff4559", dash=(4, 3))
        c.create_text((kx0 + kx1) / 2, (ky0 + ky1) / 2, text="CHUTE\nKEEPOUT", fill="#ff7383", font=("Consolas", 8))

        # Front window line
        fx0, fy0 = to_xy(0, 0)
        fx1, fy1 = to_xy(X_MAX_MM, 0)
        c.create_line(fx0, fy0, fx1, fy1, fill="#5ec2ff", width=3)

        # Prizes
        for pr in self.m.prizes:
            if pr.won:
                continue
            px, py = to_xy(pr.x, pr.d)
            r = (pr.radius / X_MAX_MM) * w
            c.create_oval(px - r, py - r, px + r, py + r, fill=pr.color, outline="#0a0e0c", width=1)

        # Gantry bar + claw crosshair
        gx, gy = to_xy(self.m.x, self.m.d)
        c.create_line(pad, gy, pad + w, gy, fill="#2e4a3d", width=3)
        r_claw = (64.4 / X_MAX_MM) * w * (1.0 - 0.35 * (self.m.e / 8.4))
        c.create_oval(gx - r_claw, gy - r_claw, gx + r_claw, gy + r_claw, outline="#39ff6a", width=2)
        c.create_oval(gx - 5, gy - 5, gx + 5, gy + 5, fill="#ffcf4a", outline="#000")

    def _render_side(self) -> None:
        c = self.side
        c.delete("all")
        # Top gantry beam
        c.create_rectangle(20, 12, 320, 20, fill="#3c5246", outline="#587a68")
        # Deck
        c.create_rectangle(20, 114, 320, 122, fill="#5c4c22", outline="#8f7836")
        cx = 20 + (self.m.x / X_MAX_MM) * 300
        drop_px = 6 + (self.m.y / Y_MAX_MM) * 70
        # Twin belts
        c.create_line(cx - 3, 20, cx - 3, 20 + drop_px, fill="#cccccc", width=2)
        c.create_line(cx + 3, 20, cx + 3, 20 + drop_px, fill="#cccccc", width=2)
        # Claw head
        y_head = 20 + drop_px
        c.create_rectangle(cx - 10, y_head, cx + 10, y_head + 12, fill="#ffcf4a", outline="#000")
        spread = 14 - (self.m.e / 8.4) * 8
        c.create_line(cx - 9, y_head + 12, cx - spread, y_head + 24, fill="#ffcf4a", width=2)
        c.create_line(cx + 9, y_head + 12, cx + spread, y_head + 24, fill="#ffcf4a", width=2)
        c.create_text(170, 12, anchor="s", text=f"HOIST Y={self.m.y:.0f}mm  E={self.m.e:.1f}mm  PHASE={self.m.drop_phase}", fill="#a8c9b4", font=("Consolas", 8))

    def _tick(self) -> None:
        now = time.monotonic()
        dt = min(0.1, max(0.01, now - self._last_ts))
        self._last_ts = now
        self.m.step_sim(dt)

        self._render_lcd_image()
        self._render_pit()
        self._render_side()

        for led in self.rgb_leds:
            self.rgb_bar.itemconfig(led, fill=self.m.rgb_color)

        mute_tag = "MUTED" if self.m.buzzer_muted else self.m.last_sfx
        self.sfx_lbl.config(text=f"PIEZO (PA14): {mute_tag:6s}  |  GPIO27 WIN LATCH: ARMED={'YES' if self.m.win_armed else 'NO'}")
        self.uart_lbl.config(text="\n".join(list(self.m.uart_log)[-5:]))

        self._frames += 1
        if self.self_test and self._frames >= 12:
            self.root.destroy()
            return
        self.root.after(50, self._tick)

    def run(self) -> None:
        self.root.after(50, self._tick)
        self.root.mainloop()


def main() -> int:
    ap = argparse.ArgumentParser(description="NecroClaw Desktop Hardware & 12864 LCD Simulator")
    ap.add_argument("--port", type=int, default=8080, help="HTTP REST API port (default 8080)")
    ap.add_argument("--api-key", default="", help="Optional API key to enforce on POST routes")
    ap.add_argument("--headless", action="store_true", help="Run REST API + physics loop without Tkinter GUI")
    ap.add_argument("--self-test", action="store_true", help="Instantiate GUI, run 12 frames, and exit 0")
    args = ap.parse_args()

    machine = NecroClawMachine(api_key=args.api_key, require_auth=bool(args.api_key))
    srv = start_api_server(machine, port=args.port)
    print(f"[NecroClaw Sim] HTTP API listening on http://127.0.0.1:{args.port}/api/v1/status")

    if args.headless:
        try:
            while True:
                machine.step_sim(0.05)
                time.sleep(0.05)
        except KeyboardInterrupt:
            pass
        finally:
            srv.shutdown()
        return 0

    gui = NecroClawSimGUI(machine, args.port, self_test=args.self_test)
    try:
        gui.run()
    finally:
        srv.shutdown()
    print("[NecroClaw Sim] Exited cleanly.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
