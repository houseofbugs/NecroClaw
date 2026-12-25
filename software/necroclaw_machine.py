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

import base64
import collections
import csv
import datetime
import hmac
import io
import json
import math
import random
import re
import sys
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import parse_qs, unquote, urlparse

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

# --- 3D CAD & Physics Constants (Z-up mm) ---
CLAW_OFFSET_X = 92.0
CLAW_OFFSET_D = 64.0
DECK_TOP_Z = 64.0
GANTRY_Z = 510.0
YOKE_HOME_TOP_Z = 460.0
CHUTE_Z_MIN = 64.0
CHUTE_Z_MAX = 124.0
SHELF_Z_TOP = 72.0
GRAVITY_MM_S2 = 9810.0
HOIST_SPOOL_RADIUS_MM = 18.0
GT2_PULLEY_PITCH_RADIUS_MM = 6.3661977
VWHEEL_RADIUS_MM = 10.5
LEADSCREW_LEAD_MM = 8.0
SWING_CLAMP_DEG = 10.0
PADDLE_MAX_DEG = 38.0
CLAW_HOLD_DROP_MM = 98.0
PRIZE_RESTITUTION = 0.24
CHUTE_RAMP_D_MIN = 12.0
CHUTE_RAMP_D_MAX = 125.0
CHUTE_RAMP_Z_MIN = 24.0
CHUTE_RAMP_Z_MAX = 96.0
CHUTE_PADDLE_TRIGGER_D = 28.0
HERO_PRIZE_KINDS = (
    "gachapon",
    "chrome_skull",
    "silk_spool",
    "zombie_duck",
    "mystery_cube",
    "trophy",
)

# Exact 4-bar claw linkage & swept inner-scoop finger capsules (from cad/claw-machine.step & claw-finger.stl)
CLAW_NUT_CLEVIS_R = 16.648
CLAW_NUT_CLEVIS_Z_REL = -103.21
CLAW_FINGER_PIVOT_R = 32.864
CLAW_FINGER_PIVOT_Z_REL = -118.638
CLAW_FINGER_EAR_R0 = -13.352
CLAW_FINGER_EAR_Z0 = -4.21
CLAW_FINGER_EAR_RADIUS = 14.0
CLAW_LINK_LEN = 20.0
CLAW_FINGER_AZIMUTHS_RAD = (0.0, 2.0 * math.pi / 3.0, 4.0 * math.pi / 3.0)
CLAW_HUB_LOCAL = (0.0, 0.0, -138.0)
CLAW_HUB_RADIUS = 20.0
CLAW_FINGER_CAP_RADIUS = 5.6
# (p0, p1, r_cap) — radii match measured claw-finger.stl blade widths (13.6..19.2 mm wide curved scoops!)
CLAW_FINGER_SEGMENTS = (
    ((0.0, 14.0, -12.0), (0.0, 26.5, -34.0), 4.6),
    ((0.0, 26.5, -34.0), (0.0, 28.0, -54.0), 6.8),
    ((0.0, 28.0, -54.0), (0.0, 23.5, -67.0), 6.8),
    ((0.0, 23.5, -67.0), (0.0, 19.8, -76.5), 5.2),
)
PRIZE_MU_BY_KIND = {
    "zombie_duck": 0.78,
    "mystery_cube": 0.76,
    "silk_spool": 0.74,
    "trophy": 0.68,
    "gachapon": 0.62,
    "chrome_skull": 0.58,
}


def solve_claw_linkage_angle(e: float) -> float:
    """Closed-form 2D (R, Z) 4-bar linkage solver returning finger_rot_x (radians).

    Exact match to `solveClawLinkage(e)` in `software/web3d/scene3d.js`.
    """
    rp = CLAW_FINGER_PIVOT_R
    zp = CLAW_FINGER_PIVOT_Z_REL
    rn = CLAW_NUT_CLEVIS_R
    zn = CLAW_NUT_CLEVIS_Z_REL + e
    er0 = CLAW_FINGER_EAR_R0
    ez0 = CLAW_FINGER_EAR_Z0
    re_len = CLAW_FINGER_EAR_RADIUS
    link_len = CLAW_LINK_LEN

    dr = rn - rp
    dz = zn - zp
    d_raw = math.hypot(dr, dz)
    d = max(abs(link_len - re_len) + 1e-3, min(link_len + re_len - 1e-3, d_raw))
    a = (re_len * re_len - link_len * link_len + d * d) / (2.0 * d)
    h = math.sqrt(max(0.0, re_len * re_len - a * a))
    ur = dr / d
    uz = dz / d

    e1r = rp + a * ur + h * (-uz)
    e1z = zp + a * uz + h * ur
    e2r = rp + a * ur - h * (-uz)
    e2z = zp + a * uz - h * ur

    if math.hypot(e1r - (rp + er0), e1z - (zp + ez0)) <= math.hypot(e2r - (rp + er0), e2z - (zp + ez0)):
        ear_r, ear_z = e1r, e1z
    else:
        ear_r, ear_z = e2r, e2z

    return math.atan2(ear_z - zp, ear_r - rp) - math.atan2(ez0, er0)


def _closest_point_on_segment(
    px: float, py: float, pz: float,
    ax: float, ay: float, az: float,
    bx: float, by: float, bz: float,
) -> tuple[float, float, float]:
    abx, aby, abz = bx - ax, by - ay, bz - az
    denom = abx * abx + aby * aby + abz * abz
    if denom < 1e-9:
        return ax, ay, az
    t = ((px - ax) * abx + (py - ay) * aby + (pz - az) * abz) / denom
    if t < 0.0:
        t = 0.0
    elif t > 1.0:
        t = 1.0
    return ax + t * abx, ay + t * aby, az + t * abz

_SOFTWARE_DIR = Path(__file__).resolve().parent
WEB3D_DIR = _SOFTWARE_DIR / "web3d"
_WEB3D_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
_WEB3D_MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
}
_STL_NAME_RE = re.compile(r"^[a-z0-9_-]+\.stl$")

# --- VKB Flight Stick (HOSAS / HOTAS) Constants ---
VKB_VENDOR_ID = 0x231D
VKB_PID_NAMES = {
    0x0200: "VKB EVO R",
    0x0201: "VKB EVO L",
}
VKB_DEADZONE = 0.06
VKB_EXPO = 1.25
MAX_ANALOG_SPEED_MM_S = 180.0
JOG_CONT_SPEED_MM_S = 170.0


class VkbWinmmPoller:
    """Zero-dependency Windows winmm poller for VKB flight sticks (VID 0x231D).

    Explicitly filters to `wMid == 0x231D` so virtual devices like 3Dconnexion KMJ
    (`VID 0xBEEF`) never interfere. Falls back to a safe no-op off Windows.
    """

    def __init__(self) -> None:
        self._available = sys.platform == "win32"
        self._winmm = None
        self._joy_caps_cls = None
        self._joy_info_cls = None
        self._slots: list[tuple[int, str, float, float, float, float]] = []
        self._last_scan = -10.0

        if not self._available:
            return
        try:
            import ctypes
            from ctypes import wintypes

            class JOYCAPSW(ctypes.Structure):
                _fields_ = [
                    ("wMid", wintypes.WORD),
                    ("wPid", wintypes.WORD),
                    ("szPname", wintypes.WCHAR * 32),
                    ("wXmin", wintypes.UINT), ("wXmax", wintypes.UINT),
                    ("wYmin", wintypes.UINT), ("wYmax", wintypes.UINT),
                    ("wZmin", wintypes.UINT), ("wZmax", wintypes.UINT),
                    ("wNumButtons", wintypes.UINT),
                    ("wPeriodMin", wintypes.UINT), ("wPeriodMax", wintypes.UINT),
                    ("wRmin", wintypes.UINT), ("wRmax", wintypes.UINT),
                    ("wUmin", wintypes.UINT), ("wUmax", wintypes.UINT),
                    ("wVmin", wintypes.UINT), ("wVmax", wintypes.UINT),
                    ("wCaps", wintypes.UINT),
                    ("wMaxAxes", wintypes.UINT), ("wNumAxes", wintypes.UINT),
                    ("wMaxButtons", wintypes.UINT),
                    ("szRegKey", wintypes.WCHAR * 32),
                    ("szOEMVxD", wintypes.WCHAR * 260),
                ]

            class JOYINFOEX(ctypes.Structure):
                _fields_ = [
                    ("dwSize", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD),
                    ("dwXpos", wintypes.DWORD),
                    ("dwYpos", wintypes.DWORD),
                    ("dwZpos", wintypes.DWORD),
                    ("dwRpos", wintypes.DWORD),
                    ("dwUpos", wintypes.DWORD),
                    ("dwVpos", wintypes.DWORD),
                    ("dwButtons", wintypes.DWORD),
                    ("dwButtonNumber", wintypes.DWORD),
                    ("dwPOV", wintypes.DWORD),
                    ("dwReserved1", wintypes.DWORD),
                    ("dwReserved2", wintypes.DWORD),
                ]

            self._ctypes = ctypes
            self._winmm = ctypes.windll.winmm
            self._joy_caps_cls = JOYCAPSW
            self._joy_info_cls = JOYINFOEX
        except Exception:
            self._available = False

    @staticmethod
    def _shape_axis(raw: float, mn: float, mx: float) -> float:
        span = mx - mn
        if span <= 1.0:
            return 0.0
        mid = mn + span * 0.5
        half = span * 0.5
        v = max(-1.0, min(1.0, (raw - mid) / half))
        av = abs(v)
        if av <= VKB_DEADZONE:
            return 0.0
        mag = ((av - VKB_DEADZONE) / (1.0 - VKB_DEADZONE)) ** VKB_EXPO
        return mag if v > 0.0 else -mag

    def _scan_devices(self, now: float) -> None:
        self._last_scan = now
        if not self._available or self._winmm is None:
            return
        ctypes = self._ctypes
        found: list[tuple[int, str, float, float, float, float]] = []
        try:
            num_devs = int(self._winmm.joyGetNumDevs())
            for slot in range(num_devs):
                caps = self._joy_caps_cls()
                if self._winmm.joyGetDevCapsW(slot, ctypes.byref(caps), ctypes.sizeof(caps)) != 0:
                    continue
                if int(caps.wMid) != VKB_VENDOR_ID:
                    continue
                pid = int(caps.wPid)
                label = VKB_PID_NAMES.get(pid, f"VKB 0x{pid:04X}")
                found.append((
                    slot,
                    label,
                    float(caps.wXmin),
                    float(caps.wXmax),
                    float(caps.wYmin),
                    float(caps.wYmax),
                ))
        except Exception:
            found = []
        self._slots = found

    def poll(self) -> tuple[bool, list[str], float, float, bool]:
        """Return `(native_ok, devices, ax, ay, trigger_stage1)`."""
        if not self._available or self._winmm is None:
            return False, [], 0.0, 0.0, False
        now = time.monotonic()
        if (now - self._last_scan) >= 2.0:
            self._scan_devices(now)
        if not self._slots:
            return False, [], 0.0, 0.0, False

        ctypes = self._ctypes
        sum_x = 0.0
        sum_y = 0.0
        trig = False
        names: list[str] = []
        dead_slot = False
        for slot, label, xmin, xmax, ymin, ymax in self._slots:
            info = self._joy_info_cls()
            info.dwSize = ctypes.sizeof(info)
            info.dwFlags = 0xFF
            if self._winmm.joyGetPosEx(slot, ctypes.byref(info)) != 0:
                dead_slot = True
                continue
            names.append(label)
            sum_x += self._shape_axis(float(info.dwXpos), xmin, xmax)
            sum_y += self._shape_axis(float(info.dwYpos), ymin, ymax)
            # Main Trigger Stage 1 (HID Button 1, bit 0) only so dual-stage pulls never double-fire
            if (int(info.dwButtons) & 0x1) != 0:
                trig = True

        if dead_slot:
            self._last_scan = -10.0
        ax = max(-1.0, min(1.0, sum_x))
        ay = max(-1.0, min(1.0, sum_y))
        return bool(names), names, ax, ay, trig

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

    def pack_bytes(self) -> bytes:
        """Pack 128x64 monochrome framebuffer into 1024 bytes, row-major MSB-first (ST7920)."""
        buf = self.buf
        out = bytearray(LCD_W * LCD_H // 8)
        for y in range(LCD_H):
            row_off = y * LCD_W
            out_off = y * (LCD_W // 8)
            for bx in range(LCD_W // 8):
                px_off = row_off + bx * 8
                byte = 0
                for bit in range(8):
                    if buf[px_off + bit]:
                        byte |= 1 << (7 - bit)
                out[out_off + bx] = byte
        return bytes(out)


@dataclass
class Prize:
    pid: int
    x: float
    d: float
    radius: float = 16.0
    color: str = "#39ff6a"
    held: bool = False
    won: bool = False
    z: Optional[float] = None
    vz: float = 0.0
    vx: float = 0.0
    vd: float = 0.0
    rx: float = 0.0
    ry: float = 0.0
    rz: float = 0.0
    wrx: float = 0.0
    wry: float = 0.0
    wrz: float = 0.0
    falling: bool = False
    kind: str = "gachapon"

    def __post_init__(self) -> None:
        if self.z is None:
            self.z = DECK_TOP_Z + self.radius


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
    drop_mm: float = 194.0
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
    sfx_seq: int = 1
    rgb_color: str = "#26cc22"

    # 3D dynamic state (pendulum sway, hoist spool, leadscrew, chute paddle)
    swing_x: float = 0.0
    swing_d: float = 0.0
    _swing_vx: float = 0.0
    _swing_vd: float = 0.0
    _prev_vx: float = 0.0
    _prev_vd: float = 0.0
    _prev_y_vel: float = 0.0
    _prev_e_vel: float = 0.0
    _vx_cmd: float = 0.0
    _vd_cmd: float = 0.0
    _grip_stall_hit: bool = False
    _lower_blocked: bool = False
    _release_active: bool = False
    spool_rad: float = 0.0
    pulley_x_rad: float = 0.0
    pulley_d_rad: float = 0.0
    wheel_x_rad: float = 0.0
    wheel_d_rad: float = 0.0
    screw_rad: float = 0.0
    paddle_deg: float = 0.0
    _paddle_vel: float = 0.0
    _paddle_target_until: float = -1.0

    # Virtual prizes
    prizes: list = field(default_factory=list)
    fb: Framebuffer128x64 = field(default_factory=Framebuffer128x64)
    lock: threading.RLock = field(default_factory=threading.RLock)
    rng: random.Random = field(init=False)

    # VKB flight stick (HOSAS/HOTAS) state
    vkb_enabled: bool = True
    _client_visible_until: float = 0.0
    _trigger_prev: bool = False
    _trigger_drop_lockout_until: float = 0.0
    vkb_devices: list = field(default_factory=list)
    vkb_x: float = 0.0
    vkb_y: float = 0.0
    vkb_trigger: bool = False
    vkb_active_until: float = 0.0
    vkb_native: bool = False
    _vkb_poller: VkbWinmmPoller = field(default_factory=VkbWinmmPoller, repr=False)

    # Low-latency sim/HUD state caching & continuous keyboard/D-pad jog
    boot_id: str = field(default_factory=lambda: f"{time.time_ns():x}")
    _jog_vx_norm: float = 0.0
    _jog_vd_norm: float = 0.0
    _jog_vel_until: float = 0.0
    _lcd_fb_snap: bytes = field(default=b"", repr=False)
    _lcd_b64_cache: str = field(default="", repr=False)
    _last_lcd_render_t: float = -1.0
    _last_lcd_sig: tuple = field(default=(), repr=False)

    @property
    def sfx_name(self) -> str:
        return self.last_sfx

    def emit_sfx(self, name: str) -> None:
        self.last_sfx = name
        self.sfx_seq += 1

    def _get_cached_lcd_b64(self) -> str:
        snap = bytes(self.fb.buf)
        if snap != self._lcd_fb_snap or not self._lcd_b64_cache:
            self._lcd_fb_snap = snap
            self._lcd_b64_cache = base64.b64encode(self.fb.pack_bytes()).decode("ascii")
        return self._lcd_b64_cache

    def pack_lcd_b64(self) -> str:
        with self.lock:
            return self._get_cached_lcd_b64()

    def _surface_z_at_world(self, wx: float, wd: float) -> float:
        """Return support surface height Z (mm) in CAD world coords."""
        # Sloped chute ramp: X_world in [37, 147], D_world in [5.2, 125], Z 96 at D=125 down to 24 at D=12
        if CHUTE_WORLD_X[0] <= wx <= CHUTE_WORLD_X[1] and CHUTE_WORLD_Y[0] <= wd <= CHUTE_WORLD_Y[1]:
            span = CHUTE_RAMP_D_MAX - CHUTE_RAMP_D_MIN
            frac = min(1.0, max(0.0, (wd - CHUTE_RAMP_D_MIN) / span))
            return CHUTE_RAMP_Z_MIN + frac * (CHUTE_RAMP_Z_MAX - CHUTE_RAMP_Z_MIN)
        # Chute shelf: X_world in (147, 172], D_world in [5.2, 125], height 64..72
        if CHUTE_SHELF_X[0] < wx <= CHUTE_SHELF_X[1] and CHUTE_WORLD_Y[0] <= wd <= CHUTE_WORLD_Y[1]:
            return SHELF_Z_TOP
        return DECK_TOP_Z

    def _surface_z_at(self, x: float, d: float) -> float:
        return self._surface_z_at_world(CLAW_OFFSET_X + x, CLAW_OFFSET_D + d)

    def _kick_paddle(self) -> None:
        self._paddle_target_until = self.sim_time + 0.22
        if self._paddle_vel < 180.0:
            self._paddle_vel = 220.0

    def __post_init__(self) -> None:
        self.rng = random.Random(self.seed)
        self.respawn_prizes()
        self.uart_log.append("STM32> EVENT BOOT NECROCLAW_STM32 v1.0")
        if self.auto_home:
            self.homed = True
        self.render_lcd()

    def respawn_prizes(self) -> None:
        palette = ["#ff5b6e", "#39ff6a", "#5ec2ff", "#ffcf4a", "#c97aff", "#ff8a3d"]
        with self.lock:
            self.prizes = []
            pid = 1
            # 12 base-layer prizes scattered outside chute keepout
            for x in (110.0, 155.0, 198.0, 230.0):
                for d in (60.0, 115.0, 165.0, 215.0):
                    if x < CHUTE_KEEP_X and d < CHUTE_KEEP_D:
                        continue
                    px = min(max(x + self.rng.uniform(-7, 7), 8.0), X_MAX_MM - 8.0)
                    pd = min(max(d + self.rng.uniform(-7, 7), FRONT_MIN_D + 14.0), D_MAX_MM - 8.0)
                    radius = 16.0
                    pz = self._surface_z_at(px, pd) + radius
                    kind = HERO_PRIZE_KINDS[(pid - 1) % len(HERO_PRIZE_KINDS)]
                    self.prizes.append(
                        Prize(
                            pid=pid,
                            x=px,
                            d=pd,
                            radius=radius,
                            color=palette[(pid - 1) % len(palette)],
                            z=pz,
                            vz=0.0,
                            vx=0.0,
                            vd=0.0,
                            rx=0.0,
                            ry=0.0,
                            rz=self.rng.uniform(-math.pi, math.pi),
                            falling=False,
                            kind=kind,
                        )
                    )
                    pid += 1

            # 4 upper-layer heap prizes dropped gently from Z=118..132 mm to form a real 3D pile
            heap_spots = (
                (176.0, 162.0, 122.0),
                (212.0, 152.0, 128.0),
                (196.0, 198.0, 120.0),
                (224.0, 186.0, 132.0),
            )
            for hx, hd, hz in heap_spots:
                px = hx + self.rng.uniform(-5, 5)
                pd = hd + self.rng.uniform(-5, 5)
                kind = HERO_PRIZE_KINDS[(pid - 1) % len(HERO_PRIZE_KINDS)]
                self.prizes.append(
                    Prize(
                        pid=pid,
                        x=px,
                        d=pd,
                        radius=16.0,
                        color=palette[(pid - 1) % len(palette)],
                        z=hz,
                        vz=0.0,
                        vx=self.rng.uniform(-8, 8),
                        vd=self.rng.uniform(-8, 8),
                        rx=self.rng.uniform(-0.4, 0.4),
                        ry=self.rng.uniform(-0.4, 0.4),
                        rz=self.rng.uniform(-math.pi, math.pi),
                        falling=True,
                        kind=kind,
                    )
                )
                pid += 1

            # Pre-settle pile for 0.65s of pure rigid-body prize physics
            saved_phase = self.drop_phase
            self.drop_phase = "IDLE"
            settle_dt = 1.0 / 120.0
            for _ in range(78):
                self._step_prizes_and_claw_contacts(settle_dt, 0.0, 0.0, 0.0, 0.0, False)
            self.drop_phase = saved_phase
            for pr in self.prizes:
                pr.held = False
                pr.falling = False
                pr.vx = 0.0
                pr.vd = 0.0
                pr.vz = 0.0
                pr.wrx = 0.0
                pr.wry = 0.0
                pr.wrz = 0.0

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
        self._grip_stall_hit = False
        self._lower_blocked = False
        self._release_active = False
        self.game_mode = "DROPPING"
        self.drop_phase = "LOWERING"
        self.ty = min(max(self.drop_mm, 20.0), Y_MAX_MM)
        self.plays += 1
        self.emit_sfx("DROP")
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
            self.swing_x = 0.0
            self.swing_d = 0.0
            self._swing_vx = 0.0
            self._swing_vd = 0.0
            self._prev_vx = 0.0
            self._prev_vd = 0.0
            self._vx_cmd = 0.0
            self._vd_cmd = 0.0
            self.spool_rad = 0.0
            self.pulley_x_rad = 0.0
            self.pulley_d_rad = 0.0
            self.wheel_x_rad = 0.0
            self.wheel_d_rad = 0.0
            self.screw_rad = 0.0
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
            self.emit_sfx("FAULT")
            self.log_uart("ESP32> ESTOP -> OK ESTOP_HOLD (Y energized!)")

    def trigger_win_switch(self) -> None:
        """Simulate prize hitting chute paddle microswitch wired to ESP32 GPIO27."""
        with self.lock:
            self._kick_paddle()
            if self.win_armed:
                self.win_latched = True
                self.emit_sfx("WIN_LATCH")
                self.log_uart("ISR27> GPIO27 FALLING -> WIN_LATCHED!")

    def power_cycle(self) -> None:
        with self.lock:
            self.hud_mode = "BOOT"
            self.boot_until = self.sim_time + 2.6
            self.paddle_deg = 0.0
            self._paddle_vel = 0.0
            self._paddle_target_until = -1.0
            self.home_all()
            self.hud_mode = "BOOT"
            self.emit_sfx("BOOT")

    def trigger_primary_action(self, source: str = "vkb") -> tuple[bool, str]:
        """Main flight-stick trigger: start a new game if idle, or drop claw when playing."""
        with self.lock:
            self.vkb_active_until = self.sim_time + 2.5
            # Do not interrupt an active drop cycle mid-flight
            if self.game_mode in ("DROPPING", "WATCH_WIN"):
                return False, "busy"
            if self.game_mode != "PLAY":
                if self.game_mode not in ("ATTRACT", "WIN", "MISS", "FAULT") or self.drop_phase != "IDLE":
                    return False, "busy"
                if self.estop or not self.homed:
                    self.home_all()
                if self.hud_mode == "BOOT":
                    self.boot_until = self.sim_time
                self.win_armed = False
                self.win_latched = False
                self.drop_phase = "IDLE"
                self.player = self.queue.popleft() if self.queue else "vkb_pilot"
                self.turn_deadline = self.sim_time + self.turn_seconds
                if not self.can_drop_at(self.x, self.d):
                    self.tx, self.td = 180.0, 165.0
                else:
                    self.tx, self.td = self.x, self.d
                self.game_mode = "PLAY"
                self.hud_mode = "PLAY"
                self._trigger_drop_lockout_until = self.sim_time + 0.45
                self.emit_sfx("COIN")
                self.log_uart(f"ESP32> {source.upper()} TRIGGER -> START PLAY ({self.player})")
                return True, "started"

            # Currently in PLAY mode
            if self.hud_mode == "MENU":
                self.hud_mode = "PLAY"
                self.menu_editing = False
                self._trigger_drop_lockout_until = self.sim_time + 0.30
                self.emit_sfx("CLICK")
                return True, "menu_exit"
            if self.sim_time < self._trigger_drop_lockout_until:
                return False, "lockout"
            if self.drop_phase != "IDLE":
                return False, "busy"
            ok, err = self.drop_active("operator")
            if not ok and err == "chute_keepout":
                self.emit_sfx("FAULT")
                self.log_uart(f"ESP32> {source.upper()} DROP BLOCKED (CHUTE KEEPOUT)")
            return ok, err

    def set_jog_velocity(self, vx_norm: float, vd_norm: float, auto_start: bool = True) -> tuple[bool, str]:
        """Set normalized continuous XY jog velocity for held keyboard / HUD D-pad."""
        vx = max(-1.0, min(1.0, float(vx_norm)))
        vd = max(-1.0, min(1.0, float(vd_norm)))
        mag = math.hypot(vx, vd)
        if mag > 1.0:
            vx /= mag
            vd /= mag
        with self.lock:
            if abs(vx) > 0.001 or abs(vd) > 0.001:
                if (
                    auto_start
                    and self.game_mode in ("ATTRACT", "WIN", "MISS")
                    and self.drop_phase == "IDLE"
                    and self.homed
                    and not self.estop
                ):
                    if self.hud_mode == "BOOT":
                        self.boot_until = self.sim_time
                    self.player = self.queue.popleft() if self.queue else "operator"
                    self.turn_deadline = self.sim_time + self.turn_seconds
                    self.tx, self.td = self.x, self.d
                    self.game_mode = "PLAY"
                    if self.hud_mode != "MENU":
                        self.hud_mode = "PLAY"
                    self.emit_sfx("COIN")
                    self.log_uart(f"ESP32> JOG START PLAY ({self.player})")
                self._jog_vx_norm = vx
                self._jog_vd_norm = vd
                self._jog_vel_until = self.sim_time + 0.45
            else:
                self._jog_vx_norm = 0.0
                self._jog_vd_norm = 0.0
                self._jog_vel_until = 0.0
            return True, "ok"

    def apply_analog_stick(self, ax: float, ay: float, dt: float) -> None:
        """Apply proportional 60 Hz analog gantry deflection (-1..+1, USB HID Y inverted)."""
        ax = max(-1.0, min(1.0, float(ax)))
        ay = max(-1.0, min(1.0, float(ay)))
        safe_dt = max(0.0, min(float(dt), 0.1))
        with self.lock:
            self.vkb_x = ax
            self.vkb_y = ay
            if abs(ax) > 0.001 or abs(ay) > 0.001:
                self.vkb_active_until = self.sim_time + 2.5
                if self.game_mode == "PLAY" and self.drop_phase == "IDLE" and self.y <= 2.0:
                    nx = min(max(self.x + ax * MAX_ANALOG_SPEED_MM_S * safe_dt, 0.0), X_MAX_MM)
                    nd = min(max(self.d + (-ay) * MAX_ANALOG_SPEED_MM_S * safe_dt, 0.0), D_MAX_MM)
                    self.x = self.tx = nx
                    self.d = self.td = nd
                    self._vx_cmd = 0.0
                    self._vd_cmd = 0.0

    # --- Rotary Encoder (Stock Ender 3 12864 LCD) ---
    def encoder_turn(self, delta: int) -> None:
        with self.lock:
            if self.hud_mode != "MENU":
                return
            self.emit_sfx("CLICK")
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
            self.emit_sfx("CLICK")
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

    @staticmethod
    def _move_trapezoid(cur: float, tgt: float, vel: float, max_speed: float, max_accel: float, dt: float) -> tuple[float, float]:
        diff = tgt - cur
        if abs(diff) <= 0.05 and abs(vel) <= 2.0:
            return tgt, 0.0
        direction = 1.0 if diff >= 0.0 else -1.0
        dist = abs(diff)
        # Braking speed envelope: v_limit = sqrt(2 * a * dist)
        brake_speed = math.sqrt(2.0 * max_accel * dist)
        desired_v = direction * min(max_speed, brake_speed)
        dv = desired_v - vel
        max_dv = max_accel * dt
        if abs(dv) <= max_dv:
            new_v = desired_v
        else:
            new_v = vel + (max_dv if dv > 0.0 else -max_dv)
        new_pos = cur + new_v * dt
        if (direction > 0.0 and new_pos >= tgt) or (direction < 0.0 and new_pos <= tgt):
            return tgt, 0.0
        return new_pos, new_v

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
        self.emit_sfx("WIN")
        self.log_uart(f"ESP32> WIN {safe} (logged to winners.csv)")

    def _finish_miss(self) -> None:
        self.win_armed = False
        self.win_latched = False
        self.game_mode = "MISS"
        self.hud_mode = "MISS" if self.hud_mode != "MENU" else "MENU"
        self.show_until = self.sim_time + 2.6
        self.player = ""
        self.emit_sfx("MISS")
        self.log_uart("ESP32> MISS")

    def _build_claw_capsules_world(self) -> tuple[tuple[float, float, float], list[tuple[int, tuple[float, float, float], tuple[float, float, float], float]]]:
        """Return (hub_world_pos, [(finger_idx, a_world, b_world, radius), ...]) in CAD mm."""
        ox = CLAW_OFFSET_X + self.x
        od = CLAW_OFFSET_D + self.d
        oz = YOKE_HOME_TOP_Z - self.y

        # Match scene3d.js clawPivotGroup: rotation.order = "YXZ", ry = swing_x, rx = -swing_d
        cy = math.cos(math.radians(self.swing_x))
        sy = math.sin(math.radians(self.swing_x))
        cx = math.cos(math.radians(-self.swing_d))
        sx = math.sin(math.radians(-self.swing_d))

        # R = Ry(swing_x) * Rx(-swing_d)
        r00, r01, r02 = cy, sy * sx, sy * cx
        r10, r11, r12 = 0.0, cx, -sx
        r20, r21, r22 = -sy, cy * sx, cy * cx

        def to_world(lx: float, ly: float, lz: float) -> tuple[float, float, float]:
            return (
                ox + r00 * lx + r01 * ly + r02 * lz,
                od + r10 * lx + r11 * ly + r12 * lz,
                oz + r20 * lx + r21 * ly + r22 * lz,
            )

        hub_w = to_world(*CLAW_HUB_LOCAL)

        f_rx = solve_claw_linkage_angle(self.e)
        cf = math.cos(f_rx)
        sf = math.sin(f_rx)

        caps: list[tuple[int, tuple[float, float, float], tuple[float, float, float], float]] = []
        for fi, az in enumerate(CLAW_FINGER_AZIMUTHS_RAD):
            ca = math.cos(az)
            sa = math.sin(az)

            def finger_to_world(fx: float, fy: float, fz: float) -> tuple[float, float, float]:
                # Rotate around arm +X by f_rx
                ay = fy * cf - fz * sf + CLAW_FINGER_PIVOT_R
                az_p = fy * sf + fz * cf + CLAW_FINGER_PIVOT_Z_REL
                ax = fx
                # Rotate around claw +Z by azimuth
                lx = ax * ca - ay * sa
                ly = ax * sa + ay * ca
                return to_world(lx, ly, az_p)

            for p0, p1, r_seg in CLAW_FINGER_SEGMENTS:
                caps.append((
                    fi,
                    finger_to_world(*p0),
                    finger_to_world(*p1),
                    r_seg,
                ))
        return hub_w, caps

    def _step_prizes_and_claw_contacts(
        self,
        sub_dt: float,
        claw_vx: float,
        claw_vd: float,
        claw_vy: float,
        claw_ve: float,
        interact_claw: bool,
    ) -> tuple[bool, float, float, bool]:
        """Single 240 Hz rigid-body sub-step for prize gravity, claw capsule contact, pile & chute walls.

        Returns `(paddle_struck, upward_claw_force, max_pinch_force, grip_stalled)`.
        """
        paddle_struck = False
        upward_claw_force = 0.0
        grip_stalled = False
        max_pinch_force = 0.0
        grip_scale = max(0.35, min(2.2, self.grip_ma / 450.0))
        stall_thresh = 42000.0 * grip_scale

        # Precompute world-space claw colliders once per sub-step
        hub_w, caps = self._build_claw_capsules_world() if interact_claw else ((0.0, 0.0, 0.0), [])
        claw_vz = -claw_vy
        ox = CLAW_OFFSET_X + self.x
        od = CLAW_OFFSET_D + self.d
        oz = YOKE_HOME_TOP_Z - self.y
        # Pendulum angular velocity (rad/s) for true rotating basket surface velocity
        om_y = math.radians(self._swing_vx)
        om_x = math.radians(-self._swing_vd)
        # Approximate tangential inward speed of finger scoop tips as e increases
        finger_close_speed = claw_ve * 5.0

        # Ramp geometry (Z 96 at D=125 down to 24 at D=12)
        ramp_sin = (CHUTE_RAMP_Z_MAX - CHUTE_RAMP_Z_MIN) / math.hypot(
            CHUTE_RAMP_Z_MAX - CHUTE_RAMP_Z_MIN, CHUTE_RAMP_D_MAX - CHUTE_RAMP_D_MIN
        )
        k_n = 35000.0
        c_n = 280.0

        # 1. Gravity + claw capsule contact forces per prize
        active_prizes: list[Prize] = [p for p in self.prizes if not p.won]
        for pr in active_prizes:
            if pr.z is None:
                pr.z = self._surface_z_at(pr.x, pr.d) + pr.radius

            # Gravity
            pr.vz -= GRAVITY_MM_S2 * sub_dt

            wx = CLAW_OFFSET_X + pr.x
            wd = CLAW_OFFSET_D + pr.d
            wz = pr.z

            engaged_fingers: set[int] = set()
            radial_pinch_sum = 0.0

            if interact_claw:
                mu = PRIZE_MU_BY_KIND.get(pr.kind, 0.68) * grip_scale
                # Check hub dome sphere first (bonks prizes out/down when claw lands on top)
                hdx, hdy, hdz = wx - hub_w[0], wd - hub_w[1], wz - hub_w[2]
                hdist = math.sqrt(hdx * hdx + hdy * hdy + hdz * hdz)
                hmin = pr.radius + CLAW_HUB_RADIUS
                if hdist < hmin:
                    if hdist < 1e-5:
                        nx, ny, nz = 0.0, 0.0, -1.0
                        pen = hmin
                    else:
                        inv = 1.0 / hdist
                        nx, ny, nz = hdx * inv, hdy * inv, hdz * inv
                        pen = hmin - hdist
                    vrel_x = pr.vx - claw_vx
                    vrel_y = pr.vd - claw_vd
                    vrel_z = pr.vz - claw_vz
                    vn = vrel_x * nx + vrel_y * ny + vrel_z * nz
                    fn = max(0.0, k_n * pen - c_n * vn)
                    if fn > 0.0:
                        pr.vx += nx * fn * sub_dt
                        pr.vd += ny * fn * sub_dt
                        pr.vz += nz * fn * sub_dt
                        if nz < 0.0:
                            upward_claw_force += (-nz) * fn
                        # Subtle reaction tilt into claw pendulum
                        self._swing_vx = max(-45.0, min(45.0, self._swing_vx - nx * fn * sub_dt * 0.0045))
                        self._swing_vd = max(-45.0, min(45.0, self._swing_vd - ny * fn * sub_dt * 0.0045))
                    # Hard positional push-out fraction to prevent hub tunneling
                    if pen > 0.5:
                        corr = (pen - 0.5) * 0.35
                        pr.x += nx * corr
                        pr.d += ny * corr
                        pr.z += nz * corr
                        wx = CLAW_OFFSET_X + pr.x
                        wd = CLAW_OFFSET_D + pr.d
                        wz = pr.z

                # Check all 12 swept inner-scoop finger capsules
                for fi, a_pt, b_pt, r_cap in caps:
                    cx, cy, cz = _closest_point_on_segment(
                        wx, wd, wz,
                        a_pt[0], a_pt[1], a_pt[2],
                        b_pt[0], b_pt[1], b_pt[2],
                    )
                    dx, dy, dz = wx - cx, wd - cy, wz - cz
                    dist_sq = dx * dx + dy * dy + dz * dz
                    min_d = pr.radius + r_cap
                    if dist_sq >= min_d * min_d:
                        continue
                    if dist_sq < 1e-8:
                        rx_v, ry_v = wx - ox, wd - od
                        rlen = math.hypot(rx_v, ry_v) or 1.0
                        nx, ny, nz = -rx_v / rlen, -ry_v / rlen, 0.0
                        pen = min_d
                    else:
                        dist = math.sqrt(dist_sq)
                        inv = 1.0 / dist
                        nx, ny, nz = dx * inv, dy * inv, dz * inv
                        pen = min_d - dist

                    # Local finger surface velocity = carriage + hoist + pendulum swing (omega x r) + closing sweep
                    rcx, rcy, rcz = cx - ox, cy - od, cz - oz
                    rlen = math.hypot(rcx, rcy) or 1.0
                    sw_vx = om_y * rcz
                    sw_vy = -om_x * rcz
                    sw_vz = om_x * rcy - om_y * rcx
                    f_vx = claw_vx + sw_vx - (rcx / rlen) * finger_close_speed
                    f_vy = claw_vd + sw_vy - (rcy / rlen) * finger_close_speed
                    f_vz = claw_vz + sw_vz

                    vrel_x = pr.vx - f_vx
                    vrel_y = pr.vd - f_vy
                    vrel_z = pr.vz - f_vz
                    vn = vrel_x * nx + vrel_y * ny + vrel_z * nz
                    fn = max(0.0, k_n * pen - c_n * vn)

                    if fn > 0.0:
                        engaged_fingers.add(fi)
                        # Accumulate radial inward pinch component for StallGuard
                        inward = -(nx * (rcx / rlen) + ny * (rcy / rlen))
                        if inward > 0.0:
                            radial_pinch_sum += fn * inward
                        if nz < 0.0:
                            upward_claw_force += (-nz) * fn

                        pr.vx += nx * fn * sub_dt
                        pr.vd += ny * fn * sub_dt
                        pr.vz += nz * fn * sub_dt

                        # Coulomb friction opposing tangential slip (gives cradle lift + realistic slip!)
                        vt_x = vrel_x - vn * nx
                        vt_y = vrel_y - vn * ny
                        vt_z = vrel_z - vn * nz
                        vt_len = math.sqrt(vt_x * vt_x + vt_y * vt_y + vt_z * vt_z)
                        if vt_len > 1e-4:
                            f_fric_max = mu * fn
                            # Viscous-clamped Coulomb impulse so velocity never reverses spuriously
                            dv_fric = min(f_fric_max * sub_dt, vt_len * 0.72)
                            tx, ty, tz = vt_x / vt_len, vt_y / vt_len, vt_z / vt_len
                            pr.vx -= tx * dv_fric
                            pr.vd -= ty * dv_fric
                            pr.vz -= tz * dv_fric
                            # Subtle rotational torque from tangential drag
                            spin_k = 0.015 / max(1.0, pr.radius)
                            pr.wrx += (ny * tz - nz * ty) * dv_fric * spin_k
                            pr.wry += (nz * tx - nx * tz) * dv_fric * spin_k
                            pr.wrz += (nx * ty - ny * tx) * dv_fric * spin_k

                        # Reaction tilt impulse back into claw pendulum
                        self._swing_vx = max(-45.0, min(45.0, self._swing_vx - nx * fn * sub_dt * 0.003))
                        self._swing_vd = max(-45.0, min(45.0, self._swing_vd - ny * fn * sub_dt * 0.003))

                    # Soft positional projection so heavy sweeps never tunnel straight through prizes
                    if pen > 1.2:
                        corr = min(0.8, (pen - 1.2) * 0.28)
                        pr.x += nx * corr
                        pr.d += ny * corr
                        pr.z += nz * corr
                        wx = CLAW_OFFSET_X + pr.x
                        wd = CLAW_OFFSET_D + pr.d
                        wz = pr.z

                if radial_pinch_sum > max_pinch_force:
                    max_pinch_force = radial_pinch_sum
                if len(engaged_fingers) >= 2 and radial_pinch_sum >= stall_thresh:
                    grip_stalled = True

            # Slight air damping for numerical serenity
            air = max(0.0, 1.0 - 0.85 * sub_dt)
            pr.vx *= air
            pr.vd *= air
            pr.vz *= air

            # Integrate positions & tumbling rotation
            pr.x += pr.vx * sub_dt
            pr.d += pr.vd * sub_dt
            pr.z += pr.vz * sub_dt
            pr.rx += pr.wrx * sub_dt
            pr.ry += pr.wry * sub_dt
            pr.rz += pr.wrz * sub_dt

            # Update read-only telemetry `held` flag (ZERO snapping — purely physical!)
            pr.held = (
                len(engaged_fingers) >= 2
                and pr.z > DECK_TOP_Z + pr.radius + 5.0
                and self.drop_phase in ("GRIPPING", "SETTLING", "LIFTING", "CARRYING")
            )

            # Check floor, chute ramp, exterior chute walls & playfield acrylic boundaries
            wx = CLAW_OFFSET_X + pr.x
            wd = CLAW_OFFSET_D + pr.d
            in_chute_xy = (
                CHUTE_WORLD_X[0] <= wx <= CHUTE_WORLD_X[1]
                and CHUTE_WORLD_Y[0] <= wd <= CHUTE_WORLD_Y[1]
            )
            floor_z = self._surface_z_at_world(wx, wd) + pr.radius

            if pr.z <= floor_z:
                pr.z = floor_z
                if pr.vz < -110.0:
                    pr.vz = -pr.vz * PRIZE_RESTITUTION
                else:
                    pr.vz = 0.0

                if in_chute_xy:
                    # Inside chute: roll down steep 32-deg sloped ramp (-D) toward paddle!
                    if pr.vd > -135.0:
                        pr.vd = -135.0
                    pr.vd -= GRAVITY_MM_S2 * ramp_sin * 0.88 * sub_dt
                    pr.vd = max(-500.0, pr.vd * max(0.0, 1.0 - 0.75 * sub_dt))
                    pr.vx *= max(0.0, 1.0 - 3.0 * sub_dt)
                    pr.wrx = pr.vd / max(1.0, pr.radius)
                    pr.rx += (pr.vd * sub_dt) / max(1.0, pr.radius)
                    if wd < CHUTE_PADDLE_TRIGGER_D:
                        paddle_struck = True
                        # Real impact transfer into chute paddle angular velocity
                        impact_v = max(180.0, abs(pr.vd) * 1.45)
                        self._paddle_vel = max(self._paddle_vel, min(520.0, impact_v))
                        self._paddle_target_until = self.sim_time + 0.22
                        pr.won = True
                        pr.falling = False
                        pr.held = False
                        pr.vx = pr.vd = pr.vz = 0.0
                        pr.wrx = pr.wry = pr.wrz = 0.0
                else:
                    # Deck friction & rolling tumble
                    drag = max(0.0, 1.0 - 6.5 * sub_dt)
                    pr.vx *= drag
                    pr.vd *= drag
                    pr.rx += (pr.vd * sub_dt) / max(1.0, pr.radius)
                    pr.ry -= (pr.vx * sub_dt) / max(1.0, pr.radius)
                    pr.wrx *= drag
                    pr.wry *= drag
                    pr.wrz *= drag
                    if abs(pr.vx) < 1.2 and abs(pr.vd) < 1.2:
                        pr.vx = 0.0
                        pr.vd = 0.0
            else:
                # Subtle angular decay while airborne
                ang_drag = max(0.0, 1.0 - 0.6 * sub_dt)
                pr.wrx *= ang_drag
                pr.wry *= ang_drag
                pr.wrz *= ang_drag

            # Exterior prize-chute walls (64..124 mm high; carried prizes above Z=124 clear the lip!)
            if not pr.won and (pr.z - pr.radius) < CHUTE_Z_MAX and pr.z < (CHUTE_Z_MAX + pr.radius * 0.6):
                wx = CLAW_OFFSET_X + pr.x
                wd = CLAW_OFFSET_D + pr.d
                # Push prizes outside the deck walls back out of the chute walls if they approach horizontally
                near_x_wall = CHUTE_WORLD_X[1] <= wx < CHUTE_WORLD_X[1] + pr.radius and CHUTE_WORLD_Y[0] <= wd <= CHUTE_WORLD_Y[1] + pr.radius * 0.5
                near_d_wall = CHUTE_WORLD_Y[1] <= wd < CHUTE_WORLD_Y[1] + pr.radius and CHUTE_WORLD_X[0] <= wx <= CHUTE_WORLD_X[1] + pr.radius * 0.5
                if near_x_wall and pr.vx < 0:
                    pr.x = (CHUTE_WORLD_X[1] + pr.radius) - CLAW_OFFSET_X
                    pr.vx = -pr.vx * 0.25
                if near_d_wall and pr.vd < 0:
                    pr.d = (CHUTE_WORLD_Y[1] + pr.radius) - CLAW_OFFSET_D
                    pr.vd = -pr.vd * 0.25

            # Playfield acrylic boundaries (allow winning prizes inside chute X=[37,147] to exit -D freely)
            if not pr.won and not in_chute_xy:
                if pr.x < 0.0:
                    pr.x = 0.0
                    if pr.vx < 0.0:
                        pr.vx = -pr.vx * 0.3
                elif pr.x > X_MAX_MM:
                    pr.x = X_MAX_MM
                    if pr.vx > 0.0:
                        pr.vx = -pr.vx * 0.3
                if pr.d < FRONT_MIN_D:
                    pr.d = FRONT_MIN_D
                    if pr.vd < 0.0:
                        pr.vd = -pr.vd * 0.3
                elif pr.d > D_MAX_MM:
                    pr.d = D_MAX_MM
                    if pr.vd > 0.0:
                        pr.vd = -pr.vd * 0.3

            # Update read-only telemetry `falling` flag
            pr.falling = (not pr.won) and (not pr.held) and (
                pr.z > floor_z + 2.0 or abs(pr.vz) > 25.0 or (in_chute_xy and abs(pr.vd) > 8.0)
            )

        # 2. Full 3D sphere-sphere rigid-body pile collisions across ALL non-won prizes
        self._resolve_prize_collisions(sub_dt)

        return paddle_struck, upward_claw_force, max_pinch_force, grip_stalled

    def _step_3d_physics(self, dt: float, prev_x: float, prev_d: float, prev_y: float, prev_e: float) -> None:
        """Advance 240 Hz damped pendulum, drivetrain angles, paddle spring, claw contact & prize pile."""
        if dt <= 0.0:
            return
        safe_dt = min(dt, 0.1)
        new_vx = (self.x - prev_x) / safe_dt
        new_vd = (self.d - prev_d) / safe_dt
        claw_vy = (self.y - prev_y) / safe_dt
        claw_ve = (self.e - prev_e) / safe_dt
        ax = max(-4000.0, min(4000.0, (new_vx - self._prev_vx) / safe_dt))
        ad = max(-4000.0, min(4000.0, (new_vd - self._prev_vd) / safe_dt))
        self._prev_vx = new_vx
        self._prev_vd = new_vd
        self._prev_y_vel = claw_vy
        self._prev_e_vel = claw_ve

        line_len = max(120.0, 110.0 + self.y)
        omega_n = math.sqrt(GRAVITY_MM_S2 / line_len)
        zeta = 0.24
        k_acc = 1.35 * (180.0 / math.pi) / line_len

        # Sub-step at ~240 Hz for rock-solid rigid-body claw-finger contact & pile stacking
        steps = max(1, int(math.ceil(safe_dt / (1.0 / 240.0))))
        sub_dt = safe_dt / steps
        interact_claw = self.drop_phase != "IDLE" or self.y > 20.0
        any_paddle_struck = False
        up_force_max = 0.0
        stalled_now = False

        for _ in range(steps):
            acc_sx = -(omega_n * omega_n) * self.swing_x - 2.0 * zeta * omega_n * self._swing_vx - ax * k_acc
            acc_sd = -(omega_n * omega_n) * self.swing_d - 2.0 * zeta * omega_n * self._swing_vd - ad * k_acc
            self._swing_vx += acc_sx * sub_dt
            self._swing_vd += acc_sd * sub_dt
            self.swing_x += self._swing_vx * sub_dt
            self.swing_d += self._swing_vd * sub_dt
            if self.swing_x > SWING_CLAMP_DEG:
                self.swing_x = SWING_CLAMP_DEG
                if self._swing_vx > 0:
                    self._swing_vx = 0.0
            elif self.swing_x < -SWING_CLAMP_DEG:
                self.swing_x = -SWING_CLAMP_DEG
                if self._swing_vx < 0:
                    self._swing_vx = 0.0
            if self.swing_d > SWING_CLAMP_DEG:
                self.swing_d = SWING_CLAMP_DEG
                if self._swing_vd > 0:
                    self._swing_vd = 0.0
            elif self.swing_d < -SWING_CLAMP_DEG:
                self.swing_d = -SWING_CLAMP_DEG
                if self._swing_vd < 0:
                    self._swing_vd = 0.0

            # Slightly underdamped chute paddle spring (0 -> 38 -> rebound -> 0 deg)
            target = PADDLE_MAX_DEG if self.sim_time < self._paddle_target_until else 0.0
            k_p = 185.0 if target > 0.0 else 95.0
            c_p = 12.0 if target > 0.0 else 7.6
            acc_p = k_p * (target - self.paddle_deg) - c_p * self._paddle_vel
            self._paddle_vel += acc_p * sub_dt
            self.paddle_deg += self._paddle_vel * sub_dt
            if self.paddle_deg < 0.0:
                self.paddle_deg = 0.0
                if self._paddle_vel < 0:
                    self._paddle_vel = 0.0
            elif self.paddle_deg > PADDLE_MAX_DEG:
                self.paddle_deg = PADDLE_MAX_DEG
                if self._paddle_vel > 0:
                    self._paddle_vel = 0.0

            struck, up_f, _pinch_f, stalled = self._step_prizes_and_claw_contacts(
                sub_dt, new_vx, new_vd, claw_vy, claw_ve, interact_claw
            )
            if struck:
                any_paddle_struck = True
            if up_f > up_force_max:
                up_force_max = up_f
            if stalled:
                stalled_now = True

        # Hoist belt slack: stop lowering if claw rests solidly on top of a prize pile
        if self.drop_phase == "LOWERING" and self.y > 40.0 and up_force_max > 22000.0:
            self._lower_blocked = True
            self.ty = self.y

        # TMC2209 StallGuard: freeze claw jaws snugly flush on the prize surface!
        if self.drop_phase == "GRIPPING" and stalled_now and self.e > 2.0:
            self._grip_stall_hit = True
            self.te = self.e

        # Derived mechanical drivetrain rotations
        self.spool_rad = self.y / HOIST_SPOOL_RADIUS_MM
        self.pulley_x_rad = self.x / GT2_PULLEY_PITCH_RADIUS_MM
        self.pulley_d_rad = self.d / GT2_PULLEY_PITCH_RADIUS_MM
        self.wheel_x_rad = self.x / VWHEEL_RADIUS_MM
        self.wheel_d_rad = self.d / VWHEEL_RADIUS_MM
        self.screw_rad = (self.e / LEADSCREW_LEAD_MM) * (2.0 * math.pi)

        if any_paddle_struck:
            self.prize_falling_hit_at = -1.0
            self.trigger_win_switch()

    def _resolve_prize_collisions(self, dt: float) -> None:
        """Full 3D sphere-sphere rigid-body collisions across ALL non-won prizes."""
        active = [p for p in self.prizes if not p.won]
        n = len(active)
        for i in range(n):
            p1 = active[i]
            z1 = p1.z if p1.z is not None else DECK_TOP_Z + p1.radius
            for j in range(i + 1, n):
                p2 = active[j]
                z2 = p2.z if p2.z is not None else DECK_TOP_Z + p2.radius
                min_dist = p1.radius + p2.radius + 0.5
                dx = p2.x - p1.x
                dd = p2.d - p1.d
                dz = z2 - z1
                if abs(dz) >= min_dist or abs(dx) >= min_dist or abs(dd) >= min_dist:
                    continue
                dist_sq = dx * dx + dd * dd + dz * dz
                if dist_sq >= min_dist * min_dist:
                    continue
                if dist_sq < 1e-6:
                    nx, nd, nz, dist = 1.0, 0.0, 0.0, 1.0
                else:
                    dist = math.sqrt(dist_sq)
                    inv = 1.0 / dist
                    nx, nd, nz = dx * inv, dd * inv, dz * inv

                overlap = min_dist - dist
                # Positional separation weighted slightly so stacked top prizes rest on bottom ones
                corr = overlap * 0.5
                p1.x -= nx * corr
                p1.d -= nd * corr
                z1 -= nz * corr
                p2.x += nx * corr
                p2.d += nd * corr
                z2 += nz * corr

                # Clamp floor Z after separation
                f1 = self._surface_z_at(p1.x, p1.d) + p1.radius
                f2 = self._surface_z_at(p2.x, p2.d) + p2.radius
                if z1 < f1:
                    z1 = f1
                if z2 < f2:
                    z2 = f2
                p1.z = z1
                p2.z = z2

                # Normal impulse (restitution 0.24)
                rvx = p2.vx - p1.vx
                rvd = p2.vd - p1.vd
                rvz = p2.vz - p1.vz
                vn = rvx * nx + rvd * nd + rvz * nz
                if vn < 0.0:
                    j_imp = -(1.0 + PRIZE_RESTITUTION) * vn * 0.5
                    p1.vx -= nx * j_imp
                    p1.vd -= nd * j_imp
                    p1.vz -= nz * j_imp
                    p2.vx += nx * j_imp
                    p2.vd += nd * j_imp
                    p2.vz += nz * j_imp

                    # Tangential Coulomb friction + rolling spin transfer
                    vtx, vtd, vtz = rvx - vn * nx, rvd - vn * nd, rvz - vn * nz
                    vt_len = math.sqrt(vtx * vtx + vtd * vtd + vtz * vtz)
                    if vt_len > 1e-4:
                        jt = min(0.35 * j_imp, vt_len * 0.25)
                        tx, ty, tz = vtx / vt_len, vtd / vt_len, vtz / vt_len
                        p1.vx += tx * jt
                        p1.vd += ty * jt
                        p1.vz += tz * jt
                        p2.vx -= tx * jt
                        p2.vd -= ty * jt
                        p2.vz -= tz * jt
                        spin = jt * 0.04 / max(1.0, p1.radius)
                        p1.wrx += (nd * tz - nz * ty) * spin
                        p1.wry += (nz * tx - nx * tz) * spin
                        p2.wrx -= (nd * tz - nz * ty) * spin
                        p2.wry -= (nz * tx - nx * tz) * spin
                elif dt > 0.0:
                    # Gentle micro-nudge spin during resting pile shift
                    nudge = min(0.05, overlap / max(1.0, p1.radius))
                    p1.rx -= nd * nudge
                    p1.ry += nx * nudge
                    p2.rx += nd * nudge
                    p2.ry -= nx * nudge

    def step_sim(self, dt: float = 0.05) -> None:
        with self.lock:
            self.sim_time += dt

            if self.hud_mode == "BOOT" and self.sim_time >= self.boot_until:
                self.hud_mode = "FAULT" if self.estop else "ATTRACT"

            # Capture BEFORE VKB / continuous jog updates so physics computes true velocity
            prev_x, prev_d, prev_y, prev_e = self.x, self.d, self.y, self.e

            # Native Windows winmm VKB flight stick polling (only when /sim3d client is visible)
            if self.vkb_enabled and self.sim_time <= self._client_visible_until:
                native_ok, devs, ax, ay, trig = self._vkb_poller.poll()
                self.vkb_native = native_ok
                self.vkb_devices = devs
                if native_ok:
                    trig_edge = trig and not self._trigger_prev
                    self._trigger_prev = trig
                    self.vkb_trigger = trig
                    if trig_edge:
                        self.trigger_primary_action("vkb")
                    self.apply_analog_stick(ax, ay, dt)
            elif not self.vkb_enabled:
                self._trigger_prev = False
                self.vkb_trigger = False
                self.vkb_x = 0.0
                self.vkb_y = 0.0

            # Continuous held keyboard / D-pad velocity jog (zero discrete step stutter)
            if self.sim_time < self._jog_vel_until:
                if abs(self._jog_vx_norm) > 0.001 or abs(self._jog_vd_norm) > 0.001:
                    if self.game_mode == "PLAY" and self.drop_phase == "IDLE" and self.y <= 2.0:
                        self.x = self.tx = min(max(self.x + self._jog_vx_norm * JOG_CONT_SPEED_MM_S * dt, 0.0), X_MAX_MM)
                        self.d = self.td = min(max(self.d + self._jog_vd_norm * JOG_CONT_SPEED_MM_S * dt, 0.0), D_MAX_MM)
                        self._vx_cmd = 0.0
                        self._vd_cmd = 0.0
            else:
                self._jog_vx_norm = 0.0
                self._jog_vd_norm = 0.0

            # Smooth trapezoidal acceleration-limited X/D stepper motion (eliminates carry impulse jerk!)
            self.x, self._vx_cmd = self._move_trapezoid(self.x, self.tx, self._vx_cmd, 100.0, 320.0, dt)
            self.d, self._vd_cmd = self._move_trapezoid(self.d, self.td, self._vd_cmd, 100.0, 320.0, dt)
            self.y = self._move_toward(self.y, self.ty, 40.0, dt)
            self.e = self._move_toward(self.e, self.te, 6.67, dt)

            # Advance 240 Hz 3D claw-finger capsule contact, StallGuard, pendulum & pile physics
            self._step_3d_physics(dt, prev_x, prev_d, prev_y, prev_e)

            if self.game_mode in ("DROPPING", "WATCH_WIN") and self.win_latched:
                self.drop_phase = "IDLE"
                self._release_active = False
                self.ty = 0.0
                self.te = 0.0
                self._finish_win()
                self._last_lcd_render_t = self.sim_time
                self.render_lcd()
                return

            # Drop state machine (100% physical — NO teleporting or forced win timer!)
            if self.drop_phase == "LOWERING" and (abs(self.y - self.ty) < 0.01 or self._lower_blocked):
                self._lower_blocked = False
                self._grip_stall_hit = False
                self.drop_phase = "GRIPPING"
                self.te = E_MAX_MM
                self.log_uart("STM32> EVENT DROP_PHASE GRIPPING")
            elif self.drop_phase == "GRIPPING" and (abs(self.e - self.te) < 0.01 or self._grip_stall_hit):
                self.drop_phase = "SETTLING"
                self.phase_deadline = self.sim_time + 0.4
                if self._grip_stall_hit:
                    self.log_uart(f"STM32> STALLGUARD GRIP E={self.e:.2f}MM ({self.grip_ma}MA)")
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
                # Cradled prize slips free naturally under gravity as fingers open.
                self.drop_phase = "RELEASING"
                self._release_active = True
                self.game_mode = "WATCH_WIN"
                self.watch_deadline = self.sim_time + 5.0
                self.te = 0.0
                self.log_uart("STM32> EVENT DROP_PHASE RELEASING")
            elif self.drop_phase == "RELEASING" and abs(self.e - 0.0) < 0.01:
                self._release_active = False
                self.drop_phase = "IDLE"

            # Game mode transitions
            if self.game_mode == "ATTRACT" and self.queue and self.homed and not self.estop:
                self.player = self.queue.popleft()
                self.turn_deadline = self.sim_time + self.turn_seconds
                self.tx, self.td = 180.0, 165.0
                self.game_mode = "PLAY"
                if self.hud_mode != "MENU":
                    self.hud_mode = "PLAY"
                self.emit_sfx("COIN")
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

            lcd_sig = (
                self.hud_mode,
                self.game_mode,
                self.menu_idx,
                self.menu_editing,
                int(self.x),
                int(self.d),
                int(self.y),
                len(self.queue),
                self.grip_ma,
                int(self.drop_mm),
                self.buzzer_muted,
            )
            if lcd_sig != self._last_lcd_sig or (self.sim_time - self._last_lcd_render_t) >= 0.05:
                self._last_lcd_sig = lcd_sig
                self._last_lcd_render_t = self.sim_time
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

    def sim_state_dict(self) -> dict:
        """Compact high-frequency state snapshot for the 3D WebGL2 simulator."""
        with self.lock:
            tleft = max(0, int(math.ceil(self.turn_deadline - self.sim_time))) if self.game_mode == "PLAY" else 0
            return {
                "boot_id": self.boot_id,
                "sim_time": round(self.sim_time, 4),
                "x": round(self.x, 3),
                "d": round(self.d, 3),
                "y": round(self.y, 3),
                "e": round(self.e, 3),
                "vx": round(self._prev_vx, 2),
                "vd": round(self._prev_vd, 2),
                "vy": round(self._prev_y_vel, 2),
                "ve": round(self._prev_e_vel, 2),
                "swing_x": round(self.swing_x, 3),
                "swing_d": round(self.swing_d, 3),
                "spool_rad": round(self.spool_rad, 4),
                "pulley_x_rad": round(self.pulley_x_rad, 4),
                "pulley_d_rad": round(self.pulley_d_rad, 4),
                "wheel_x_rad": round(self.wheel_x_rad, 4),
                "wheel_d_rad": round(self.wheel_d_rad, 4),
                "screw_rad": round(self.screw_rad, 4),
                "paddle_deg": round(self.paddle_deg, 2),
                "mode": self.game_mode,
                "hud_mode": self.hud_mode,
                "phase": self.drop_phase,
                "player": self.player,
                "last_winner": self.last_winner,
                "time_left": tleft,
                "turn_seconds": self.turn_seconds,
                "queue": list(self.queue),
                "wins": self.wins,
                "plays": self.plays,
                "homed": self.homed,
                "can_drop": self.can_drop(),
                "win_armed": self.win_armed,
                "stop_x": self.x <= 0.1,
                "stop_y": self.y <= 0.1,
                "stop_z": self.d <= 0.1,
                "grip_ma": self.grip_ma,
                "drop_mm": self.drop_mm,
                "muted": self.buzzer_muted,
                "rgb_color": self.rgb_color,
                "sfx_seq": self.sfx_seq,
                "sfx_name": self.last_sfx,
                "lcd_b64": self._get_cached_lcd_b64(),
                "uart_tail": list(self.uart_log)[-12:],
                "vkb": {
                    "enabled": self.vkb_enabled,
                    "connected": len(self.vkb_devices) > 0,
                    "native": self.vkb_native,
                    "devices": list(self.vkb_devices),
                    "x": round(self.vkb_x, 3),
                    "y": round(self.vkb_y, 3),
                    "trigger": self.vkb_trigger,
                    "active": self.sim_time < self.vkb_active_until,
                },
                "prizes": [
                    {
                        "id": p.pid,
                        "x": round(p.x, 2),
                        "d": round(p.d, 2),
                        "z": round(p.z if p.z is not None else DECK_TOP_Z + p.radius, 2),
                        "rx": round(p.rx, 3),
                        "ry": round(p.ry, 3),
                        "rz": round(p.rz, 3),
                        "r": p.radius,
                        "color": p.color,
                        "held": p.held,
                        "won": p.won,
                        "falling": p.falling,
                        "kind": p.kind,
                    }
                    for p in self.prizes
                ],
            }

    def winners_csv(self) -> str:
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["timestamp", "winner", "status"])
        for row in self.winners_log:
            w.writerow(row)
        return buf.getvalue()


def _load_sim3d_assets():
    sw_dir = str(_SOFTWARE_DIR)
    if sw_dir not in sys.path:
        sys.path.insert(0, sw_dir)
    import sim3d_assets
    return sim3d_assets


class _SimHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def _make_handler(machine: NecroClawMachine):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        disable_nagle_algorithm = True
        wbufsize = -1

        def log_message(self, format, *args):  # quiet logs
            pass

        def _safe_write(self, data: bytes):
            try:
                if data:
                    self.wfile.write(data)
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                self.close_connection = True

        def _cors(self):
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-API-Key, Authorization")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

        def _send_bytes(self, code: int, content_type: str, data: bytes, cache_control: str = "no-store"):
            self.send_response(code)
            self._cors()
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", cache_control)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self._safe_write(data)

        def send_error(self, code, message=None, explain=None):
            self._json(code, {"ok": False, "error": message or str(code)})

        def _json(self, code: int, obj: dict, cache_control: str = "no-store"):
            data = json.dumps(obj).encode("utf-8")
            self._send_bytes(code, "application/json", data, cache_control=cache_control)

        def _is_localhost(self) -> bool:
            host = self.client_address[0] if self.client_address else ""
            return host in ("127.0.0.1", "::1", "::ffff:127.0.0.1")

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

        def _handle_sim_input(self, body: dict) -> None:
            action = str(body.get("action", "")).strip().lower()
            if action == "enc_turn":
                raw_delta = body.get("delta", body.get("steps", 1))
                try:
                    delta = int(raw_delta)
                except (TypeError, ValueError):
                    self._json(400, {"ok": False, "error": "bad_delta"})
                    return
                delta = max(-10, min(10, delta))
                machine.encoder_turn(delta)
            elif action == "enc_click":
                machine.encoder_click()
            elif action == "win_switch":
                machine.trigger_win_switch()
            elif action == "respawn":
                machine.respawn_prizes()
            elif action == "power_cycle":
                machine.power_cycle()
            elif action == "queue_join":
                ok, pos = machine.join_queue(str(body.get("user", "viewer")))
                self._json(200 if ok else 409, {"ok": ok, "action": action, "position": pos})
                return
            elif action == "jog_vel":
                try:
                    vx = float(body.get("vx", 0.0))
                    vd = float(body.get("vd", 0.0))
                    auto_start = bool(body.get("auto_start", True))
                except (TypeError, ValueError):
                    self._json(400, {"ok": False, "error": "bad_jog_vel"})
                    return
                machine.set_jog_velocity(vx, vd, auto_start=auto_start)
            elif action in ("move", "jog"):
                ok, err = machine.move_active("operator", str(body.get("dir", "")))
                self._json(200 if ok else 409, {"ok": ok, "action": action, "error": None if ok else err})
                return
            elif action == "drop":
                if body.get("auto_start") and machine.game_mode in ("ATTRACT", "WIN", "MISS"):
                    ok, result = machine.trigger_primary_action("keyboard")
                    self._json(
                        200 if ok else 409,
                        {
                            "ok": ok,
                            "action": action,
                            "result": result,
                            "mode": machine.game_mode,
                            "hud_mode": machine.hud_mode,
                            "sfx_seq": machine.sfx_seq,
                        },
                    )
                    return
                ok, err = machine.drop_active("operator")
                self._json(200 if ok else 409, {"ok": ok, "action": action, "error": None if ok else err})
                return
            elif action == "home":
                machine.home_all()
            elif action == "estop":
                machine.emergency_stop()
            elif action == "mute":
                with machine.lock:
                    if "muted" in body:
                        machine.buzzer_muted = bool(body["muted"])
                    else:
                        machine.buzzer_muted = not machine.buzzer_muted
            elif action in ("trigger", "start_or_drop"):
                ok, result = machine.trigger_primary_action("gamepad")
                self._json(
                    200 if ok else 409,
                    {
                        "ok": ok,
                        "action": action,
                        "result": result,
                        "mode": machine.game_mode,
                        "hud_mode": machine.hud_mode,
                        "sfx_seq": machine.sfx_seq,
                    },
                )
                return
            elif action == "stick":
                with machine.lock:
                    if machine.vkb_native:
                        self._json(200, {"ok": True, "action": action, "ignored": "native_active"})
                        return
                    raw_x = body.get("x", 0.0)
                    raw_y = body.get("y", 0.0)
                    raw_dt = body.get("dt", 0.045)
                try:
                    machine.apply_analog_stick(float(raw_x), float(raw_y), float(raw_dt))
                except (TypeError, ValueError):
                    self._json(400, {"ok": False, "error": "bad_stick_values"})
                    return
            elif action == "vkb_toggle":
                with machine.lock:
                    if "enabled" in body:
                        machine.vkb_enabled = bool(body["enabled"])
                    else:
                        machine.vkb_enabled = not machine.vkb_enabled
                    machine._trigger_prev = False
                    machine.vkb_trigger = False
                    machine.vkb_x = 0.0
                    machine.vkb_y = 0.0
                self._json(200, {"ok": True, "action": action, "enabled": machine.vkb_enabled})
                return
            else:
                self._json(400, {"ok": False, "error": "unknown_action"})
                return
            self._json(
                200,
                {
                    "ok": True,
                    "action": action,
                    "mode": machine.game_mode,
                    "hud_mode": machine.hud_mode,
                    "sfx_seq": machine.sfx_seq,
                    "muted": machine.buzzer_muted,
                },
            )

        def do_OPTIONS(self):
            self.send_response(204)
            self._cors()
            self.send_header("Content-Length", "0")
            self.end_headers()
            try:
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                self.close_connection = True

        def do_GET(self):
            parsed = urlparse(self.path)
            raw_path = parsed.path
            decoded_path = unquote(raw_path)

            if raw_path == "/api/v1/status":
                self._json(200, machine.status_dict())
            elif raw_path == "/api/v1/sim_state":
                qs = parse_qs(parsed.query)
                vis = qs.get("visible", [None])[0]
                if vis is not None:
                    with machine.lock:
                        if vis in ("1", "true", "yes"):
                            machine._client_visible_until = machine.sim_time + 1.2
                        elif vis in ("0", "false", "no"):
                            machine._client_visible_until = 0.0
                self._json(200, machine.sim_state_dict(), cache_control="no-store")
            elif raw_path == "/api/v1/sim_manifest":
                try:
                    assets = _load_sim3d_assets()
                    self._json(200, assets.get_manifest_dict(), cache_control="no-cache")
                except Exception as exc:
                    self._json(500, {"ok": False, "error": f"manifest_unavailable: {exc}"})
            elif raw_path.startswith("/api/v1/stl/"):
                raw_part = raw_path[len("/api/v1/stl/"):]
                dec_part = decoded_path[len("/api/v1/stl/"):]
                if (
                    not raw_part
                    or raw_part != dec_part
                    or ".." in dec_part
                    or "/" in dec_part
                    or "\\" in dec_part
                    or "\x00" in dec_part
                ):
                    self._json(404, {"ok": False, "error": "invalid_stl_name"})
                    return
                norm_part = dec_part if dec_part.endswith(".stl") else f"{dec_part}.stl"
                if not _STL_NAME_RE.match(norm_part):
                    self._json(404, {"ok": False, "error": "invalid_stl_name"})
                    return
                try:
                    assets = _load_sim3d_assets()
                    stl_bytes = assets.get_stl_bytes(norm_part)
                    self._send_bytes(200, "application/octet-stream", stl_bytes, cache_control="public, max-age=3600")
                except (FileNotFoundError, KeyError, ValueError):
                    self._json(404, {"ok": False, "error": "stl_not_found"})
                except Exception as exc:
                    self._json(500, {"ok": False, "error": f"stl_error: {exc}"})
            elif raw_path == "/sim3d":
                html_path = WEB3D_DIR / "sim3d.html"
                if not html_path.is_file():
                    self._json(404, {"ok": False, "error": "sim3d_not_found"})
                    return
                self._send_bytes(200, "text/html; charset=utf-8", html_path.read_bytes(), cache_control="no-cache")
            elif raw_path.startswith("/web3d/"):
                raw_name = raw_path[len("/web3d/"):]
                dec_name = decoded_path[len("/web3d/"):]
                if (
                    not raw_name
                    or raw_name != dec_name
                    or ".." in dec_name
                    or "/" in dec_name
                    or "\\" in dec_name
                    or "\x00" in dec_name
                    or not _WEB3D_NAME_RE.match(dec_name)
                ):
                    self._json(404, {"ok": False, "error": "invalid_asset_name"})
                    return
                ext = Path(dec_name).suffix.lower()
                mime = _WEB3D_MIME.get(ext)
                if not mime:
                    self._json(404, {"ok": False, "error": "unsupported_extension"})
                    return
                base_dir = WEB3D_DIR.resolve()
                target = (base_dir / dec_name).resolve()
                if target.parent != base_dir or not target.is_file():
                    self._json(404, {"ok": False, "error": "asset_not_found"})
                    return
                self._send_bytes(200, mime, target.read_bytes(), cache_control="no-cache")
            elif raw_path == "/api/v1/winners":
                data = machine.winners_csv().encode("utf-8")
                self._send_bytes(200, "text/csv", data)
            elif raw_path in ("/", "/overlay"):
                html = (
                    f"<html><body style='background:#0d1110;color:#39ff6a;font-family:monospace;padding:24px'>"
                    f"<h2>NecroClaw Simulator ({raw_path})</h2>"
                    f"<p>3D WebGL Simulator: <a style='color:#fff' href='/sim3d'>/sim3d</a></p>"
                    f"<p>Status JSON: <a style='color:#fff' href='/api/v1/status'>/api/v1/status</a></p></body></html>"
                ).encode("utf-8")
                self._send_bytes(200, "text/html; charset=utf-8", html)
            else:
                self._json(404, {"ok": False, "error": "not_found"})

        def do_POST(self):
            # Drain request body first so Windows TCP does not RST on 401
            body = self._body()
            path = urlparse(self.path).path
            if path == "/api/v1/sim_input":
                if not self._is_localhost() and not self._auth_ok():
                    return
                self._handle_sim_input(body)
                return
            if not self._auth_ok():
                return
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
    srv = _SimHTTPServer((host, port), _make_handler(machine))
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv
