#!/usr/bin/env python3
"""Pure-Python NecroClaw Dual-MCU Physics, Game Engine & 128x64 LCD Emulator.

Emulates:
  - EZBoard V2 STM32F405 motion engine (X/D/Y/E axes, endstops, keepouts, StallGuard)
  - ESP32-WROOM-32 Wi-Fi appliance (bounded queue, turn timers, GPIO27 win-switch ISR)
  - Stock Ender 3 128x64 ST7920 monochrome pixel framebuffer (exact 5x7 font + icons!)
  - Rotary encoder service menu (CCW / CW / Click)
  - Virtual prizes with realistic sub-second drop physics (fires DURING jaw release!)
  - Embedded ThreadingHTTPServer exposing `/`, `/overlay`, and `/api/v1/*` REST API
"""
from __future__ import annotations

import collections
import csv
import datetime
import hmac
import io
import json
import math
import random
import re
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable, Optional
from urllib.parse import urlparse

# --- Constants matching firmware/ezboard-stm32/include/ezboard_pins.h ---
X_MAX_MM = 246.0
D_MAX_MM = 255.0
Y_MAX_MM = 195.0
E_MAX_MM = 8.4
CHUTE_KEEP_X = 160.0
CHUTE_KEEP_D = 140.0
FRONT_MIN_D = 10.0
CLAW_OPEN_RADIUS_MM = 64.4
CHUTE_WORLD_X = (37.0, 147.0)
CHUTE_WORLD_Y = (5.2, 125.0)
CHUTE_SHELF_X = (147.0, 172.0)

LCD_W = 128
LCD_H = 64

# Compact 5x7 uppercase bitmap font (subset covering NecroClaw HUD/menu glyphs)
FONT_5X7 = {
    " ": [0, 0, 0, 0, 0],
    "!": [0, 0, 0x5F, 0, 0],
    ".": [0, 0x60, 0x60, 0, 0],
    ",": [0, 0x80, 0x60, 0, 0],
    ":": [0, 0x36, 0x36, 0, 0],
    "-": [0x08, 0x08, 0x08, 0x08, 0x08],
    "/": [0x20, 0x10, 0x08, 0x04, 0x02],
    "?": [0x02, 0x01, 0x51, 0x09, 0x06],
    "%": [0x23, 0x13, 0x08, 0x64, 0x62],
    "[": [0, 0x7F, 0x41, 0x41, 0],
    "]": [0, 0x41, 0x41, 0x7F, 0],
    ">": [0x41, 0x22, 0x14, 0x08, 0],
    "_": [0x40, 0x40, 0x40, 0x40, 0x40],
    "0": [0x3E, 0x51, 0x49, 0x45, 0x3E],
    "1": [0, 0x42, 0x7F, 0x40, 0],
    "2": [0x42, 0x61, 0x51, 0x49, 0x46],
    "3": [0x21, 0x41, 0x45, 0x4B, 0x31],
    "4": [0x18, 0x14, 0x12, 0x7F, 0x10],
    "5": [0x27, 0x45, 0x45, 0x45, 0x39],
    "6": [0x3C, 0x4A, 0x49, 0x49, 0x30],
    "7": [0x01, 0x71, 0x09, 0x05, 0x03],
    "8": [0x36, 0x49, 0x49, 0x49, 0x36],
    "9": [0x06, 0x49, 0x49, 0x29, 0x1E],
    "A": [0x7E, 0x11, 0x11, 0x11, 0x7E],
    "B": [0x7F, 0x49, 0x49, 0x49, 0x36],
    "C": [0x3E, 0x41, 0x41, 0x41, 0x22],
    "D": [0x7F, 0x41, 0x41, 0x22, 0x1C],
    "E": [0x7F, 0x49, 0x49, 0x49, 0x41],
    "F": [0x7F, 0x09, 0x09, 0x09, 0x01],
    "G": [0x3E, 0x41, 0x49, 0x49, 0x7A],
    "H": [0x7F, 0x08, 0x08, 0x08, 0x7F],
    "I": [0, 0x41, 0x7F, 0x41, 0],
    "J": [0x20, 0x40, 0x41, 0x3F, 0x01],
    "K": [0x7F, 0x08, 0x14, 0x22, 0x41],
    "L": [0x7F, 0x40, 0x40, 0x40, 0x40],
    "M": [0x7F, 0x02, 0x0C, 0x02, 0x7F],
    "N": [0x7F, 0x04, 0x08, 0x10, 0x7F],
    "O": [0x3E, 0x41, 0x41, 0x41, 0x3E],
    "P": [0x7F, 0x09, 0x09, 0x09, 0x06],
    "Q": [0x3E, 0x41, 0x51, 0x21, 0x5E],
    "R": [0x7F, 0x09, 0x19, 0x29, 0x46],
    "S": [0x46, 0x49, 0x49, 0x49, 0x31],
    "T": [0x01, 0x01, 0x7F, 0x01, 0x01],
    "U": [0x3F, 0x40, 0x40, 0x40, 0x3F],
    "V": [0x1F, 0x20, 0x40, 0x20, 0x1F],
    "W": [0x3F, 0x40, 0x38, 0x40, 0x3F],
    "X": [0x63, 0x14, 0x08, 0x14, 0x63],
    "Y": [0x07, 0x08, 0x70, 0x08, 0x07],
    "Z": [0x61, 0x51, 0x49, 0x45, 0x43],
}


def sanitize_username(raw: str) -> str:
    return re.sub(r"[^a-z0-9_-]", "", (raw or "").strip().lower())[:27]


def csv_safe(val: str) -> str:
    if not val:
        return ""
    if val[0] in ("=", "+", "-", "@", "\t", "\r"):
        val = "'" + val
    return val.replace(",", "").replace('"', "").replace("\n", "").replace("\r", "")


class Framebuffer128x64:
    """Monochrome 128x64 pixel framebuffer matching the stock Ender 3 ST7920 LCD."""

    def __init__(self) -> None:
        self.buf = bytearray(LCD_W * LCD_H)

    def clear(self, val: int = 0) -> None:
        self.buf[:] = bytes([val]) * (LCD_W * LCD_H)

    def px(self, x: int, y: int, val: int = 1) -> None:
        if 0 <= x < LCD_W and 0 <= y < LCD_H:
            self.buf[y * LCD_W + x] = 1 if val else 0

    def hline(self, x: int, y: int, w: int, val: int = 1) -> None:
        for i in range(w):
            self.px(x + i, y, val)

    def vline(self, x: int, y: int, h: int, val: int = 1) -> None:
        for i in range(h):
            self.px(x, y + i, val)

    def rect(self, x: int, y: int, w: int, h: int, val: int = 1) -> None:
        self.hline(x, y, w, val)
        self.hline(x, y + h - 1, w, val)
        self.vline(x, y, h, val)
        self.vline(x + w - 1, y, h, val)

    def fill_rect(self, x: int, y: int, w: int, h: int, val: int = 1) -> None:
        for yy in range(y, y + h):
            self.hline(x, yy, w, val)

    def line(self, x0: int, y0: int, x1: int, y1: int, val: int = 1) -> None:
        dx, dy = abs(x1 - x0), -abs(y1 - y0)
        sx = 1 if x0 < x1 else -1
        sy = 1 if y0 < y1 else -1
        err = dx + dy
        while True:
            self.px(x0, y0, val)
            if x0 == x1 and y0 == y1:
                break
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                x0 += sx
            if e2 <= dx:
                err += dx
                y0 += sy

    def text(self, x: int, y: int, s: str, val: int = 1, scale: int = 1) -> None:
        cx = x
        for ch in s.upper():
            cols = FONT_5X7.get(ch, FONT_5X7[" "])
            for c_idx, col_bits in enumerate(cols):
                for r_idx in range(7):
                    if (col_bits >> r_idx) & 1:
                        if scale == 1:
                            self.px(cx + c_idx, y + r_idx, val)
                        else:
                            self.fill_rect(cx + c_idx * scale, y + r_idx * scale, scale, scale, val)
            cx += 6 * scale

    def lit_pixels(self) -> int:
        return sum(self.buf)


@dataclass
class Prize:
    pid: int
    x: float
    d: float
    radius: float = 16.0
    color: str = "#39ff6a"
    held: bool = False
    won: bool = False


MENU_ITEMS = [
    "EXIT MENU",
    "HOME ALL AXES",
    "RUN TEST DROP",
    "JOG X (MM)",
    "JOG DEPTH (MM)",
    "JOG HOIST (MM)",
    "GRIP CURRENT",
    "DROP DEPTH",
    "BEEPER MUTE",
    "DISARM",
]


@dataclass
class NecroClawMachine:
    """Full dual-MCU NecroClaw simulator (STM32 + ESP32 + 12864 LCD + physics)."""

    api_key: str = ""
    require_auth: bool = False
    auto_home: bool = True
    seed: int = 42

    # Motion state (mm)
    x: float = 0.0
    d: float = 0.0
    y: float = 0.0
    e: float = 0.0
    tx: float = 0.0
    td: float = 0.0
    ty: float = 0.0
    te: float = 0.0
    homed: bool = False
    estop: bool = False
    armed: bool = True

    # Config
    drop_mm: float = 180.0
    grip_ma: int = 450
    step_mm: float = 20.0
    turn_seconds: int = 45
    buzzer_muted: bool = False

    # Game & LCD state
    hud_mode: str = "BOOT"  # BOOT, ATTRACT, PLAY, WIN, MISS, FAULT, MENU
    game_mode: str = "ATTRACT"  # ATTRACT, PLAY, DROPPING, WATCH_WIN, WIN, MISS, FAULT
    drop_phase: str = "IDLE"
    player: str = ""
    last_winner: str = ""
    queue: collections.deque = field(default_factory=lambda: collections.deque(maxlen=32))
    sim_time: float = 0.0
    turn_deadline: float = 0.0
    phase_deadline: float = 0.0
    watch_deadline: float = 0.0
    show_until: float = 2.6
    boot_until: float = 2.6
    wins: int = 0
    plays: int = 0
    winners_log: list = field(default_factory=list)
    uart_log: collections.deque = field(default_factory=lambda: collections.deque(maxlen=40))

    # Win ISR latch (GPIO27)
    win_armed: bool = False
    win_latched: bool = False
    release_timer: float = -1.0
    prize_falling_hit_at: float = -1.0

    # Rotary menu state
    menu_idx: int = 0
    menu_editing: bool = False
    last_sfx: str = "BOOT"
    rgb_color: str = "#26cc22"

    # Virtual prizes
    prizes: list = field(default_factory=list)
    fb: Framebuffer128x64 = field(default_factory=Framebuffer128x64)
    lock: threading.RLock = field(default_factory=threading.RLock)
    rng: random.Random = field(init=False)

    def __post_init__(self) -> None:
        self.rng = random.Random(self.seed)
        self.respawn_prizes()
        self.uart_log.append("STM32> EVENT BOOT NECROCLAW_STM32 v1.0")
        if self.auto_home:
            self.homed = True
        self.render_lcd()

    def respawn_prizes(self) -> None:
        palette = ["#ff5b6e", "#39ff6a", "#5ec2ff", "#ffcf4a", "#c97aff"]
        self.prizes = []
        pid = 1
        for x in (110.0, 155.0, 198.0, 230.0):
            for d in (60.0, 115.0, 165.0, 215.0):
                if x < CHUTE_KEEP_X and d < CHUTE_KEEP_D:
                    continue
                self.prizes.append(
                    Prize(
                        pid=pid,
                        x=x + self.rng.uniform(-10, 10),
                        d=d + self.rng.uniform(-10, 10),
                        color=palette[pid % len(palette)],
                    )
                )
                pid += 1

    def log_uart(self, line: str) -> None:
        self.uart_log.append(line)

    def can_drop_at(self, x: float, d: float) -> bool:
        if d < FRONT_MIN_D:
            return False
        if x < CHUTE_KEEP_X and d < CHUTE_KEEP_D:
            return False
        return True

    def can_drop(self) -> bool:
        return self.y <= 2.0 and self.can_drop_at(self.x, self.d)

    def join_queue(self, raw_user: str) -> tuple[bool, int]:
        with self.lock:
            u = sanitize_username(raw_user)
            if not u:
                return False, -1
            if u == self.player:
                return False, 0
            if u in self.queue:
                return False, list(self.queue).index(u) + 1
            if len(self.queue) >= 32:
                return False, -1
            self.queue.append(u)
            self.log_uart(f"ESP32> HUD Q={len(self.queue)}")
            return True, len(self.queue)

    def leave_queue(self, raw_user: str) -> bool:
        with self.lock:
            u = sanitize_username(raw_user)
            if u in self.queue:
                self.queue.remove(u)
                return True
            return False

    def clear_queue(self) -> None:
        with self.lock:
            self.queue.clear()

    def move_active(self, raw_user: str, direction: str) -> tuple[bool, str]:
        with self.lock:
            u = sanitize_username(raw_user)
            if self.game_mode != "PLAY":
                return False, "not_playing"
            if self.sim_time >= self.turn_deadline:
                return False, "turn_expired"
            if u != "operator" and u != self.player:
                return False, "not_active_player"
            if self.y > 2.0:
                return False, "claw_lowered"
            dirs = {"left": (-1, 0), "right": (1, 0), "forward": (0, 1), "back": (0, -1)}
            d = (direction or "").lower()
            if d not in dirs:
                return False, "bad_direction"
            dx, dd = dirs[d]
            self.tx = min(max(self.x + dx * self.step_mm, 0.0), X_MAX_MM)
            self.td = min(max(self.d + dd * self.step_mm, 0.0), D_MAX_MM)
            self.log_uart(f"ESP32> STEP {dx*self.step_mm:.0f} {dd*self.step_mm:.0f}")
            return True, "ok"

    def drop_active(self, raw_user: str) -> tuple[bool, str]:
        with self.lock:
            u = sanitize_username(raw_user)
            if self.game_mode != "PLAY":
                return False, "not_playing"
            if u != "operator" and u != self.player:
                return False, "not_active_player"
            if not self.can_drop() and self.sim_time < self.turn_deadline:
                return False, "chute_keepout"
            if not self.can_drop():
                # Timed out over chute: relocate safely first
                self.x = self.tx = 180.0
                self.d = self.td = 165.0
            self._start_drop_cycle()
            return True, "ok"

    def _start_drop_cycle(self) -> None:
        self.win_latched = False
        self.win_armed = True  # Armed BEFORE release = zero blind window!
        self.prize_falling_hit_at = -1.0
        self.game_mode = "DROPPING"
        self.drop_phase = "LOWERING"
        self.ty = min(max(self.drop_mm, 20.0), Y_MAX_MM)
        self.plays += 1
        self.last_sfx = "DROP"
        self.log_uart("ESP32> DROP")
        self.log_uart("STM32> EVENT DROP_PHASE LOWERING")

    def home_all(self) -> None:
        with self.lock:
            self.estop = False
            self.armed = True
            self.win_armed = False
            self.win_latched = False
            self.drop_phase = "IDLE"
            self.game_mode = "ATTRACT"
            self.hud_mode = "ATTRACT"
            self.player = ""
            self.x = self.tx = 0.0
            self.d = self.td = 0.0
            self.y = self.ty = 0.0
            self.e = self.te = 0.0
            self.homed = True
            self.log_uart("ESP32> HOME -> OK HOMED")

    def emergency_stop(self) -> None:
        with self.lock:
            self.estop = True
            self.win_armed = False
            self.win_latched = False
            self.drop_phase = "IDLE"
            self.tx, self.td, self.ty, self.te = self.x, self.d, self.y, self.e
            self.game_mode = "FAULT"
            self.hud_mode = "FAULT"
            self.player = ""
            self.last_sfx = "FAULT"
            self.log_uart("ESP32> ESTOP -> OK ESTOP_HOLD (Y energized!)")

    def trigger_win_switch(self) -> None:
        """Simulate prize hitting chute paddle microswitch wired to ESP32 GPIO27."""
        with self.lock:
            if self.win_armed:
                self.win_latched = True
                self.log_uart("ISR27> GPIO27 FALLING -> WIN_LATCHED!")

    def power_cycle(self) -> None:
        with self.lock:
            self.hud_mode = "BOOT"
            self.boot_until = self.sim_time + 2.6
            self.last_sfx = "BOOT"
            self.home_all()
            self.hud_mode = "BOOT"

    # --- Rotary Encoder (Stock Ender 3 12864 LCD) ---
    def encoder_turn(self, delta: int) -> None:
        with self.lock:
            if self.hud_mode != "MENU":
                return
            self.last_sfx = "CLICK"
            if not self.menu_editing:
                self.menu_idx = (self.menu_idx + delta) % len(MENU_ITEMS)
                return
            if self.menu_idx == 3:
                self.x = self.tx = min(max(self.x + delta * 5.0, 0.0), X_MAX_MM)
            elif self.menu_idx == 4:
                self.d = self.td = min(max(self.d + delta * 5.0, 0.0), D_MAX_MM)
            elif self.menu_idx == 5:
                self.y = self.ty = min(max(self.y + delta * 5.0, 0.0), Y_MAX_MM)
            elif self.menu_idx == 6:
                self.grip_ma = min(max(self.grip_ma + delta * 25, 250), 950)
            elif self.menu_idx == 7:
                self.drop_mm = min(max(self.drop_mm + delta * 5.0, 30.0), Y_MAX_MM)

    def encoder_click(self) -> None:
        with self.lock:
            self.last_sfx = "CLICK"
            if self.hud_mode != "MENU":
                self.hud_mode = "MENU"
                self.menu_idx = 0
                self.menu_editing = False
                return
            if self.menu_editing:
                self.menu_editing = False
                return
            if self.menu_idx == 0:
                self.hud_mode = "PLAY" if self.game_mode == "PLAY" else "ATTRACT"
            elif self.menu_idx == 1:
                self.home_all()
            elif self.menu_idx == 2:
                if self.can_drop():
                    self._start_drop_cycle()
                self.hud_mode = "PLAY"
            elif self.menu_idx in (3, 4, 5, 6, 7):
                self.menu_editing = True
            elif self.menu_idx == 8:
                self.buzzer_muted = not self.buzzer_muted
            elif self.menu_idx == 9:
                self.armed = False
                self.emergency_stop()

    def _move_toward(self, cur: float, tgt: float, speed: float, dt: float) -> float:
        diff = tgt - cur
        step = speed * dt
        if abs(diff) <= step:
            return tgt
        return cur + (step if diff > 0 else -step)

    def _attempt_grab(self) -> None:
        for pr in self.prizes:
            if pr.won or pr.held:
                continue
            dist = math.hypot(self.x - pr.x, self.d - pr.d)
            if dist <= pr.radius + 22.0 and self.grip_ma >= 350:
                pr.held = True
                break

    def _finish_win(self) -> None:
        self.win_armed = False
        self.win_latched = False
        self.wins += 1
        self.last_winner = self.player or "operator"
        safe = csv_safe(self.last_winner)
        self.winners_log.append(
            (datetime.datetime.now().isoformat(timespec="seconds"), safe, "to_mail")
        )
        self.game_mode = "WIN"
        self.hud_mode = "WIN" if self.hud_mode != "MENU" else "MENU"
        self.show_until = self.sim_time + 4.0
        self.last_sfx = "WIN"
        self.log_uart(f"ESP32> WIN {safe} (logged to winners.csv)")

    def _finish_miss(self) -> None:
        self.win_armed = False
        self.win_latched = False
        self.game_mode = "MISS"
        self.hud_mode = "MISS" if self.hud_mode != "MENU" else "MENU"
        self.show_until = self.sim_time + 2.6
        self.player = ""
        self.last_sfx = "MISS"
        self.log_uart("ESP32> MISS")

    def step_sim(self, dt: float = 0.05) -> None:
        with self.lock:
            self.sim_time += dt

            if self.hud_mode == "BOOT" and self.sim_time >= self.boot_until:
                self.hud_mode = "FAULT" if self.estop else "ATTRACT"

            # Smooth stepper axis motion
            self.x = self._move_toward(self.x, self.tx, 100.0, dt)
            self.d = self._move_toward(self.d, self.td, 100.0, dt)
            self.y = self._move_toward(self.y, self.ty, 40.0, dt)
            self.e = self._move_toward(self.e, self.te, 6.67, dt)

            # Move held prize along with claw
            for pr in self.prizes:
                if pr.held:
                    pr.x, pr.d = self.x, self.d

            # Immediate GPIO27 ISR win trigger during DROPPING or WATCH_WIN!
            if self.prize_falling_hit_at > 0 and self.sim_time >= self.prize_falling_hit_at:
                self.prize_falling_hit_at = -1.0
                self.trigger_win_switch()

            if self.game_mode in ("DROPPING", "WATCH_WIN") and self.win_latched:
                self.drop_phase = "IDLE"
                self.ty = 0.0
                self.te = 0.0
                self._finish_win()
                self.render_lcd()
                return

            # Drop state machine
            if self.drop_phase == "LOWERING" and abs(self.y - self.ty) < 0.01:
                self.drop_phase = "GRIPPING"
                self.te = E_MAX_MM
                self._attempt_grab()
                self.log_uart("STM32> EVENT DROP_PHASE GRIPPING")
            elif self.drop_phase == "GRIPPING" and abs(self.e - self.te) < 0.01:
                self.drop_phase = "SETTLING"
                self.phase_deadline = self.sim_time + 0.4
            elif self.drop_phase == "SETTLING" and self.sim_time >= self.phase_deadline:
                self.drop_phase = "LIFTING"
                self.ty = 0.0
                self.log_uart("STM32> EVENT DROP_PHASE LIFTING")
            elif self.drop_phase == "LIFTING" and abs(self.y - 0.0) < 0.01:
                self.drop_phase = "CARRYING"
                self.tx, self.td = 10.0, 12.0
                self.log_uart("STM32> EVENT DROP_PHASE CARRYING")
            elif self.drop_phase == "CARRYING" and abs(self.x - self.tx) < 0.01 and abs(self.d - self.td) < 0.01:
                # CRITICAL FIX: emit RELEASING BEFORE claw finishes opening!
                self.drop_phase = "RELEASING"
                self.game_mode = "WATCH_WIN"
                self.watch_deadline = self.sim_time + 5.0
                self.te = 0.0
                self.log_uart("STM32> EVENT DROP_PHASE RELEASING")
                for pr in self.prizes:
                    if pr.held:
                        pr.held = False
                        pr.won = True
                        # Prize drops & clicks paddle in 0.45 s — MID-RELEASE (before 1.3s jaw stroke finishes!)
                        self.prize_falling_hit_at = self.sim_time + 0.45
            elif self.drop_phase == "RELEASING" and abs(self.e - 0.0) < 0.01:
                self.drop_phase = "IDLE"

            # Game mode transitions
            if self.game_mode == "ATTRACT" and self.queue and self.homed and not self.estop:
                self.player = self.queue.popleft()
                self.turn_deadline = self.sim_time + self.turn_seconds
                self.tx, self.td = 180.0, 165.0
                self.game_mode = "PLAY"
                if self.hud_mode != "MENU":
                    self.hud_mode = "PLAY"
                self.last_sfx = "COIN"
                self.log_uart(f"ESP32> HUD MODE=PLAY PLAYER={self.player}")
            elif self.game_mode == "PLAY" and self.sim_time >= self.turn_deadline:
                self.drop_active("operator")
            elif self.game_mode == "WATCH_WIN" and self.sim_time >= self.watch_deadline:
                self._finish_miss()
            elif self.game_mode in ("WIN", "MISS") and self.sim_time >= self.show_until:
                self.player = ""
                self.game_mode = "ATTRACT"
                if self.hud_mode != "MENU":
                    self.hud_mode = "ATTRACT"

            # Update EZNeo RGB bar color
            pulse = 0.5 + 0.5 * math.sin(self.sim_time * 4.0)
            if self.game_mode == "WIN":
                self.rgb_color = "#ffe62e" if int(self.sim_time * 8) % 2 else "#39ff6a"
            elif self.game_mode in ("MISS", "FAULT"):
                self.rgb_color = f"#{int(70 + pulse * 180):02x}1118"
            elif self.drop_phase != "IDLE":
                self.rgb_color = "#ff5b1f"
            elif self.game_mode == "PLAY":
                self.rgb_color = "#00dca0"
            else:
                self.rgb_color = f"#14{int(70 + pulse * 175):02x}18"

            self.render_lcd()

    def render_lcd(self) -> Framebuffer128x64:
        fb = self.fb
        fb.clear(0)
        m = self.hud_mode
        if m == "BOOT":
            fb.rect(0, 0, 128, 64)
            fb.text(10, 10, "NECROCLAW", scale=2)
            fb.text(18, 29, "BY TH3D STUDIO")
            fb.hline(4, 40, 120)
            fb.text(4, 44, "6 ENDERS. 1 ARCADE.")
            pct = min(1.0, self.sim_time / max(0.1, self.boot_until))
            fb.fill_rect(6, 55, int(116 * pct), 4)
        elif m == "ATTRACT":
            fb.fill_rect(0, 0, 128, 11, 1)
            fb.text(3, 2, "NECROCLAW", val=0)
            fb.text(90, 2, "READY" if self.homed else "HOME?", val=0)
            # Swinging mini claw
            sway = int(math.sin(self.sim_time * 3.0) * 7)
            dp = 7 + int((math.sin(self.sim_time * 1.8) * 0.5 + 0.5) * 10)
            cx = 20 + sway
            fb.vline(cx - 2, 12, dp)
            fb.vline(cx + 2, 12, dp)
            fb.fill_rect(cx - 5, 12 + dp, 11, 6)
            sp = 4 if int(self.sim_time) % 2 else 8
            fb.line(cx - 4, 18 + dp, cx - sp, 26 + dp)
            fb.line(cx + 4, 18 + dp, cx + sp, 26 + dp)
            fb.vline(cx, 18 + dp, 7)
            fb.vline(42, 12, 39)
            fb.text(46, 15, "JOIN CHAT!")
            fb.text(46, 26, f"Q:{len(self.queue)} WAIT")
            fb.text(46, 37, f"G:{self.grip_ma}MA")
            fb.hline(0, 52, 128)
            fb.text(3, 55, "NECROCLAW.LOCAL")
            fb.text(102, 55, "SIM")
        elif m == "PLAY":
            fb.fill_rect(0, 0, 128, 11, 1)
            fb.text(3, 2, f"P:{(self.player or 'OP')[:10]}", val=0)
            tleft = max(0, int(math.ceil(self.turn_deadline - self.sim_time))) if self.game_mode == "PLAY" else 0
            fb.text(104, 2, f"{tleft:2d}S", val=0)
            fb.rect(2, 13, 124, 5)
            bw = int(122 * (tleft / max(1, self.turn_seconds)))
            fb.fill_rect(3, 14, bw, 3)
            # Radar box
            rx, ry, rw, rh = 4, 21, 54, 39
            fb.rect(rx, ry, rw, rh)
            kw = int((CHUTE_KEEP_X / X_MAX_MM) * rw)
            kh = int((CHUTE_KEEP_D / D_MAX_MM) * rh)
            for xx in range(2, kw, 4):
                for yy in range(2, kh, 4):
                    fb.px(rx + xx, ry + rh - yy)
            cx = rx + 1 + int((self.x / X_MAX_MM) * (rw - 2))
            cy = ry + rh - 1 - int((self.d / D_MAX_MM) * (rh - 2))
            fb.hline(cx - 3, cy, 7)
            fb.vline(cx, cy - 3, 7)
            # Hoist gauge
            fb.rect(64, 21, 8, 39)
            hf = max(2, int((self.y / Y_MAX_MM) * 37))
            fb.fill_rect(65, 22, 6, hf)
            fb.text(76, 24, f"X:{int(self.x):3d}")
            fb.text(76, 35, f"D:{int(self.d):3d}")
            fb.text(76, 46, "DROP:OK" if self.can_drop() else "CHUTE!")
        elif m == "WIN":
            inv = int(self.sim_time * 5) % 2 == 0
            if inv:
                fb.fill_rect(0, 0, 128, 64, 1)
            fg = 0 if inv else 1
            fb.rect(2, 2, 124, 60, fg)
            fb.text(22, 16, "WINNER!", val=fg, scale=2)
            fb.text(16, 42, (self.last_winner or "CHAMP")[:16], val=fg)
        elif m == "MISS":
            fb.rect(1, 1, 126, 62)
            fb.text(16, 18, "NO PRIZE", scale=2)
            fb.text(16, 44, "TRY AGAIN MORTAL")
        elif m == "FAULT":
            fb.fill_rect(0, 0, 128, 13, 1)
            fb.text(16, 3, "E-STOP / SAFE", val=0)
            fb.text(6, 24, "STEPPERS LOCKED")
            fb.text(6, 37, "CLICK KNOB: MENU")
            fb.text(6, 50, "HOME TO RESUME")
        elif m == "MENU":
            fb.fill_rect(0, 0, 128, 11, 1)
            fb.text(3, 2, "NECRO MENU [EDIT]" if self.menu_editing else "NECRO SERVICE MENU", val=0)
            start = max(0, self.menu_idx - 4)
            for row in range(5):
                idx = start + row
                if idx >= len(MENU_ITEMS):
                    break
                y = 14 + row * 10
                sel = idx == self.menu_idx
                if sel:
                    fb.fill_rect(0, y - 1, 128, 9, 1)
                lbl = MENU_ITEMS[idx]
                if idx == 3:
                    lbl = f"JOG X: {int(self.x)}"
                elif idx == 4:
                    lbl = f"JOG D: {int(self.d)}"
                elif idx == 5:
                    lbl = f"JOG Y: {int(self.y)}"
                elif idx == 6:
                    lbl = f"GRIP: {self.grip_ma}MA"
                elif idx == 7:
                    lbl = f"DROP: {int(self.drop_mm)}MM"
                elif idx == 8:
                    lbl = f"MUTE: {'YES' if self.buzzer_muted else 'NO'}"
                fb.text(6 if sel else 3, y, lbl, val=0 if sel else 1)
        return fb

    def status_dict(self) -> dict:
        with self.lock:
            tleft = max(0, int(math.ceil(self.turn_deadline - self.sim_time))) if self.game_mode == "PLAY" else 0
            return {
                "ok": True,
                "name": "NecroClaw",
                "brand": "TH3D Studio",
                "simulator": True,
                "mode": self.game_mode,
                "hud_mode": self.hud_mode,
                "player": self.player,
                "last_winner": self.last_winner,
                "time_left": tleft,
                "turn_seconds": self.turn_seconds,
                "queue": list(self.queue),
                "wins": self.wins,
                "plays": self.plays,
                "stm32_online": True,
                "x": round(self.x, 2),
                "d": round(self.d, 2),
                "y": round(self.y, 2),
                "e": round(self.e, 2),
                "homed": self.homed,
                "busy": self.drop_phase != "IDLE",
                "can_drop": self.can_drop(),
                "phase": self.drop_phase,
                "stop_x": self.x <= 0.1,
                "stop_y": self.y <= 0.1,
                "stop_z": self.d <= 0.1,
                "grip_ma": self.grip_ma,
                "drop_mm": self.drop_mm,
                "step_mm": self.step_mm,
                "muted": self.buzzer_muted,
            }

    def winners_csv(self) -> str:
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["timestamp", "winner", "status"])
        for row in self.winners_log:
            w.writerow(row)
        return buf.getvalue()


def _make_handler(machine: NecroClawMachine):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):  # quiet logs
            pass

        def _cors(self):
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-API-Key, Authorization")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

        def _json(self, code: int, obj: dict):
            data = json.dumps(obj).encode("utf-8")
            self.send_response(code)
            self._cors()
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _auth_ok(self) -> bool:
            if not machine.require_auth:
                return True
            tok = self.headers.get("X-API-Key", "")
            auth = self.headers.get("Authorization", "")
            if auth.startswith("Bearer "):
                tok = auth[7:]
            if machine.api_key and hmac.compare_digest(tok, machine.api_key):
                return True
            self._json(401, {"ok": False, "error": "unauthorized"})
            return False

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length", "0") or "0")
            if n <= 0:
                return {}
            try:
                return json.loads(self.rfile.read(n).decode("utf-8"))
            except Exception:
                return {}

        def do_OPTIONS(self):
            self.send_response(204)
            self._cors()
            self.end_headers()

        def do_GET(self):
            path = urlparse(self.path).path
            if path == "/api/v1/status":
                self._json(200, machine.status_dict())
            elif path == "/api/v1/winners":
                data = machine.winners_csv().encode("utf-8")
                self.send_response(200)
                self._cors()
                self.send_header("Content-Type", "text/csv")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            elif path in ("/", "/overlay"):
                html = (
                    f"<html><body style='background:#0d1110;color:#39ff6a;font-family:monospace;padding:24px'>"
                    f"<h2>NecroClaw Simulator ({path})</h2><p>Status JSON: <a style='color:#fff' href='/api/v1/status'>/api/v1/status</a></p></body></html>"
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(html)))
                self.end_headers()
                self.wfile.write(html)
            else:
                self._json(404, {"ok": False, "error": "not_found"})

        def do_POST(self):
            # Drain request body first so Windows TCP does not RST on 401
            body = self._body()
            if not self._auth_ok():
                return
            path = urlparse(self.path).path
            if path == "/api/v1/queue/join":
                ok, pos = machine.join_queue(str(body.get("user", "")))
                self._json(200 if ok else 409, {"ok": ok, "position": pos})
            elif path == "/api/v1/queue/leave":
                ok = machine.leave_queue(str(body.get("user", "")))
                self._json(200 if ok else 404, {"ok": ok})
            elif path == "/api/v1/queue/clear":
                machine.clear_queue()
                self._json(200, {"ok": True})
            elif path == "/api/v1/move":
                ok, err = machine.move_active(str(body.get("user", "")), str(body.get("dir", "")))
                self._json(200 if ok else 409, {"ok": ok, "error": None if ok else err})
            elif path == "/api/v1/drop":
                ok, err = machine.drop_active(str(body.get("user", "")))
                self._json(200 if ok else 409, {"ok": ok, "error": None if ok else err})
            elif path == "/api/v1/home":
                machine.home_all()
                self._json(200, {"ok": True})
            elif path == "/api/v1/estop":
                machine.emergency_stop()
                self._json(200, {"ok": True})
            elif path == "/api/v1/config":
                with machine.lock:
                    if "drop_mm" in body:
                        machine.drop_mm = min(max(float(body["drop_mm"]), 20.0), Y_MAX_MM)
                    if "grip_ma" in body:
                        machine.grip_ma = min(max(int(body["grip_ma"]), 250), 950)
                    if "step_mm" in body:
                        machine.step_mm = min(max(float(body["step_mm"]), 5.0), 60.0)
                    if "turn_seconds" in body:
                        machine.turn_seconds = min(max(int(body["turn_seconds"]), 15), 120)
                    if "muted" in body:
                        machine.buzzer_muted = bool(body["muted"])
                self._json(200, {"ok": True})
            else:
                self._json(404, {"ok": False, "error": "not_found"})

    return Handler


def start_api_server(machine: NecroClawMachine, host: str = "127.0.0.1", port: int = 8080) -> ThreadingHTTPServer:
    srv = ThreadingHTTPServer((host, port), _make_handler(machine))
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv
