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
import ctypes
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
Y_MAX_MM = 220.0
E_MAX_MM = 8.8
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
LEADSCREW_LEAD_MM = 2.0
SWING_CLAMP_DEG = 18.0
PADDLE_MAX_DEG = 38.0
CLAW_HOLD_DROP_MM = 98.0
HOIST_LOWER_SPEED_MM_S = 68.0
HOIST_LIFT_SPEED_MM_S = 58.0
BELT_SLACK_STOP_MM = 14.0
CLAW_MASS_REL = 4.2
PRIZE_RESTITUTION = 0.24
CHUTE_RAMP_D_MIN = 12.0
CHUTE_RAMP_D_MAX = 125.0
CHUTE_RAMP_Z_MIN = 24.0
CHUTE_RAMP_Z_MAX = 96.0
CHUTE_PADDLE_TRIGGER_D = 28.0
# Real acrylic enclosure inner walls (mm, CAD world Z-up)
PLAYFIELD_X_MIN_WORLD = 10.5
PLAYFIELD_X_MAX_WORLD = 419.5
PLAYFIELD_D_MIN_WORLD = 5.5
PLAYFIELD_D_MAX_WORLD = 421.5
_UPRIGHTS_XY_WORLD = (
    (10.0, 30.0, 5.0, 45.0),
    (10.0, 30.0, 385.0, 425.0),
    (400.0, 420.0, 5.0, 45.0),
    (400.0, 420.0, 385.0, 425.0),
)
HERO_PRIZE_KINDS = (
    "gachapon",
    "chrome_skull",
    "silk_spool",
    "zombie_duck",
    "mystery_cube",
    "trophy",
    "plush_octopus",
    "maker_loot_box",
)

# Exact 4-bar claw linkage & 5 slender STL-accurate finger capsules (from cad/claw-machine.step & claw-finger.stl)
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
CLAW_CAGE_FLOOR_LOCAL = (0.0, 0.0, -124.0)
CLAW_CAGE_FLOOR_RADIUS = 20.0
CLAW_FINGER_CAP_RADIUS = 3.5
# 5 slender STL-accurate capsules per finger matched to claw-finger.stl
CLAW_FINGER_SEGMENTS = (
    ((0.0, 14.5, -6.0), (0.0, 24.5, -22.0), 3.6),
    ((0.0, 24.5, -22.0), (0.0, 30.2, -38.0), 3.5),
    ((0.0, 30.2, -38.0), (0.0, 29.8, -54.0), 3.4),
    ((0.0, 29.8, -54.0), (0.0, 25.4, -67.0), 3.2),
    ((0.0, 25.4, -67.0), (0.0, 21.2, -76.2), 2.6),
)
PRIZE_MU_BY_KIND = {
    "plush_octopus": 0.84,
    "zombie_duck": 0.80,
    "mystery_cube": 0.76,
    "maker_loot_box": 0.75,
    "silk_spool": 0.74,
    "trophy": 0.65,
    "gachapon": 0.62,
    "chrome_skull": 0.52,
}
# Compound local multi-sphere 3D colliders per prize kind: (lx, ly, lz, r_frac) scaled by prize.radius
# Matched to hardware_twin.js hero prize meshes with balanced upright bases
PRIZE_SHAPES_BY_KIND: dict[str, dict] = {
    "gachapon": {
        "mass": 0.88,
        "mu": 0.62,
        "spheres": (
            (0.0, 0.0, 0.0, 1.00),
        ),
    },
    "chrome_skull": {
        "mass": 1.28,
        "mu": 0.52,
        "spheres": (
            (0.0, 0.00, 0.16, 0.82),
            (0.0, -0.18, -0.38, 0.62),
            (0.0, 0.22, -0.34, 0.58),
            (-0.34, -0.12, -0.14, 0.50),
            (0.34, -0.12, -0.14, 0.50),
        ),
    },
    "silk_spool": {
        "mass": 1.06,
        "mu": 0.74,
        "spheres": (
            (0.0, 0.0, 0.0, 0.86),
            (0.48, 0.0, 0.28, 0.46),
            (-0.48, 0.0, 0.28, 0.46),
            (0.0, 0.48, 0.28, 0.46),
            (0.0, -0.48, 0.28, 0.46),
            (0.48, 0.0, -0.28, 0.46),
            (-0.48, 0.0, -0.28, 0.46),
            (0.0, 0.48, -0.28, 0.46),
            (0.0, -0.48, -0.28, 0.46),
        ),
    },
    "zombie_duck": {
        "mass": 0.90,
        "mu": 0.80,
        "spheres": (
            (0.0, 0.00, -0.14, 0.88),
            (0.0, 0.42, -0.20, 0.56),
            (-0.46, 0.02, -0.14, 0.46),
            (0.46, 0.02, -0.14, 0.46),
            (0.0, -0.22, 0.44, 0.54),
        ),
    },
    "mystery_cube": {
        "mass": 1.16,
        "mu": 0.76,
        "spheres": (
            (0.0, 0.0, 0.0, 0.74),
            (0.32, 0.32, 0.32, 0.39),
            (0.32, 0.32, -0.32, 0.39),
            (0.32, -0.32, 0.32, 0.39),
            (0.32, -0.32, -0.32, 0.39),
            (-0.32, 0.32, 0.32, 0.39),
            (-0.32, 0.32, -0.32, 0.39),
            (-0.32, -0.32, 0.32, 0.39),
            (-0.32, -0.32, -0.32, 0.39),
        ),
    },
    "trophy": {
        "mass": 1.18,
        "mu": 0.68,
        "spheres": (
            (0.24, 0.24, -0.54, 0.46),
            (0.24, -0.24, -0.54, 0.46),
            (-0.24, 0.24, -0.54, 0.46),
            (-0.24, -0.24, -0.54, 0.46),
            (0.0, 0.0, -0.04, 0.74),
            (0.0, 0.0, 0.34, 0.70),
        ),
    },
    "plush_octopus": {
        "mass": 0.86,
        "mu": 0.84,
        "spheres": (
            (0.0, 0.0, 0.20, 0.78),
            (0.54, 0.0, -0.44, 0.42),
            (0.27, 0.47, -0.44, 0.42),
            (-0.27, 0.47, -0.44, 0.42),
            (-0.54, 0.0, -0.44, 0.42),
            (-0.27, -0.47, -0.44, 0.42),
            (0.27, -0.47, -0.44, 0.42),
        ),
    },
    "maker_loot_box": {
        "mass": 1.12,
        "mu": 0.78,
        "spheres": (
            (0.0, 0.0, 0.0, 0.78),
            (0.35, 0.32, 0.32, 0.40),
            (0.35, 0.32, -0.32, 0.40),
            (0.35, -0.32, 0.32, 0.40),
            (0.35, -0.32, -0.32, 0.40),
            (-0.35, 0.32, 0.32, 0.40),
            (-0.35, 0.32, -0.32, 0.40),
            (-0.35, -0.32, 0.32, 0.40),
            (-0.35, -0.32, -0.32, 0.40),
        ),
    },
}
PRIZE_BOUND_FRAC_BY_KIND: dict[str, float] = {
    k: max(math.sqrt(lx * lx + ly * ly + lz * lz) + rf for lx, ly, lz, rf in spec["spheres"])
    for k, spec in PRIZE_SHAPES_BY_KIND.items()
}
_PRIZE_KIND_TO_IDX: dict[str, int] = {k: i for i, k in enumerate(HERO_PRIZE_KINDS)}


def _euler_xyz_matrix(rx: float, ry: float, rz: float) -> tuple[float, float, float, float, float, float, float, float, float]:
    """Intrinsic uppercase 'XYZ' Euler rotation matrix R = Rx(rx) * Ry(ry) * Rz(rz)."""
    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)
    return (
        cy * cz,
        -cy * sz,
        sy,
        sx * sy * cz + cx * sz,
        -sx * sy * sz + cx * cz,
        -sx * cy,
        -cx * sy * cz + sx * sz,
        cx * sy * sz + sx * cz,
        cx * cy,
    )


def get_prize_shape_spec(kind: str) -> dict:
    return PRIZE_SHAPES_BY_KIND.get(kind, PRIZE_SHAPES_BY_KIND["gachapon"])


def _prize_world_spheres(pr: "Prize") -> list[tuple[float, float, float, float, float, float, float]]:
    """Return [(sx, sy, sz, sr, ox_w, oy_w, oz_w), ...] in CAD world mm for a compound prize."""
    spec = get_prize_shape_spec(pr.kind)
    spheres = spec["spheres"]
    wx = CLAW_OFFSET_X + pr.x
    wd = CLAW_OFFSET_D + pr.d
    wz = pr.z if pr.z is not None else (DECK_TOP_Z + pr.radius)
    r = pr.radius
    if len(spheres) == 1 and spheres[0][0] == 0.0 and spheres[0][1] == 0.0 and spheres[0][2] == 0.0:
        return [(wx, wd, wz, r * spheres[0][3], 0.0, 0.0, 0.0)]
    r00, r01, r02, r10, r11, r12, r20, r21, r22 = _euler_xyz_matrix(pr.rx, pr.ry, pr.rz)
    out: list[tuple[float, float, float, float, float, float, float]] = []
    for lx_f, ly_f, lz_f, rf in spheres:
        lx, ly, lz = lx_f * r, ly_f * r, lz_f * r
        ox_w = r00 * lx + r01 * ly + r02 * lz
        oy_w = r10 * lx + r11 * ly + r12 * lz
        oz_w = r20 * lx + r21 * ly + r22 * lz
        out.append((wx + ox_w, wd + oy_w, wz + oz_w, rf * r, ox_w, oy_w, oz_w))
    return out


def _prize_min_local_z(kind: str, radius: float, rx: float = 0.0, ry: float = 0.0, rz: float = 0.0) -> float:
    """Return lowest local Z extent (negative mm) of a compound prize at orientation (rx, ry, rz)."""
    spec = get_prize_shape_spec(kind)
    r00, r01, r02, r10, r11, r12, r20, r21, r22 = _euler_xyz_matrix(rx, ry, rz)
    min_z = 0.0
    for lx_f, ly_f, lz_f, rf in spec["spheres"]:
        oz_w = (r20 * lx_f + r21 * ly_f + r22 * lz_f) * radius
        low = oz_w - rf * radius
        if low < min_z:
            min_z = low
    return min_z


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
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}
_TEXTURE_EXTS = frozenset({".jpg", ".jpeg", ".png", ".webp"})
_STL_NAME_RE = re.compile(r"^[a-z0-9_-]+\.stl$")
_TOY_STL_NAME_RE = re.compile(r"^toy-[a-z0-9_-]+\.stl$")


# --- Compiled Zero-Dependency Rust 240 Hz Physics DLL Bridge (auto-fallback to Python) ---
_NATIVE_MAX_SPHERES = 12
_NATIVE_MAX_CAPS = 15
_GRIP_STAGE_TO_ID = {"IDLE": 0, "PEAK": 1, "HOLD": 2, "OPEN": 3}


class _CShapeSpec(ctypes.Structure):
    _fields_ = [
        ("mass", ctypes.c_double),
        ("mu", ctypes.c_double),
        ("bound_frac", ctypes.c_double),
        ("n_spheres", ctypes.c_uint32),
        ("_pad", ctypes.c_uint32),
        ("spheres", (ctypes.c_double * 4) * _NATIVE_MAX_SPHERES),
    ]


class _CPrizeState(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_double),
        ("d", ctypes.c_double),
        ("z", ctypes.c_double),
        ("vx", ctypes.c_double),
        ("vd", ctypes.c_double),
        ("vz", ctypes.c_double),
        ("rx", ctypes.c_double),
        ("ry", ctypes.c_double),
        ("rz", ctypes.c_double),
        ("wrx", ctypes.c_double),
        ("wry", ctypes.c_double),
        ("wrz", ctypes.c_double),
        ("radius", ctypes.c_double),
        ("finger_last_t", ctypes.c_double * 3),
        ("peak_r_off", ctypes.c_double),
        ("first_touch_off", ctypes.c_double),
        ("shape_idx", ctypes.c_uint32),
        ("peak_fingers", ctypes.c_uint32),
        ("held", ctypes.c_uint8),
        ("won", ctypes.c_uint8),
        ("falling", ctypes.c_uint8),
        ("_pad", ctypes.c_uint8),
    ]


class _CClawSubstepInput(ctypes.Structure):
    _fields_ = [
        ("ox", ctypes.c_double),
        ("od", ctypes.c_double),
        ("oz", ctypes.c_double),
        ("claw_vx", ctypes.c_double),
        ("claw_vd", ctypes.c_double),
        ("claw_vy", ctypes.c_double),
        ("claw_ve", ctypes.c_double),
        ("swing_x", ctypes.c_double),
        ("swing_d", ctypes.c_double),
        ("swing_vx", ctypes.c_double),
        ("swing_vd", ctypes.c_double),
        ("hub_w", ctypes.c_double * 3),
        ("caps_a", (ctypes.c_double * 3) * _NATIVE_MAX_CAPS),
        ("caps_b", (ctypes.c_double * 3) * _NATIVE_MAX_CAPS),
        ("caps_r", ctypes.c_double * _NATIVE_MAX_CAPS),
        ("caps_fi", ctypes.c_uint32 * _NATIVE_MAX_CAPS),
        ("n_caps", ctypes.c_uint32),
        ("interact_claw", ctypes.c_uint32),
        ("grip_stage", ctypes.c_uint32),
        ("drop_phase_hold_ok", ctypes.c_uint32),
        ("arcade_hold_drop", ctypes.c_uint32),
        ("settle_mode", ctypes.c_uint32),
        ("grip_ma", ctypes.c_double),
        ("e_pos", ctypes.c_double),
        ("sim_time", ctypes.c_double),
        ("sub_dt", ctypes.c_double),
        ("filt_pinch_in", ctypes.c_double),
        ("paddle_vel_in", ctypes.c_double),
        ("paddle_target_until_in", ctypes.c_double),
        ("n_substeps", ctypes.c_uint32),
        ("_pad", ctypes.c_uint32),
    ]


class _CSubstepOutput(ctypes.Structure):
    _fields_ = [
        ("upward_claw_force", ctypes.c_double),
        ("max_pinch_force", ctypes.c_double),
        ("hold_backdrive_rate", ctypes.c_double),
        ("claw_tau_x", ctypes.c_double),
        ("claw_tau_y", ctypes.c_double),
        ("filt_pinch_out", ctypes.c_double),
        ("paddle_vel_out", ctypes.c_double),
        ("paddle_target_until_out", ctypes.c_double),
        ("paddle_struck", ctypes.c_uint32),
        ("grip_stalled", ctypes.c_uint32),
    ]


def _build_native_shapes_array():
    arr = (_CShapeSpec * len(HERO_PRIZE_KINDS))()
    for idx, kind in enumerate(HERO_PRIZE_KINDS):
        spec = PRIZE_SHAPES_BY_KIND[kind]
        c_spec = arr[idx]
        c_spec.mass = float(spec["mass"])
        c_spec.mu = float(spec["mu"])
        c_spec.bound_frac = float(PRIZE_BOUND_FRAC_BY_KIND[kind])
        spheres = spec["spheres"]
        c_spec.n_spheres = min(len(spheres), _NATIVE_MAX_SPHERES)
        for si, (lx, ly, lz, rf) in enumerate(spheres[:_NATIVE_MAX_SPHERES]):
            c_spec.spheres[si][0] = lx
            c_spec.spheres[si][1] = ly
            c_spec.spheres[si][2] = lz
            c_spec.spheres[si][3] = rf
    return arr


_NATIVE_SHAPES_ARR = _build_native_shapes_array()
_NATIVE_N_SHAPES = len(HERO_PRIZE_KINDS)


def _load_native_physics_dll():
    repo_root = _SOFTWARE_DIR.parent
    if sys.platform == "win32":
        lib_names = ("necroclaw_physics.dll",)
    elif sys.platform == "darwin":
        lib_names = ("libnecroclaw_physics.dylib",)
    else:
        lib_names = ("libnecroclaw_physics.so",)
    candidates = [
        repo_root / "native_physics" / "target" / "release" / name
        for name in lib_names
    ]
    for path in candidates:
        if not path.is_file():
            continue
        try:
            lib = ctypes.CDLL(str(path))
            lib.necroclaw_physics_version.argtypes = []
            lib.necroclaw_physics_version.restype = ctypes.c_uint32
            if int(lib.necroclaw_physics_version()) != 1:
                continue
            lib.step_pile_and_claw.argtypes = [
                ctypes.POINTER(_CPrizeState),
                ctypes.c_uint32,
                ctypes.POINTER(_CShapeSpec),
                ctypes.c_uint32,
                ctypes.POINTER(_CClawSubstepInput),
                ctypes.POINTER(_CSubstepOutput),
            ]
            lib.step_pile_and_claw.restype = ctypes.c_int32
            lib.relax_pile_overlaps.argtypes = [
                ctypes.POINTER(_CPrizeState),
                ctypes.c_uint32,
                ctypes.POINTER(_CShapeSpec),
                ctypes.c_uint32,
                ctypes.c_uint32,
            ]
            lib.relax_pile_overlaps.restype = ctypes.c_int32
            return lib, str(path)
        except Exception:
            continue
    return None, None


_NATIVE_PHYSICS_LIB, NATIVE_PHYSICS_PATH = _load_native_physics_dll()
NATIVE_PHYSICS_LOADED = _NATIVE_PHYSICS_LIB is not None

# --- Multi-Vendor Flight Stick (VKB + Thrustmaster T.16000M FCS) Constants ---
VKB_VENDOR_ID = 0x231D
THRUSTMASTER_VENDOR_ID = 0x044F
IGNORED_STICK_VENDOR_IDS = frozenset({0xBEEF})  # 3Dconnexion KMJ virtual device
SUPPORTED_STICK_VENDOR_IDS = frozenset({VKB_VENDOR_ID, THRUSTMASTER_VENDOR_ID})
VKB_PID_NAMES = {
    0x0200: "VKB EVO R",
    0x0201: "VKB EVO L",
}
THRUSTMASTER_PID_NAMES = {
    0xB10A: "T.16000M FCS",
}
VKB_DEADZONE = 0.06
VKB_EXPO = 1.25
THROTTLE_SPEED_MIN_PCT = 40
THROTTLE_SPEED_MAX_PCT = 100
SNIPER_SPEED_SCALE = 0.50
MAX_ANALOG_SPEED_MM_S = 180.0
JOG_CONT_SPEED_MM_S = 170.0


class VkbWinmmPoller:
    """Zero-dependency Windows winmm poller for VKB (VID 0x231D) & Thrustmaster (VID 0x044F) sticks.

    Supports Thrustmaster T.16000M FCS (0x044F:0xB10A) + VKB Gladiator EVO (0x231D),
    safe throttle slider speed trim (40%..100%), and Button 2 (50% sniper precision mode),
    while strictly ignoring 3Dconnexion virtual devices (VID 0xBEEF). Falls back to no-op off Windows.
    """

    def __init__(self) -> None:
        self._available = sys.platform == "win32"
        self._winmm = None
        self._joy_caps_cls = None
        self._joy_info_cls = None
        # (slot, vid, label, xmin, xmax, ymin, ymax, slider_axis, smin, smax)
        self._slots: list[tuple[int, int, str, float, float, float, float, str, float, float]] = []
        self._last_scan = -10.0

        if not self._available:
            return
        try:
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
    def _classify_device(vid: int, pid: int) -> Optional[str]:
        """Return display label for supported VKB / Thrustmaster sticks; None for ignored/unknown."""
        if vid in IGNORED_STICK_VENDOR_IDS or vid not in SUPPORTED_STICK_VENDOR_IDS:
            return None
        if vid == VKB_VENDOR_ID:
            return VKB_PID_NAMES.get(pid, f"VKB 0x{pid:04X}")
        if vid == THRUSTMASTER_VENDOR_ID:
            return THRUSTMASTER_PID_NAMES.get(pid, f"Thrustmaster 0x{pid:04X}")
        return None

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

    @staticmethod
    def _shape_throttle_pct(raw: float, mn: float, mx: float) -> int:
        """Map throttle slider (`mn` forward = 100%, `mx` back = 40%) safely into 40..100%."""
        span = mx - mn
        if span <= 1.0:
            return THROTTLE_SPEED_MAX_PCT
        frac = max(0.0, min(1.0, (mx - raw) / span))
        pct = THROTTLE_SPEED_MIN_PCT + frac * (THROTTLE_SPEED_MAX_PCT - THROTTLE_SPEED_MIN_PCT)
        return int(round(max(THROTTLE_SPEED_MIN_PCT, min(THROTTLE_SPEED_MAX_PCT, pct))))

    def _scan_devices(self, now: float) -> None:
        self._last_scan = now
        if not self._available or self._winmm is None:
            return
        found: list[tuple[int, int, str, float, float, float, float, str, float, float]] = []
        try:
            num_devs = int(self._winmm.joyGetNumDevs())
            for slot in range(num_devs):
                caps = self._joy_caps_cls()
                if self._winmm.joyGetDevCapsW(slot, ctypes.byref(caps), ctypes.sizeof(caps)) != 0:
                    continue
                vid = int(caps.wMid)
                pid = int(caps.wPid)
                label = self._classify_device(vid, pid)
                if label is None:
                    continue
                w_caps = int(caps.wCaps)
                slider_axis = ""
                smin = 0.0
                smax = 0.0
                # JOYCAPS_HASZ = 0x01 (T.16000M slider & VKB mini-throttle), JOYCAPS_HASU = 0x08
                if (w_caps & 0x01) and int(caps.wZmax) > int(caps.wZmin):
                    slider_axis = "z"
                    smin, smax = float(caps.wZmin), float(caps.wZmax)
                elif (w_caps & 0x08) and int(caps.wUmax) > int(caps.wUmin):
                    slider_axis = "u"
                    smin, smax = float(caps.wUmin), float(caps.wUmax)
                found.append((
                    slot,
                    vid,
                    label,
                    float(caps.wXmin),
                    float(caps.wXmax),
                    float(caps.wYmin),
                    float(caps.wYmax),
                    slider_axis,
                    smin,
                    smax,
                ))
        except Exception:
            found = []
        self._slots = found

    def poll(self) -> tuple[bool, list[str], float, float, bool, int, bool]:
        """Return `(native_ok, devices, ax, ay, trigger_stage1, speed_pct, sniper)`."""
        if not self._available or self._winmm is None:
            return False, [], 0.0, 0.0, False, THROTTLE_SPEED_MAX_PCT, False
        now = time.monotonic()
        if (now - self._last_scan) >= 2.0:
            self._scan_devices(now)
        if not self._slots:
            return False, [], 0.0, 0.0, False, THROTTLE_SPEED_MAX_PCT, False

        sum_x = 0.0
        sum_y = 0.0
        trig = False
        sniper = False
        speed_pcts: list[int] = []
        names: list[str] = []
        dead_slot = False
        for slot, _vid, label, xmin, xmax, ymin, ymax, slider_axis, smin, smax in self._slots:
            info = self._joy_info_cls()
            info.dwSize = ctypes.sizeof(info)
            info.dwFlags = 0xFF
            if self._winmm.joyGetPosEx(slot, ctypes.byref(info)) != 0:
                dead_slot = True
                continue
            names.append(label)
            sum_x += self._shape_axis(float(info.dwXpos), xmin, xmax)
            sum_y += self._shape_axis(float(info.dwYpos), ymin, ymax)
            btns = int(info.dwButtons)
            # Button 1 (bit 0): Main Trigger Stage 1
            if (btns & 0x1) != 0:
                trig = True
            # Button 2 (bit 1): Precision sniper mode (50% speed while held)
            if (btns & 0x2) != 0:
                sniper = True
            if slider_axis == "z":
                speed_pcts.append(self._shape_throttle_pct(float(info.dwZpos), smin, smax))
            elif slider_axis == "u":
                speed_pcts.append(self._shape_throttle_pct(float(info.dwUpos), smin, smax))

        if dead_slot:
            self._last_scan = -10.0
        ax = max(-1.0, min(1.0, sum_x))
        ay = max(-1.0, min(1.0, sum_y))
        speed_pct = min(speed_pcts) if speed_pcts else THROTTLE_SPEED_MAX_PCT
        return bool(names), names, ax, ay, trig, speed_pct, sniper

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
    radius: float = 18.4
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
    _finger_last_t: list = field(default_factory=lambda: [-10.0, -10.0, -10.0], repr=False)
    _peak_fingers: int = field(default=0, repr=False)
    _peak_r_off: float = field(default=0.0, repr=False)
    _first_touch_off: float = field(default=-1.0, repr=False)

    def __post_init__(self) -> None:
        if self.z is None:
            min_lz = _prize_min_local_z(self.kind, self.radius, self.rx, self.ry, self.rz)
            self.z = DECK_TOP_Z - min_lz


MENU_ITEMS = [
    "EXIT MENU",
    "HOME ALL AXES",
    "RUN TEST DROP",
    "JOG X (MM)",
    "JOG DEPTH (MM)",
    "JOG HOIST (MM)",
    "GRIP CURRENT",
    "DROP DEPTH",
    "GRIP MODE",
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
    drop_mm: float = 216.0
    grip_ma: int = 450
    step_mm: float = 20.0
    turn_seconds: int = 45
    buzzer_muted: bool = False
    arcade_hold_drop: bool = True

    # Physical claw vertical state (decoupled from hoist spool payout `self.y`)
    claw_y: float = 0.0
    _claw_vy: float = 0.0
    belt_slack_mm: float = 0.0
    y_lift_start: float = 0.0
    grip_stage: str = "IDLE"  # IDLE, PEAK, HOLD, OPEN
    _arcade_hold_logged: bool = False
    _filt_pinch: float = 0.0
    _stall_accum: float = 0.0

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

    # Multi-vendor flight stick (VKB + Thrustmaster T.16000M FCS) state
    vkb_enabled: bool = True
    _client_visible_until: float = 0.0
    _trigger_prev: bool = False
    _trigger_drop_lockout_until: float = 0.0
    vkb_devices: list = field(default_factory=list)
    vkb_x: float = 0.0
    vkb_y: float = 0.0
    vkb_trigger: bool = False
    vkb_speed_pct: int = THROTTLE_SPEED_MAX_PCT
    vkb_sniper: bool = False
    vkb_active_until: float = 0.0
    vkb_native: bool = False
    _vkb_poller: VkbWinmmPoller = field(default_factory=VkbWinmmPoller, repr=False)

    # Reusable native Rust physics ctypes buffers (zero per-step allocations)
    _native_buf: object = field(default=None, repr=False)
    _native_cap: int = field(default=0, repr=False)
    _native_claw_in: _CClawSubstepInput = field(default_factory=_CClawSubstepInput, repr=False)
    _native_out: _CSubstepOutput = field(default_factory=_CSubstepOutput, repr=False)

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
        palette = [
            "#ff5b6e", "#39ff6a", "#5ec2ff", "#ffcf4a", "#c97aff",
            "#ff8a3d", "#ff66c4", "#2ee6c5", "#ffe066", "#7aa2ff",
        ]
        with self.lock:
            self.prizes = []
            pid = 1
            n_kinds = len(HERO_PRIZE_KINDS)
            # Build a balanced kind order covering all 8 toy kinds evenly across 75 toys
            kind_bag: list[str] = [HERO_PRIZE_KINDS[i % n_kinds] for i in range(75)]
            self.rng.shuffle(kind_bag)

            def _add_toy(
                wx: float,
                wd: float,
                wz: Optional[float],
                jitter_xy: float,
                falling: bool,
                tilt: float,
                r_min: float = 16.1,
                r_max: float = 23.6,
            ) -> None:
                nonlocal pid
                kind = kind_bag[(pid - 1) % len(kind_bag)]
                radius = round(self.rng.uniform(r_min, r_max), 1)
                jwx = wx + self.rng.uniform(-jitter_xy, jitter_xy)
                jwd = wd + self.rng.uniform(-jitter_xy, jitter_xy)
                # Keep inside acrylic glass walls & outside chute exterior
                jwx = min(max(jwx, PLAYFIELD_X_MIN_WORLD + radius + 0.8), PLAYFIELD_X_MAX_WORLD - radius - 0.8)
                jwd = min(max(jwd, PLAYFIELD_D_MIN_WORLD + radius + 0.8), PLAYFIELD_D_MAX_WORLD - radius - 0.8)
                if jwx < (CHUTE_WORLD_X[1] + radius + 1.5) and jwd < (CHUTE_WORLD_Y[1] + radius + 1.5):
                    if (CHUTE_WORLD_X[1] + radius + 1.5) - jwx <= (CHUTE_WORLD_Y[1] + radius + 1.5) - jwd:
                        jwx = CHUTE_WORLD_X[1] + radius + 1.5
                    else:
                        jwd = CHUTE_WORLD_Y[1] + radius + 1.5
                rx_i = self.rng.uniform(-tilt, tilt)
                ry_i = self.rng.uniform(-tilt, tilt)
                rz_i = self.rng.uniform(-math.pi, math.pi)
                px = jwx - CLAW_OFFSET_X
                pd = jwd - CLAW_OFFSET_D
                pz = wz if wz is not None else (
                    self._surface_z_at_world(jwx, jwd) - _prize_min_local_z(kind, radius, rx_i, ry_i, rz_i)
                )
                self.prizes.append(
                    Prize(
                        pid=pid,
                        x=px,
                        d=pd,
                        radius=radius,
                        color=palette[(pid - 1) % len(palette)],
                        z=pz,
                        vz=0.0,
                        vx=self.rng.uniform(-3.0, 3.0) if falling else 0.0,
                        vd=self.rng.uniform(-3.0, 3.0) if falling else 0.0,
                        rx=rx_i,
                        ry=ry_i,
                        rz=rz_i,
                        falling=falling,
                        kind=kind,
                    )
                )
                pid += 1

            # Layer 1a (20 toys): wall-to-wall perimeter ring pressing visibly against all 4 glass walls & chute exterior
            wall_ring_pts = (
                # Front glass (D~29) right of chute
                (176.0, 29.0), (226.0, 28.0), (276.0, 28.0), (326.0, 28.0), (373.0, 29.0),
                # Right glass (X~395)
                (395.0, 82.0), (395.0, 142.0), (395.0, 202.0), (395.0, 262.0), (395.0, 322.0),
                # Rear glass (D~396)
                (362.0, 396.0), (294.0, 396.0), (226.0, 396.0), (158.0, 396.0), (90.0, 396.0),
                # Left glass (X~34) behind chute
                (34.0, 344.0), (34.0, 280.0), (34.0, 218.0), (34.0, 156.0),
                # Chute right exterior seam (X~174, D~88)
                (174.0, 88.0),
            )
            for wx_p, wd_p in wall_ring_pts:
                _add_toy(wx_p, wd_p, None, 2.0, False, 0.08, 19.0, 23.6)

            # Layer 1b (25 toys): +15% scaled equilateral hex bed (p_hex=45.6 mm, dy=39.5 mm) forming tight pockets
            p_hex = 45.6
            dy_hex = p_hex * 0.8660254
            x0, d0 = 152.0, 166.0
            for row in range(4):
                x_off = (0.5 * p_hex) if (row % 2 == 1) else 0.0
                for col in range(5):
                    _add_toy(x0 + col * p_hex + x_off, d0 + row * dy_hex, None, 0.8, False, 0.06, 21.0, 23.6)
            # 5 floor fillers: 3 front-right pocket + 2 behind-chute pocket (eliminating bare deck patches)
            floor_fillers = (
                (226.0, 92.0), (282.0, 92.0), (338.0, 92.0),
                (88.0, 198.0), (88.0, 286.0),
            )
            for wx_p, wd_p in floor_fillers:
                _add_toy(wx_p, wd_p, None, 1.4, False, 0.06, 19.6, 23.4)

            # Layer 2 (20 toys): exact Layer-1 tripod centroids + wall/chute shoulders (Z ~ 116..126 mm)
            hex_l2: list[tuple[float, float, float]] = []
            for row in range(3):
                x_off = (0.5 * p_hex) if (row % 2 == 0) else 0.0
                for col in range(4):
                    sx = x0 + col * p_hex + x_off
                    sd = d0 + (row + 0.56) * dy_hex
                    hex_l2.append((sx, sd, 122.0))
            # 8 extra Layer-2 shoulder toys spanning front-right, behind-chute & rear pit
            hex_l2.extend([
                (204.0, 58.0, 118.0), (262.0, 58.0, 118.0), (324.0, 58.0, 118.0),
                (118.0, 178.0, 118.0), (118.0, 252.0, 118.0),
                (194.0, 326.0, 120.0), (256.0, 326.0, 120.0), (318.0, 326.0, 120.0),
            ])
            for hwx, hwd, hwz in hex_l2:
                _add_toy(hwx, hwd, hwz, 0.8, True, 0.18, 19.2, 22.8)

            # Pre-settle Layers 1+2 cleanly into locked tripod pockets
            saved_phase = self.drop_phase
            self.drop_phase = "IDLE"
            if _NATIVE_PHYSICS_LIB is not None:
                n_l12 = self._sync_prizes_to_native()
                c_in = self._native_claw_in
                c_in.interact_claw = 0
                c_in.grip_stage = 0
                c_in.drop_phase_hold_ok = 0
                c_in.arcade_hold_drop = 1 if self.arcade_hold_drop else 0
                c_in.settle_mode = 1
                c_in.grip_ma = float(self.grip_ma)
                c_in.e_pos = 0.0
                c_in.sim_time = float(self.sim_time)
                c_in.sub_dt = 1.0 / 240.0
                c_in.filt_pinch_in = 0.0
                c_in.paddle_vel_in = 0.0
                c_in.paddle_target_until_in = -1.0
                c_in.n_substeps = 130
                _NATIVE_PHYSICS_LIB.step_pile_and_claw(
                    self._native_buf,
                    n_l12,
                    _NATIVE_SHAPES_ARR,
                    _NATIVE_N_SHAPES,
                    ctypes.byref(c_in),
                    ctypes.byref(self._native_out),
                )
                self._sync_prizes_from_native(n_l12)

            # Layer 3 (10 toys): exact Layer-2 interior tripod pockets in reachable playable center
            # Seated gently from Z=144..148 so they settle rock-solidly in stable 3-point pockets!
            hex_l3 = (
                (x0 + 1.0 * p_hex, d0 + 1.00 * dy_hex, 144.0),
                (x0 + 2.0 * p_hex, d0 + 1.00 * dy_hex, 146.0),
                (x0 + 3.0 * p_hex, d0 + 1.00 * dy_hex, 144.0),
                (x0 + 1.5 * p_hex, d0 + 1.92 * dy_hex, 146.0),
                (x0 + 2.5 * p_hex, d0 + 1.92 * dy_hex, 148.0),
                (x0 + 3.4 * p_hex, d0 + 1.92 * dy_hex, 144.0),
                (x0 + 1.0 * p_hex, d0 + 2.68 * dy_hex, 144.0),
                (x0 + 2.0 * p_hex, d0 + 2.68 * dy_hex, 146.0),
                (x0 + 3.0 * p_hex, d0 + 2.68 * dy_hex, 144.0),
                (x0 + 2.0 * p_hex, d0 + 3.45 * dy_hex, 142.0),
            )
            for hwx, hwd, hwz in hex_l3:
                _add_toy(hwx, hwd, hwz, 0.6, True, 0.18, 16.1, 20.6)

            if _NATIVE_PHYSICS_LIB is not None:
                n_pr = self._sync_prizes_to_native()
                c_in = self._native_claw_in
                c_in.n_substeps = 130
                _NATIVE_PHYSICS_LIB.step_pile_and_claw(
                    self._native_buf,
                    n_pr,
                    _NATIVE_SHAPES_ARR,
                    _NATIVE_N_SHAPES,
                    ctypes.byref(c_in),
                    ctypes.byref(self._native_out),
                )
                _NATIVE_PHYSICS_LIB.relax_pile_overlaps(
                    self._native_buf,
                    n_pr,
                    _NATIVE_SHAPES_ARR,
                    _NATIVE_N_SHAPES,
                    64,
                )
                self._sync_prizes_from_native(n_pr)
            else:
                settle_dt = 1.0 / 120.0
                for _ in range(90):
                    self._step_prizes_and_claw_contacts(settle_dt, 0.0, 0.0, 0.0, 0.0, False, settle_mode=True)
                for _ in range(16):
                    self._resolve_prize_collisions(0.0, settle_mode=True)
            self.drop_phase = saved_phase
            for pr in self.prizes:
                pr.held = False
                pr.won = False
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
        self._arcade_hold_logged = False
        self._filt_pinch = 0.0
        self._stall_accum = 0.0
        self.y_lift_start = 0.0
        self.grip_stage = "IDLE"
        for pr in self.prizes:
            pr._peak_fingers = 0
            pr._peak_r_off = 0.0
            pr._first_touch_off = -1.0
            pr._finger_last_t = [-10.0, -10.0, -10.0]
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
            self.grip_stage = "IDLE"
            self._arcade_hold_logged = False
            self._filt_pinch = 0.0
            self._stall_accum = 0.0
            self.game_mode = "ATTRACT"
            self.hud_mode = "ATTRACT"
            self.player = ""
            self.x = self.tx = 0.0
            self.d = self.td = 0.0
            self.y = self.ty = 0.0
            self.claw_y = 0.0
            self._claw_vy = 0.0
            self.belt_slack_mm = 0.0
            self.y_lift_start = 0.0
            self.e = self.te = 0.0
            self.swing_x = 0.0
            self.swing_d = 0.0
            self._swing_vx = 0.0
            self._swing_vd = 0.0
            self._prev_vx = 0.0
            self._prev_vd = 0.0
            self._prev_y_vel = 0.0
            self._prev_e_vel = 0.0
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
            self.grip_stage = "IDLE"
            self._claw_vy = 0.0
            self.belt_slack_mm = max(0.0, self.y - self.claw_y)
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

    def apply_analog_stick(
        self,
        ax: float,
        ay: float,
        dt: float,
        speed_pct: Optional[int] = None,
        sniper: Optional[bool] = None,
    ) -> None:
        """Apply proportional 60 Hz analog gantry deflection (-1..+1, USB HID Y inverted)."""
        ax = max(-1.0, min(1.0, float(ax)))
        ay = max(-1.0, min(1.0, float(ay)))
        safe_dt = max(0.0, min(float(dt), 0.1))
        with self.lock:
            self.vkb_x = ax
            self.vkb_y = ay
            if speed_pct is not None:
                self.vkb_speed_pct = int(max(THROTTLE_SPEED_MIN_PCT, min(THROTTLE_SPEED_MAX_PCT, int(speed_pct))))
            if sniper is not None:
                self.vkb_sniper = bool(sniper)
            if abs(ax) > 0.001 or abs(ay) > 0.001:
                self.vkb_active_until = self.sim_time + 2.5
                if self.game_mode == "PLAY" and self.drop_phase == "IDLE" and self.y <= 2.0:
                    speed_mult = (self.vkb_speed_pct / 100.0) * (SNIPER_SPEED_SCALE if self.vkb_sniper else 1.0)
                    eff_speed = MAX_ANALOG_SPEED_MM_S * speed_mult
                    nx = min(max(self.x + ax * eff_speed * safe_dt, 0.0), X_MAX_MM)
                    nd = min(max(self.d + (-ay) * eff_speed * safe_dt, 0.0), D_MAX_MM)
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
                if self.claw_y > self.y:
                    self.claw_y = self.y
                self.belt_slack_mm = max(0.0, self.y - self.claw_y)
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
                self.arcade_hold_drop = not self.arcade_hold_drop
                self.log_uart(f"ESP32> GRIP MODE={'ARCADE' if self.arcade_hold_drop else 'HONEST'}")
            elif self.menu_idx == 9:
                self.buzzer_muted = not self.buzzer_muted
            elif self.menu_idx == 10:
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
        """Return (hub_world_pos, [(finger_idx, a_world, b_world, radius), ...]) in CAD mm at `self.claw_y`."""
        ox = CLAW_OFFSET_X + self.x
        od = CLAW_OFFSET_D + self.d
        oz = YOKE_HOME_TOP_Z - self.claw_y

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

    def _claw_deck_contact(
        self,
        hub_w: tuple[float, float, float],
        caps: list[tuple[int, tuple[float, float, float], tuple[float, float, float], float]],
    ) -> tuple[float, float, float, float]:
        """Compute (max_pen, deck_up_force, deck_tau_x, deck_tau_y) for 3-finger tips + cage/hub against deck/chute."""
        ox = CLAW_OFFSET_X + self.x
        od = CLAW_OFFSET_D + self.d
        max_pen = 0.0
        deck_up_force = 0.0
        deck_tau_x = 0.0
        deck_tau_y = 0.0

        # Check hub/cage floor
        h_surf = self._surface_z_at_world(hub_w[0], hub_w[1])
        h_pen = (h_surf + CLAW_HUB_RADIUS) - hub_w[2]
        if h_pen > 0.0:
            max_pen = max(max_pen, h_pen)
            fz = 52000.0 * h_pen + max(0.0, self._claw_vy) * 420.0
            deck_up_force += fz
            deck_tau_y += -(hub_w[0] - ox) * fz
            deck_tau_x += (hub_w[1] - od) * fz

        # Check all finger capsule endpoints (5 slender capsules x 3 fingers)
        for _fi, a_pt, b_pt, r_seg in caps:
            for pt in (a_pt, b_pt):
                surf = self._surface_z_at_world(pt[0], pt[1])
                pen = (surf + r_seg) - pt[2]
                if pen > 0.0:
                    if pen > max_pen:
                        max_pen = pen
                    fz = 48000.0 * pen + max(0.0, self._claw_vy) * 380.0
                    deck_up_force += fz
                    deck_tau_y += -(pt[0] - ox) * fz
                    deck_tau_x += (pt[1] - od) * fz

        return max_pen, deck_up_force, deck_tau_x, deck_tau_y

    def _sync_prizes_to_native(self) -> int:
        prizes = self.prizes
        n = len(prizes)
        if n > self._native_cap:
            cap = max(n, 96)
            self._native_buf = (_CPrizeState * cap)()
            self._native_cap = cap
        buf = self._native_buf
        kind_map = _PRIZE_KIND_TO_IDX
        for i, pr in enumerate(prizes):
            c = buf[i]
            c.x = pr.x
            c.d = pr.d
            c.z = pr.z if pr.z is not None else (
                self._surface_z_at(pr.x, pr.d) - _prize_min_local_z(pr.kind, pr.radius, pr.rx, pr.ry, pr.rz)
            )
            c.vx = pr.vx
            c.vd = pr.vd
            c.vz = pr.vz
            c.rx = pr.rx
            c.ry = pr.ry
            c.rz = pr.rz
            c.wrx = pr.wrx
            c.wry = pr.wry
            c.wrz = pr.wrz
            c.radius = pr.radius
            flt = pr._finger_last_t
            c.finger_last_t[0] = flt[0]
            c.finger_last_t[1] = flt[1]
            c.finger_last_t[2] = flt[2]
            c.peak_r_off = pr._peak_r_off
            c.first_touch_off = pr._first_touch_off
            c.shape_idx = kind_map.get(pr.kind, 0)
            c.peak_fingers = pr._peak_fingers
            c.held = 1 if pr.held else 0
            c.won = 1 if pr.won else 0
            c.falling = 1 if pr.falling else 0
        return n

    def _sync_prizes_from_native(self, n: int) -> None:
        buf = self._native_buf
        prizes = self.prizes
        for i in range(n):
            c = buf[i]
            pr = prizes[i]
            pr.x = c.x
            pr.d = c.d
            pr.z = c.z
            pr.vx = c.vx
            pr.vd = c.vd
            pr.vz = c.vz
            pr.rx = c.rx
            pr.ry = c.ry
            pr.rz = c.rz
            pr.wrx = c.wrx
            pr.wry = c.wry
            pr.wrz = c.wrz
            flt = pr._finger_last_t
            flt[0] = c.finger_last_t[0]
            flt[1] = c.finger_last_t[1]
            flt[2] = c.finger_last_t[2]
            pr._peak_r_off = c.peak_r_off
            pr._first_touch_off = c.first_touch_off
            pr._peak_fingers = int(c.peak_fingers)
            pr.held = c.held != 0
            pr.won = c.won != 0
            pr.falling = c.falling != 0

    def _call_native_substep(
        self,
        n_pr: int,
        sub_dt: float,
        claw_vx: float,
        claw_vd: float,
        claw_vy: float,
        claw_ve: float,
        interact_claw: bool,
        hub_w: tuple[float, float, float] | None,
        caps: list[tuple[int, tuple[float, float, float], tuple[float, float, float], float]] | None,
    ) -> tuple[bool, float, float, bool, float, float, float]:
        c_in = self._native_claw_in
        c_in.ox = CLAW_OFFSET_X + self.x
        c_in.od = CLAW_OFFSET_D + self.d
        c_in.oz = YOKE_HOME_TOP_Z - self.claw_y
        c_in.claw_vx = claw_vx
        c_in.claw_vd = claw_vd
        c_in.claw_vy = claw_vy
        c_in.claw_ve = claw_ve
        c_in.swing_x = self.swing_x
        c_in.swing_d = self.swing_d
        c_in.swing_vx = self._swing_vx
        c_in.swing_vd = self._swing_vd
        if interact_claw and hub_w is not None and caps is not None:
            c_in.hub_w[0] = hub_w[0]
            c_in.hub_w[1] = hub_w[1]
            c_in.hub_w[2] = hub_w[2]
            n_caps = min(len(caps), _NATIVE_MAX_CAPS)
            c_in.n_caps = n_caps
            for ci in range(n_caps):
                fi, a_pt, b_pt, r_seg = caps[ci]
                c_in.caps_fi[ci] = fi
                c_in.caps_a[ci][0] = a_pt[0]
                c_in.caps_a[ci][1] = a_pt[1]
                c_in.caps_a[ci][2] = a_pt[2]
                c_in.caps_b[ci][0] = b_pt[0]
                c_in.caps_b[ci][1] = b_pt[1]
                c_in.caps_b[ci][2] = b_pt[2]
                c_in.caps_r[ci] = r_seg
            c_in.interact_claw = 1
        else:
            c_in.n_caps = 0
            c_in.interact_claw = 0
        c_in.grip_stage = _GRIP_STAGE_TO_ID.get(self.grip_stage, 0)
        c_in.drop_phase_hold_ok = 1 if self.drop_phase in ("GRIPPING", "SETTLING", "LIFTING", "CARRYING") else 0
        c_in.arcade_hold_drop = 1 if self.arcade_hold_drop else 0
        c_in.settle_mode = 0
        c_in.grip_ma = float(self.grip_ma)
        c_in.e_pos = self.e
        c_in.sim_time = self.sim_time
        c_in.sub_dt = sub_dt
        c_in.filt_pinch_in = self._filt_pinch
        c_in.paddle_vel_in = self._paddle_vel
        c_in.paddle_target_until_in = self._paddle_target_until
        c_in.n_substeps = 1

        c_out = self._native_out
        _NATIVE_PHYSICS_LIB.step_pile_and_claw(
            self._native_buf,
            n_pr,
            _NATIVE_SHAPES_ARR,
            _NATIVE_N_SHAPES,
            ctypes.byref(c_in),
            ctypes.byref(c_out),
        )
        self._filt_pinch = c_out.filt_pinch_out
        self._paddle_vel = c_out.paddle_vel_out
        self._paddle_target_until = c_out.paddle_target_until_out
        return (
            c_out.paddle_struck != 0,
            c_out.upward_claw_force,
            c_out.max_pinch_force,
            c_out.grip_stalled != 0,
            c_out.hold_backdrive_rate,
            c_out.claw_tau_x,
            c_out.claw_tau_y,
        )

    def _enforce_prize_boundaries_py(self, pr: Prize, settle_mode: bool = False) -> None:
        """Pure-Python enclosure walls, corner 2040 uprights & exterior chute wall containment."""
        if pr.won:
            return
        wx = CLAW_OFFSET_X + pr.x
        wd = CLAW_OFFSET_D + pr.d
        in_chute_xy = (
            not settle_mode
            and CHUTE_WORLD_X[0] <= wx <= CHUTE_WORLD_X[1]
            and CHUTE_WORLD_Y[0] <= wd <= CHUTE_WORLD_Y[1]
        )
        spheres_w = _prize_world_spheres(pr)
        if in_chute_xy:
            dx_c = 0.0
            dd_c = 0.0
            for sx, sy, _sz, sr, _ox, _oy, _oz in spheres_w:
                pl = (CHUTE_WORLD_X[0] + sr) - sx
                if pl > dx_c:
                    dx_c = pl
                pr_c = (CHUTE_WORLD_X[1] - sr) - sx
                if pr_c < dx_c:
                    dx_c = pr_c
                pb = (CHUTE_WORLD_Y[1] - sr) - sy
                if pb < dd_c:
                    dd_c = pb
            if dx_c != 0.0:
                pr.x += dx_c
                if (dx_c > 0.0 and pr.vx < 0.0) or (dx_c < 0.0 and pr.vx > 0.0):
                    pr.vx = -pr.vx * 0.25
            if dd_c < 0.0:
                pr.d += dd_c
                if pr.vd > 0.0:
                    pr.vd = -pr.vd * 0.25
            return

        z_wall_top = 999.0 if settle_mode else CHUTE_Z_MAX
        cdx = cdd = cdz = 0.0
        for sx, sy, sz, sr, _ox, _oy, _oz in spheres_w:
            sx += cdx
            sy += cdd
            sz += cdz
            if sz - sr < z_wall_top:
                qx = min(max(sx, 10.0), CHUTE_WORLD_X[1])
                qy = min(max(sy, 5.0), CHUTE_WORLD_Y[1])
                qz = min(max(sz, 0.0), z_wall_top)
                vx, vy, vz = sx - qx, sy - qy, sz - qz
                d2 = vx * vx + vy * vy + vz * vz
                if d2 < sr * sr:
                    if d2 > 1e-8:
                        dist = math.sqrt(d2)
                        pen = sr - dist
                        cdx += (vx / dist) * pen
                        cdd += (vy / dist) * pen
                        cdz += (vz / dist) * pen
                    else:
                        px = (CHUTE_WORLD_X[1] + sr) - sx
                        pd = (CHUTE_WORLD_Y[1] + sr) - sy
                        pz = (z_wall_top + sr) - sz
                        if not settle_mode and pz <= px and pz <= pd and pz < sr * 1.3:
                            cdz += pz
                        elif px <= pd:
                            cdx += px
                        else:
                            cdd += pd
        if cdx or cdd or cdz:
            pr.x += cdx
            pr.d += cdd
            pr.z += cdz
            if cdx > 0.0 and pr.vx < 0.0:
                pr.vx = -pr.vx * 0.25
            if cdd > 0.0 and pr.vd < 0.0:
                pr.vd = -pr.vd * 0.25
            if cdz > 0.0 and pr.vz < 0.0:
                pr.vz = -pr.vz * 0.25

        for sx, sy, _sz, sr, _ox, _oy, _oz in spheres_w:
            sx += cdx
            sy += cdd
            for ux0, ux1, uy0, uy1 in _UPRIGHTS_XY_WORLD:
                qx = min(max(sx, ux0), ux1)
                qy = min(max(sy, uy0), uy1)
                vx, vy = sx - qx, sy - qy
                d2 = vx * vx + vy * vy
                if d2 < sr * sr and d2 > 1e-8:
                    dist = math.sqrt(d2)
                    pen = sr - dist
                    nx, ny = vx / dist, vy / dist
                    pr.x += nx * pen
                    pr.d += ny * pen
                    cdx += nx * pen
                    cdd += ny * pen

        min_sx = min(sx + cdx - sr for sx, _sy, _sz, sr, *_ in spheres_w)
        max_sx = max(sx + cdx + sr for sx, _sy, _sz, sr, *_ in spheres_w)
        min_sy = min(sy + cdd - sr for _sx, sy, _sz, sr, *_ in spheres_w)
        max_sy = max(sy + cdd + sr for _sx, sy, _sz, sr, *_ in spheres_w)
        if min_sx < PLAYFIELD_X_MIN_WORLD:
            pr.x += PLAYFIELD_X_MIN_WORLD - min_sx
            if pr.vx < 0.0:
                pr.vx = -pr.vx * 0.28
        elif max_sx > PLAYFIELD_X_MAX_WORLD:
            pr.x -= max_sx - PLAYFIELD_X_MAX_WORLD
            if pr.vx > 0.0:
                pr.vx = -pr.vx * 0.28
        if min_sy < PLAYFIELD_D_MIN_WORLD:
            pr.d += PLAYFIELD_D_MIN_WORLD - min_sy
            if pr.vd < 0.0:
                pr.vd = -pr.vd * 0.28
        elif max_sy > PLAYFIELD_D_MAX_WORLD:
            pr.d -= max_sy - PLAYFIELD_D_MAX_WORLD
            if pr.vd > 0.0:
                pr.vd = -pr.vd * 0.28

    def _step_prizes_and_claw_contacts(
        self,
        sub_dt: float,
        claw_vx: float,
        claw_vd: float,
        claw_vy: float,
        claw_ve: float,
        interact_claw: bool,
        hub_w: tuple[float, float, float] | None = None,
        caps: list[tuple[int, tuple[float, float, float], tuple[float, float, float], float]] | None = None,
        settle_mode: bool = False,
    ) -> tuple[bool, float, float, bool, float, float, float]:
        """Single 240 Hz rigid-body sub-step for compound prizes, 5-capsule fingers, StallGuard, arcade backdrive & chute.

        Returns `(paddle_struck, upward_claw_force, max_pinch_force, grip_stalled, hold_backdrive_rate, claw_tau_x, claw_tau_y)`.
        """
        paddle_struck = False
        upward_claw_force = 0.0
        grip_stalled = False
        max_pinch_force = 0.0
        hold_backdrive_rate = 0.0
        claw_tau_x = 0.0
        claw_tau_y = 0.0

        # Stage 1 PEAK current (1.18x) vs Stage 2 HOLD current (0.58x ARCADE / 1.0x HONEST)
        peak_ma = 1.18 * self.grip_ma
        hold_ma = (0.58 if self.arcade_hold_drop else 1.0) * self.grip_ma
        if self.grip_stage == "HOLD":
            eff_ma = hold_ma
        elif self.grip_stage == "PEAK":
            eff_ma = peak_ma
        else:
            eff_ma = float(self.grip_ma)

        stall_thresh = 24000.0 * max(0.35, min(2.4, peak_ma / 450.0))
        hold_capacity = 42000.0 * max(0.25, min(2.4, hold_ma / 450.0))
        curr_grip_scale = max(0.55, min(1.8, eff_ma / 450.0))

        # Precompute world-space claw colliders once per sub-step
        if interact_claw:
            if hub_w is None or caps is None:
                hub_w, caps = self._build_claw_capsules_world()
        else:
            hub_w, caps = (0.0, 0.0, 0.0), []

        claw_vz = -claw_vy
        ox = CLAW_OFFSET_X + self.x
        od = CLAW_OFFSET_D + self.d
        oz = YOKE_HOME_TOP_Z - self.claw_y
        # Claw centerline unit axis (-Z local rotated by Ry(swing_x) * Rx(-swing_d))
        sy_c = math.sin(math.radians(self.swing_x))
        cy_c = math.cos(math.radians(self.swing_x))
        sx_c = math.sin(math.radians(-self.swing_d))
        cx_c = math.cos(math.radians(-self.swing_d))
        axis_x, axis_y, axis_z = -sy_c * cx_c, sx_c, -cy_c * cx_c  # unit vector pointing DOWN along claw centerline

        # Pendulum angular velocity (rad/s) for true rotating basket surface velocity
        om_y = math.radians(self._swing_vx)
        om_x = math.radians(-self._swing_vd)
        finger_close_speed = claw_ve * 5.0

        # Ramp geometry (Z 96 at D=125 down to 24 at D=12)
        ramp_sin = (CHUTE_RAMP_Z_MAX - CHUTE_RAMP_Z_MIN) / math.hypot(
            CHUTE_RAMP_Z_MAX - CHUTE_RAMP_Z_MIN, CHUTE_RAMP_D_MAX - CHUTE_RAMP_D_MIN
        )
        k_n = 35000.0
        c_n = 280.0

        active_prizes: list[Prize] = [p for p in self.prizes if not p.won]
        for pr in active_prizes:
            shape = get_prize_shape_spec(pr.kind)
            mass = shape["mass"]
            inv_mass = 1.0 / mass
            inv_inertia = 1.0 / max(10.0, 0.42 * mass * pr.radius * pr.radius)
            mu_mat = shape["mu"]

            if pr.z is None:
                pr.z = self._surface_z_at(pr.x, pr.d) - _prize_min_local_z(pr.kind, pr.radius, pr.rx, pr.ry, pr.rz)

            # Gravity
            pr.vz -= GRAVITY_MM_S2 * sub_dt

            wx = CLAW_OFFSET_X + pr.x
            wd = CLAW_OFFSET_D + pr.d
            wz = pr.z
            bound_r = PRIZE_BOUND_FRAC_BY_KIND.get(pr.kind, 1.0) * pr.radius

            engaged_fingers: set[int] = set()
            finger_pinch_max: dict[int, float] = {}
            radial_pinch_sum = 0.0
            spheres_w = _prize_world_spheres(pr)

            # Broad-phase culling against claw bounding envelope
            claw_near = (
                interact_claw
                and abs(wx - ox) < (92.0 + bound_r)
                and abs(wd - od) < (92.0 + bound_r)
                and (oz - 215.0 - bound_r) < wz < (oz - 80.0 + bound_r)
            )

            if claw_near:
                mu = mu_mat * min(1.35, max(0.75, curr_grip_scale))

                # 1a. Hub dome sphere contact against compound sub-spheres
                for sx, sy, sz, sr, ox_w, oy_w, oz_w in spheres_w:
                    hdx, hdy, hdz = sx - hub_w[0], sy - hub_w[1], sz - hub_w[2]
                    hmin = sr + CLAW_HUB_RADIUS
                    hdist_sq = hdx * hdx + hdy * hdy + hdz * hdz
                    if hdist_sq >= hmin * hmin:
                        continue
                    if hdist_sq < 1e-8:
                        nx, ny, nz = 0.0, 0.0, -1.0
                        pen = hmin
                    else:
                        hdist = math.sqrt(hdist_sq)
                        inv = 1.0 / hdist
                        nx, ny, nz = hdx * inv, hdy * inv, hdz * inv
                        pen = hmin - hdist

                    # Contact point velocity on prize = v_com + omega x r_arm
                    rax = ox_w - nx * sr
                    ray = oy_w - ny * sr
                    raz = oz_w - nz * sr
                    vpx = pr.vx + (pr.wry * raz - pr.wrz * ray)
                    vpy = pr.vd + (pr.wrz * rax - pr.wrx * raz)
                    vpz = pr.vz + (pr.wrx * ray - pr.wry * rax)

                    vrel_x = vpx - claw_vx
                    vrel_y = vpy - claw_vd
                    vrel_z = vpz - claw_vz
                    vn = vrel_x * nx + vrel_y * ny + vrel_z * nz
                    fn = max(0.0, k_n * pen - c_n * vn)
                    if fn > 0.0:
                        fx, fy, fz = nx * fn, ny * fn, nz * fn
                        pr.vx += fx * inv_mass * sub_dt
                        pr.vd += fy * inv_mass * sub_dt
                        pr.vz += fz * inv_mass * sub_dt
                        # Angular impulse torque on prize
                        pr.wrx += (ray * fz - raz * fy) * inv_inertia * sub_dt
                        pr.wry += (raz * fx - rax * fz) * inv_inertia * sub_dt
                        pr.wrz += (rax * fy - ray * fx) * inv_inertia * sub_dt
                        upward_claw_force += (-nz) * fn
                        # 3D reaction tilt torque on claw about yoke pivot
                        rhx, rhy, rhz = hub_w[0] - ox, hub_w[1] - od, hub_w[2] - oz
                        claw_tau_x += rhy * (-fz) - rhz * (-fy)
                        claw_tau_y += rhz * (-fx) - rhx * (-fz)
                    if pen > 0.5:
                        corr = (pen - 0.5) * 0.35
                        pr.x += nx * corr
                        pr.d += ny * corr
                        pr.z += nz * corr
                        wx = CLAW_OFFSET_X + pr.x
                        wd = CLAW_OFFSET_D + pr.d
                        wz = pr.z
                        spheres_w = _prize_world_spheres(pr)
                        break

                # 1b. All 15 slender STL-accurate finger capsules against compound sub-spheres
                for fi, a_pt, b_pt, r_cap in caps:
                    # Quick capsule-to-prize bounding check
                    mx_c = 0.5 * (a_pt[0] + b_pt[0])
                    my_c = 0.5 * (a_pt[1] + b_pt[1])
                    mz_c = 0.5 * (a_pt[2] + b_pt[2])
                    cap_half_bound = 14.0 + r_cap + bound_r
                    if (
                        abs(wx - mx_c) > cap_half_bound
                        or abs(wd - my_c) > cap_half_bound
                        or abs(wz - mz_c) > cap_half_bound
                    ):
                        continue

                    for sx, sy, sz, sr, ox_w, oy_w, oz_w in spheres_w:
                        cx, cy, cz = _closest_point_on_segment(
                            sx, sy, sz,
                            a_pt[0], a_pt[1], a_pt[2],
                            b_pt[0], b_pt[1], b_pt[2],
                        )
                        dx, dy, dz = sx - cx, sy - cy, sz - cz
                        dist_sq = dx * dx + dy * dy + dz * dz
                        min_d = sr + r_cap
                        if dist_sq >= min_d * min_d:
                            continue
                        if dist_sq < 1e-8:
                            rx_v, ry_v = sx - ox, sy - od
                            rlen = math.hypot(rx_v, ry_v) or 1.0
                            nx, ny, nz = -rx_v / rlen, -ry_v / rlen, 0.0
                            pen = min_d
                        else:
                            dist = math.sqrt(dist_sq)
                            inv = 1.0 / dist
                            nx, ny, nz = dx * inv, dy * inv, dz * inv
                            pen = min_d - dist

                        # Local finger surface velocity = carriage + claw_vy + pendulum swing (omega x r) + closing sweep
                        rcx, rcy, rcz = cx - ox, cy - od, cz - oz
                        rlen = math.hypot(rcx, rcy) or 1.0
                        sw_vx = om_y * rcz
                        sw_vy = -om_x * rcz
                        sw_vz = om_x * rcy - om_y * rcx
                        f_vx = claw_vx + sw_vx - (rcx / rlen) * finger_close_speed
                        f_vy = claw_vd + sw_vy - (rcy / rlen) * finger_close_speed
                        f_vz = claw_vz + sw_vz

                        rax = ox_w - nx * sr
                        ray = oy_w - ny * sr
                        raz = oz_w - nz * sr
                        vpx = pr.vx + (pr.wry * raz - pr.wrz * ray)
                        vpy = pr.vd + (pr.wrz * rax - pr.wrx * raz)
                        vpz = pr.vz + (pr.wrx * ray - pr.wry * rax)

                        vrel_x = vpx - f_vx
                        vrel_y = vpy - f_vy
                        vrel_z = vpz - f_vz
                        vn = vrel_x * nx + vrel_y * ny + vrel_z * nz
                        fn = max(0.0, k_n * pen - c_n * vn)

                        if fn > 0.0:
                            engaged_fingers.add(fi)
                            pr._finger_last_t[fi] = self.sim_time
                            inward = -(nx * (rcx / rlen) + ny * (rcy / rlen))
                            # TMC2209 motor load opposes both radial pinch and curved-scoop lifting wedge
                            load_proj = max(0.0, inward) + 0.55 * max(0.0, nz)
                            if load_proj > 0.0:
                                p_val = fn * load_proj
                                if p_val > finger_pinch_max.get(fi, 0.0):
                                    finger_pinch_max[fi] = p_val
                            upward_claw_force += (-nz) * fn

                            fx, fy, fz = nx * fn, ny * fn, nz * fn
                            pr.vx += fx * inv_mass * sub_dt
                            pr.vd += fy * inv_mass * sub_dt
                            pr.vz += fz * inv_mass * sub_dt

                            # Coulomb friction opposing tangential slip
                            vt_x = vrel_x - vn * nx
                            vt_y = vrel_y - vn * ny
                            vt_z = vrel_z - vn * nz
                            vt_len = math.sqrt(vt_x * vt_x + vt_y * vt_y + vt_z * vt_z)
                            ft_x = ft_y = ft_z = 0.0
                            if vt_len > 1e-4:
                                f_fric_max = mu * fn
                                dv_fric = min(f_fric_max * inv_mass * sub_dt, vt_len * 0.72)
                                tx, ty, tz = vt_x / vt_len, vt_y / vt_len, vt_z / vt_len
                                pr.vx -= tx * dv_fric
                                pr.vd -= ty * dv_fric
                                pr.vz -= tz * dv_fric
                                f_eff = (dv_fric / max(1e-6, sub_dt)) * mass
                                ft_x, ft_y, ft_z = -tx * f_eff, -ty * f_eff, -tz * f_eff

                            # Off-center angular impulse torque on prize (damped to prevent corkscrew chatter)
                            tot_fx, tot_fy, tot_fz = fx + ft_x, fy + ft_y, fz + ft_z
                            tq_k = 0.22 * inv_inertia * sub_dt
                            pr.wrx += (ray * tot_fz - raz * tot_fy) * tq_k
                            pr.wry += (raz * tot_fx - rax * tot_fz) * tq_k
                            pr.wrz += (rax * tot_fy - ray * tot_fx) * tq_k

                            # 3D reaction tilt torque on claw about yoke pivot
                            claw_tau_x += rcy * (-fz) - rcz * (-fy)
                            claw_tau_y += rcz * (-fx) - rcx * (-fz)

                        if pen > 1.0:
                            corr = min(0.75, (pen - 1.0) * 0.28)
                            pr.x += nx * corr
                            pr.d += ny * corr
                            pr.z += nz * corr
                            wx = CLAW_OFFSET_X + pr.x
                            wd = CLAW_OFFSET_D + pr.d
                            wz = pr.z

                # Count fingers engaged within the last 120 ms (prevents 240 Hz micro-bounce flicker)
                recent_fingers = sum(1 for t_f in pr._finger_last_t if (self.sim_time - t_f) <= 0.12)

                # Track horizontal eccentricity relative to tilted claw centerline at prize height
                depth_below = max(0.0, oz - wz)
                c_ax = ox + axis_x * depth_below
                c_ad = od + axis_y * depth_below
                r_off = math.hypot(wx - c_ax, wd - c_ad)

                # Record physical grab quality during Stage 1 PEAK (GRIPPING / SETTLING / early LIFTING)
                if self.grip_stage == "PEAK" and len(engaged_fingers) >= 1 and pr._first_touch_off < 0.0:
                    pr._first_touch_off = r_off
                if self.grip_stage == "PEAK" and recent_fingers >= 2:
                    if recent_fingers > pr._peak_fingers:
                        pr._peak_fingers = recent_fingers
                    if pr._peak_r_off <= 0.0:
                        pr._peak_r_off = r_off
                    else:
                        pr._peak_r_off = pr._peak_r_off * 0.94 + r_off * 0.06

                # Aggregate radial pinch once per finger (no multi-sphere double-counting!)
                radial_pinch_sum = sum(finger_pinch_max.values())
                if radial_pinch_sum > max_pinch_force:
                    max_pinch_force = radial_pinch_sum
                if recent_fingers >= 2 and radial_pinch_sum >= stall_thresh:
                    grip_stalled = True

                # Damp prize spin when cradled inside engaged fingers
                if recent_fingers >= 2:
                    cradle_damp = max(0.0, 1.0 - 12.0 * sub_dt)
                    pr.wrx *= cradle_damp
                    pr.wry *= cradle_damp
                    pr.wrz *= cradle_damp

                # Stage 2 HOLD deterministic Newtonian T8x2 micro-backdrive compliance
                if (
                    self.grip_stage == "HOLD"
                    and recent_fingers >= 2
                    and self.e > 0.0
                    and wz > DECK_TOP_Z + pr.radius + 3.0
                ):
                    # Low-pass filter sustained pinch force (models rotor + T8x2 inertia, ignores 4ms spikes)
                    self._filt_pinch = self._filt_pinch * 0.90 + radial_pinch_sum * 0.10
                    eff_fingers = max(recent_fingers, pr._peak_fingers)
                    init_off = pr._first_touch_off if pr._first_touch_off >= 0.0 else pr._peak_r_off
                    grab_ecc = max(pr._peak_r_off, init_off)

                    # Centered 3-finger scoop rests vertically in curved tip basket (near self-locking T8x2 holds!),
                    # whereas 2-finger pinch or off-center grab wedges outward sharply against reduced 58% hold torque!
                    if eff_fingers >= 3 and grab_ecc < 7.0 and r_off < 16.5:
                        wedge_coeff = 0.08
                        swing_scale = 80.0
                        min_wedge = 0.0
                    elif eff_fingers >= 3:
                        # Off-center grab: asymmetric scoop seating wedges outward in ARCADE 58% hold,
                        # while HONEST 100% hold torque (42k vs 24.4k) resists backdrive!
                        wedge_coeff = 0.88 + max(0.0, (grab_ecc - 7.0) / 5.0) * 0.45
                        swing_scale = 520.0
                        min_wedge = 27000.0 * mass
                    else:
                        # Sloppy 2-finger pinch: high unbalanced wedge load on T8x2 nut
                        wedge_coeff = 1.75 + (grab_ecc / 6.0) * 0.85
                        swing_scale = 680.0
                        min_wedge = 29000.0 * mass

                    slick_factor = 0.66 / max(0.42, mu_mat)
                    swing_inertia = (
                        abs(self.swing_x)
                        + abs(self.swing_d)
                        + 0.05 * (abs(self._swing_vx) + abs(self._swing_vd))
                    ) * swing_scale * mass
                    wedge_load = (
                        max(self._filt_pinch, min_wedge) * wedge_coeff * slick_factor
                        + swing_inertia
                    )
                    if wedge_load > hold_capacity:
                        excess = wedge_load - hold_capacity
                        rate = min(4.8, excess * 0.00022)
                        if rate > hold_backdrive_rate:
                            hold_backdrive_rate = rate

            # Clamp angular velocity & apply subtle air damping
            air = max(0.0, 1.0 - 0.85 * sub_dt)
            pr.vx *= air
            pr.vd *= air
            pr.vz *= air
            pr.wrx = max(-16.0, min(16.0, pr.wrx))
            pr.wry = max(-16.0, min(16.0, pr.wry))
            pr.wrz = max(-16.0, min(16.0, pr.wrz))

            # Integrate linear & angular motion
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

            # Compound sub-sphere floor, chute ramp, exterior chute walls & playfield acrylic boundaries
            wx = CLAW_OFFSET_X + pr.x
            wd = CLAW_OFFSET_D + pr.d
            in_chute_xy = (
                CHUTE_WORLD_X[0] <= wx <= CHUTE_WORLD_X[1]
                and CHUTE_WORLD_Y[0] <= wd <= CHUTE_WORLD_Y[1]
            )
            spheres_w = _prize_world_spheres(pr)
            max_floor_pen = 0.0
            floor_contact_count = 0
            for sx, sy, sz, sr, ox_w, oy_w, oz_w in spheres_w:
                s_floor = self._surface_z_at_world(sx, sy) + sr
                pen = s_floor - sz
                if pen > 0.0:
                    floor_contact_count += 1
                    if pen > max_floor_pen:
                        max_floor_pen = pen
                    # Off-center support torque naturally settles flat-bottomed shapes (cubes, spools, trophies)
                    if len(spheres_w) > 1:
                        fz_s = min(14000.0, 4200.0 * pen)
                        pr.wrx += (oy_w * fz_s) * inv_inertia * 0.25 * sub_dt
                        pr.wry += (-ox_w * fz_s) * inv_inertia * 0.25 * sub_dt

            floor_z = self._surface_z_at_world(wx, wd) - _prize_min_local_z(pr.kind, pr.radius, pr.rx, pr.ry, pr.rz)
            if max_floor_pen > 0.0:
                pr.z += max_floor_pen
                if pr.vz < -110.0:
                    pr.vz = -pr.vz * PRIZE_RESTITUTION
                else:
                    pr.vz = 0.0

                if in_chute_xy:
                    if pr.vd > -135.0:
                        pr.vd = -135.0
                    pr.vd -= GRAVITY_MM_S2 * ramp_sin * 0.88 * sub_dt
                    pr.vd = max(-500.0, pr.vd * max(0.0, 1.0 - 0.75 * sub_dt))
                    pr.vx *= max(0.0, 1.0 - 3.0 * sub_dt)
                    pr.wrx = pr.vd / max(1.0, pr.radius)
                    pr.rx += (pr.vd * sub_dt) / max(1.0, pr.radius)
                    if wd < CHUTE_PADDLE_TRIGGER_D:
                        paddle_struck = True
                        impact_v = max(180.0, abs(pr.vd) * 1.45)
                        self._paddle_vel = max(self._paddle_vel, min(520.0, impact_v))
                        self._paddle_target_until = self.sim_time + 0.22
                        pr.won = True
                        pr.falling = False
                        pr.held = False
                        pr.vx = pr.vd = pr.vz = 0.0
                        pr.wrx = pr.wry = pr.wrz = 0.0
                else:
                    # Realistic Coulomb deck friction (prizes feel grounded, not air-hockey pucks!)
                    vh = math.hypot(pr.vx, pr.vd)
                    if vh > 1e-4:
                        dv_deck = min(vh, 0.42 * GRAVITY_MM_S2 * sub_dt)
                        scale_h = (vh - dv_deck) / vh
                        pr.vx *= scale_h
                        pr.vd *= scale_h
                    drag = max(0.0, 1.0 - (6.5 + 1.5 * min(3, floor_contact_count)) * sub_dt)
                    pr.vx *= drag
                    pr.vd *= drag
                    if len(spheres_w) == 1:
                        pr.rx += (pr.vd * sub_dt) / max(1.0, pr.radius)
                        pr.ry -= (pr.vx * sub_dt) / max(1.0, pr.radius)
                    pr.wrx *= drag
                    pr.wry *= drag
                    pr.wrz *= drag
                    if abs(pr.vx) < 1.2 and abs(pr.vd) < 1.2:
                        pr.vx = 0.0
                        pr.vd = 0.0
                    if floor_contact_count >= 2 and abs(pr.wrx) < 0.08 and abs(pr.wry) < 0.08:
                        pr.wrx *= 0.5
                        pr.wry *= 0.5
            else:
                ang_drag = max(0.0, 1.0 - 0.6 * sub_dt)
                pr.wrx *= ang_drag
                pr.wry *= ang_drag
                pr.wrz *= ang_drag

            # Exterior prize-chute walls, corner 2040 uprights & outer acrylic enclosure walls
            self._enforce_prize_boundaries_py(pr, settle_mode=settle_mode)

            pr.falling = (not pr.won) and (not pr.held) and (
                pr.z > floor_z + 2.0 or abs(pr.vz) > 25.0 or (in_chute_xy and abs(pr.vd) > 8.0)
            )

        # 2. Full 3D compound-shape rigid-body pile collisions across ALL non-won prizes
        self._resolve_prize_collisions(sub_dt, settle_mode=settle_mode)

        return paddle_struck, upward_claw_force, max_pinch_force, grip_stalled, hold_backdrive_rate, claw_tau_x, claw_tau_y

    def _step_3d_physics(self, dt: float, prev_x: float, prev_d: float, prev_y: float, prev_e: float) -> None:
        """Advance 240 Hz flexible hoist belt, damped pendulum, drivetrain angles, paddle, claw contact & prize pile."""
        if dt <= 0.0:
            return
        safe_dt = min(dt, 0.1)
        new_vx = (self.x - prev_x) / safe_dt
        new_vd = (self.d - prev_d) / safe_dt
        spool_vy = (self.y - prev_y) / safe_dt
        claw_ve = (self.e - prev_e) / safe_dt
        ax = max(-4000.0, min(4000.0, (new_vx - self._prev_vx) / safe_dt))
        ad = max(-4000.0, min(4000.0, (new_vd - self._prev_vd) / safe_dt))
        self._prev_vx = new_vx
        self._prev_vd = new_vd
        self._prev_y_vel = spool_vy
        self._prev_e_vel = claw_ve

        line_len = max(120.0, 110.0 + self.claw_y)
        omega_n = math.sqrt(GRAVITY_MM_S2 / line_len)
        zeta = 0.24
        k_acc = 1.35 * (180.0 / math.pi) / line_len
        # Rotational inertia scale converting contact torque (N*mm in normalized units) to deg/s^2
        inv_i_claw_deg = 0.00018

        # Sub-step at ~240 Hz for rock-solid rigid-body claw-finger contact & pile stacking
        steps = max(1, int(math.ceil(safe_dt / (1.0 / 240.0))))
        sub_dt = safe_dt / steps
        interact_claw = self.drop_phase != "IDLE" or self.y > 20.0 or self.claw_y > 20.0
        any_paddle_struck = False
        stalled_now = False
        stall_substeps = 0
        x_end_target = self.x
        d_end_target = self.d
        e_end_target = self.e
        e_cur = prev_e

        use_native = _NATIVE_PHYSICS_LIB is not None and len(self.prizes) > 0
        n_native_prizes = self._sync_prizes_to_native() if use_native else 0

        for step_i in range(steps):
            frac = (step_i + 1) / steps
            self.x = prev_x + (x_end_target - prev_x) * frac
            self.d = prev_d + (d_end_target - prev_d) * frac
            y_sub = prev_y + (self.y - prev_y) * frac
            # Smoothly interpolate leadscrew position `e` per 240 Hz sub-step (no coarse jump spikes!)
            if self.grip_stage != "HOLD" and not stalled_now:
                e_cur = prev_e + (e_end_target - prev_e) * frac
                self.e = e_cur

            # Build claw capsules once per sub-step at current physical `self.claw_y` and `self.e`
            if interact_claw:
                hub_w, caps = self._build_claw_capsules_world()
            else:
                hub_w, caps = None, None

            if use_native:
                struck, up_f_prizes, pinch_f, stalled, backdrive_rate, c_tau_x, c_tau_y = (
                    self._call_native_substep(
                        n_native_prizes, sub_dt, new_vx, new_vd, self._claw_vy, claw_ve, interact_claw, hub_w, caps
                    )
                )
            else:
                struck, up_f_prizes, pinch_f, stalled, backdrive_rate, c_tau_x, c_tau_y = (
                    self._step_prizes_and_claw_contacts(
                        sub_dt, new_vx, new_vd, self._claw_vy, claw_ve, interact_claw, hub_w=hub_w, caps=caps
                    )
                )
            if struck:
                any_paddle_struck = True
            if self.drop_phase == "GRIPPING" and self.e > 4.6:
                self._stall_accum = self._stall_accum * 0.82 + pinch_f * 0.18
                peak_stall_thresh = 24000.0 * max(0.35, min(2.4, (1.18 * self.grip_ma) / 450.0))
                if self._stall_accum >= peak_stall_thresh or (stalled and pinch_f >= peak_stall_thresh * 1.52):
                    stalled_now = True
                    self.te = self.e
                    claw_ve = 0.0
            else:
                self._stall_accum = 0.0

            # Stage 2 HOLD T8x2 micro-backdrive compliance (de/dt < 0 spins screw_rad backward!)
            if self.grip_stage == "HOLD" and backdrive_rate > 0.0 and self.e > 0.0:
                self.e = max(0.0, self.e - backdrive_rate * sub_dt)
                self.te = self.e
                claw_ve = -backdrive_rate

            # 3-finger tip + cage/hub deck contact (ZERO clipping below Z=64.0 mm!)
            max_deck_pen = 0.0
            deck_up_f = 0.0
            d_tau_x = 0.0
            d_tau_y = 0.0
            if interact_claw and hub_w is not None and caps is not None:
                max_deck_pen, deck_up_f, d_tau_x, d_tau_y = self._claw_deck_contact(hub_w, caps)

            # Decoupled vertical dynamics for `self.claw_y` with gravity, contact reaction & flexible belt constraint
            if y_sub <= 0.0 and self.claw_y <= 0.0:
                self.claw_y = 0.0
                self._claw_vy = 0.0
            else:
                # Only positive upward support (deck or deck-supported prizes) can push claw UP;
                # net internal prize weight pulls claw taut against the hoist belt (`claw_y <= y_sub`).
                total_up = max(-GRAVITY_MM_S2 * 2.0, up_f_prizes) + deck_up_f
                a_claw_y = GRAVITY_MM_S2 - (total_up / CLAW_MASS_REL)
                if total_up > 0.0:
                    a_claw_y -= 28.0 * self._claw_vy
                self._claw_vy += a_claw_y * sub_dt
                self.claw_y += self._claw_vy * sub_dt
                if max_deck_pen > 0.0:
                    self.claw_y = max(0.0, self.claw_y - max_deck_pen)
                    if self._claw_vy > 0.0:
                        self._claw_vy = 0.0
                if self.claw_y >= y_sub:
                    self.claw_y = y_sub
                    if self._claw_vy > spool_vy:
                        self._claw_vy = spool_vy
                if self.claw_y < 0.0:
                    self.claw_y = 0.0
                    if self._claw_vy < 0.0:
                        self._claw_vy = 0.0

            self.belt_slack_mm = max(0.0, y_sub - self.claw_y)

            # Pendulum sway + 3D asymmetric contact tilt torque (up to SWING_CLAMP_DEG = 18.0 deg)
            slack_restore = 0.45 if self.belt_slack_mm > 1.5 else 1.0
            tau_y_tot = max(-3.5e6, min(3.5e6, c_tau_y + d_tau_y))
            tau_x_tot = max(-3.5e6, min(3.5e6, c_tau_x + d_tau_x))
            acc_sx = (
                -(omega_n * omega_n) * slack_restore * self.swing_x
                - 2.0 * zeta * omega_n * self._swing_vx
                - ax * k_acc
                + tau_y_tot * inv_i_claw_deg
            )
            acc_sd = (
                -(omega_n * omega_n) * slack_restore * self.swing_d
                - 2.0 * zeta * omega_n * self._swing_vd
                - ad * k_acc
                - tau_x_tot * inv_i_claw_deg
            )
            self._swing_vx = max(-160.0, min(160.0, self._swing_vx + acc_sx * sub_dt))
            self._swing_vd = max(-160.0, min(160.0, self._swing_vd + acc_sd * sub_dt))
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

        if use_native:
            self._sync_prizes_from_native(n_native_prizes)

        # Final post-substep exact deck floor clamp so NO finger tip ever clips below Z=64.0
        if interact_claw:
            hub_w, caps = self._build_claw_capsules_world()
            post_pen, _, _, _ = self._claw_deck_contact(hub_w, caps)
            if post_pen > 0.0:
                self.claw_y = max(0.0, self.claw_y - post_pen)
                if self._claw_vy > 0.0:
                    self._claw_vy = 0.0
        self.claw_y = min(self.claw_y, self.y)
        self.belt_slack_mm = max(0.0, self.y - self.claw_y)
        self._prev_e_vel = (self.e - prev_e) / safe_dt

        # Flexible hoist-belt slack stop: once >= 14.0 mm slack pays out on deck/pile, stop extra payout
        if self.drop_phase == "LOWERING" and self.belt_slack_mm >= BELT_SLACK_STOP_MM:
            self._lower_blocked = True
            self.ty = self.y

        # TMC2209 StallGuard: freeze claw jaws snugly flush on the prize surface!
        if self.drop_phase == "GRIPPING" and stalled_now and self.e > 4.6:
            self._grip_stall_hit = True
            self.te = self.e

        # Derived mechanical drivetrain rotations (T8x2 leadscrew: lead = 2.0 mm!)
        self.spool_rad = self.y / HOIST_SPOOL_RADIUS_MM
        self.pulley_x_rad = self.x / GT2_PULLEY_PITCH_RADIUS_MM
        self.pulley_d_rad = self.d / GT2_PULLEY_PITCH_RADIUS_MM
        self.wheel_x_rad = self.x / VWHEEL_RADIUS_MM
        self.wheel_d_rad = self.d / VWHEEL_RADIUS_MM
        self.screw_rad = (self.e / LEADSCREW_LEAD_MM) * (2.0 * math.pi)

        if any_paddle_struck:
            self.prize_falling_hit_at = -1.0
            self.trigger_win_switch()

    def _resolve_prize_collisions(self, dt: float, settle_mode: bool = False) -> None:
        """Full 3D compound multi-sphere rigid-body collisions across ALL non-won prizes."""
        active = [p for p in self.prizes if not p.won]
        n = len(active)
        if n < 2:
            return
        bounds = [PRIZE_BOUND_FRAC_BY_KIND.get(p.kind, 1.0) * p.radius for p in active]
        specs = [get_prize_shape_spec(p.kind) for p in active]
        spheres_cache: list[list[tuple[float, float, float, float, float, float, float]] | None] = [None] * n

        for i in range(n):
            p1 = active[i]
            z1 = p1.z if p1.z is not None else DECK_TOP_Z + p1.radius
            b1 = bounds[i]
            m1 = specs[i]["mass"]
            inv_m1 = 1.0 / m1
            inv_i1 = 1.0 / max(10.0, 0.42 * m1 * p1.radius * p1.radius)

            for j in range(i + 1, n):
                p2 = active[j]
                z2 = p2.z if p2.z is not None else DECK_TOP_Z + p2.radius
                b2 = bounds[j]
                broad_d = b1 + b2 + 0.5
                dx_c = p2.x - p1.x
                dd_c = p2.d - p1.d
                dz_c = z2 - z1
                if abs(dz_c) >= broad_d or abs(dx_c) >= broad_d or abs(dd_c) >= broad_d:
                    continue
                if dx_c * dx_c + dd_c * dd_c + dz_c * dz_c >= broad_d * broad_d:
                    continue

                if spheres_cache[i] is None:
                    spheres_cache[i] = _prize_world_spheres(p1)
                if spheres_cache[j] is None:
                    spheres_cache[j] = _prize_world_spheres(p2)
                s_list1 = spheres_cache[i]
                s_list2 = spheres_cache[j]

                m2 = specs[j]["mass"]
                inv_m2 = 1.0 / m2
                inv_i2 = 1.0 / max(10.0, 0.42 * m2 * p2.radius * p2.radius)
                inv_m_sum = inv_m1 + inv_m2
                w1 = inv_m1 / inv_m_sum
                w2 = inv_m2 / inv_m_sum
                any_moved = False

                for s1x, s1y, s1z, s1r, o1x, o1y, o1z in s_list1:
                    for s2x, s2y, s2z, s2r, o2x, o2y, o2z in s_list2:
                        min_d = s1r + s2r + 0.35
                        dx = s2x - s1x
                        dd = s2y - s1y
                        dz = s2z - s1z
                        if abs(dz) >= min_d or abs(dx) >= min_d or abs(dd) >= min_d:
                            continue
                        dist_sq = dx * dx + dd * dd + dz * dz
                        if dist_sq >= min_d * min_d:
                            continue
                        if dist_sq < 1e-6:
                            nx, nd, nz, dist = 1.0, 0.0, 0.0, 1.0
                        else:
                            dist = math.sqrt(dist_sq)
                            inv = 1.0 / dist
                            nx, nd, nz = dx * inv, dd * inv, dz * inv

                        overlap = min_d - dist
                        p1.x -= nx * overlap * w1
                        p1.d -= nd * overlap * w1
                        p1.z = (p1.z if p1.z is not None else z1) - nz * overlap * w1
                        p2.x += nx * overlap * w2
                        p2.d += nd * overlap * w2
                        p2.z = (p2.z if p2.z is not None else z2) + nz * overlap * w2
                        any_moved = True

                        # Contact velocities including angular spin
                        r1x, r1y, r1z = o1x + nx * s1r, o1y + nd * s1r, o1z + nz * s1r
                        r2x, r2y, r2z = o2x - nx * s2r, o2y - nd * s2r, o2z - nz * s2r
                        v1x = p1.vx + (p1.wry * r1z - p1.wrz * r1y)
                        v1y = p1.vd + (p1.wrz * r1x - p1.wrx * r1z)
                        v1z = p1.vz + (p1.wrx * r1y - p1.wry * r1x)
                        v2x = p2.vx + (p2.wry * r2z - p2.wrz * r2y)
                        v2y = p2.vd + (p2.wrz * r2x - p2.wrx * r2z)
                        v2z = p2.vz + (p2.wrx * r2y - p2.wry * r2x)

                        rvx = v2x - v1x
                        rvd = v2y - v1y
                        rvz = v2z - v1z
                        vn = rvx * nx + rvd * nd + rvz * nz
                        if vn < 0.0:
                            j_imp = -(1.0 + PRIZE_RESTITUTION) * vn / inv_m_sum
                            jx, jy, jz = nx * j_imp, nd * j_imp, nz * j_imp
                            p1.vx -= jx * inv_m1
                            p1.vd -= jy * inv_m1
                            p1.vz -= jz * inv_m1
                            p2.vx += jx * inv_m2
                            p2.vd += jy * inv_m2
                            p2.vz += jz * inv_m2

                            # Off-center normal angular impulse torque
                            p1.wrx -= (r1y * jz - r1z * jy) * inv_i1
                            p1.wry -= (r1z * jx - r1x * jz) * inv_i1
                            p1.wrz -= (r1x * jy - r1y * jx) * inv_i1
                            p2.wrx += (r2y * jz - r2z * jy) * inv_i2
                            p2.wry += (r2z * jx - r2x * jz) * inv_i2
                            p2.wrz += (r2x * jy - r2y * jx) * inv_i2

                            # Tangential Coulomb friction + spin transfer
                            vtx, vtd, vtz = rvx - vn * nx, rvd - vn * nd, rvz - vn * nz
                            vt_len = math.sqrt(vtx * vtx + vtd * vtd + vtz * vtz)
                            if vt_len > 1e-4:
                                jt_mag = min(0.35 * j_imp, (vt_len / inv_m_sum) * 0.25)
                                tx, ty, tz = vtx / vt_len, vtd / vt_len, vtz / vt_len
                                jtx, jty, jtz = tx * jt_mag, ty * jt_mag, tz * jt_mag
                                p1.vx += jtx * inv_m1
                                p1.vd += jty * inv_m1
                                p1.vz += jtz * inv_m1
                                p2.vx -= jtx * inv_m2
                                p2.vd -= jty * inv_m2
                                p2.vz -= jtz * inv_m2
                                p1.wrx += (r1y * jtz - r1z * jty) * inv_i1 * 0.5
                                p1.wry += (r1z * jtx - r1x * jtz) * inv_i1 * 0.5
                                p2.wrx -= (r2y * jtz - r2z * jty) * inv_i2 * 0.5
                                p2.wry -= (r2z * jtx - r2x * jtz) * inv_i2 * 0.5
                        elif dt > 0.0:
                            nudge = min(0.03, overlap / max(1.0, p1.radius))
                            p1.rx -= nd * nudge
                            p1.ry += nx * nudge
                            p2.rx += nd * nudge
                            p2.ry -= nx * nudge

                if any_moved:
                    # Clamp both prizes cleanly above floor after separation
                    f1 = self._surface_z_at(p1.x, p1.d) - _prize_min_local_z(p1.kind, p1.radius, p1.rx, p1.ry, p1.rz)
                    f2 = self._surface_z_at(p2.x, p2.d) - _prize_min_local_z(p2.kind, p2.radius, p2.rx, p2.ry, p2.rz)
                    if p1.z < f1:
                        p1.z = f1
                    if p2.z < f2:
                        p2.z = f2
                    self._enforce_prize_boundaries_py(p1, settle_mode=settle_mode)
                    self._enforce_prize_boundaries_py(p2, settle_mode=settle_mode)
                    z1 = p1.z
                    spheres_cache[i] = None
                    spheres_cache[j] = None

    def step_sim(self, dt: float = 0.05) -> None:
        with self.lock:
            self.sim_time += dt

            if self.hud_mode == "BOOT" and self.sim_time >= self.boot_until:
                self.hud_mode = "FAULT" if self.estop else "ATTRACT"

            # Capture BEFORE VKB / continuous jog updates so physics computes true velocity
            prev_x, prev_d, prev_y, prev_e = self.x, self.d, self.y, self.e

            # Native Windows winmm multi-vendor stick polling (VKB + Thrustmaster T.16000M FCS)
            if self.vkb_enabled and self.sim_time <= self._client_visible_until:
                native_ok, devs, ax, ay, trig, speed_pct, sniper = self._vkb_poller.poll()
                self.vkb_native = native_ok
                self.vkb_devices = devs
                self.vkb_speed_pct = speed_pct
                self.vkb_sniper = sniper
                if native_ok:
                    trig_edge = trig and not self._trigger_prev
                    self._trigger_prev = trig
                    self.vkb_trigger = trig
                    if trig_edge:
                        self.trigger_primary_action("vkb")
                    self.apply_analog_stick(ax, ay, dt, speed_pct=speed_pct, sniper=sniper)
            elif not self.vkb_enabled:
                self._trigger_prev = False
                self.vkb_trigger = False
                self.vkb_x = 0.0
                self.vkb_y = 0.0
                self.vkb_sniper = False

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
            y_speed = HOIST_LOWER_SPEED_MM_S if self.ty >= self.y else HOIST_LIFT_SPEED_MM_S
            self.y = self._move_toward(self.y, self.ty, y_speed, dt)
            self.e = self._move_toward(self.e, self.te, 6.67, dt)

            # Stage 2 HOLD drop check during LIFTING / CARRYING (once lifted >18 mm or claw_y < 170 mm)
            if self.drop_phase in ("LIFTING", "CARRYING"):
                if self.grip_stage != "HOLD" and (
                    (self.y_lift_start - self.claw_y) > 18.0 or self.claw_y < 170.0
                ):
                    self.grip_stage = "HOLD"
                    if not self._arcade_hold_logged:
                        self._arcade_hold_logged = True
                        hold_ma = int(round((0.58 if self.arcade_hold_drop else 1.0) * self.grip_ma))
                        mode_lbl = "ARCADE" if self.arcade_hold_drop else "HONEST"
                        self.log_uart(f"STM32> TMC2209 HOLD_DROP {hold_ma}MA ({mode_lbl})")

            # Advance 240 Hz 3D claw-finger capsule contact, StallGuard, flexible belt, arcade backdrive & pile physics
            self._step_3d_physics(dt, prev_x, prev_d, prev_y, prev_e)

            if self.game_mode in ("DROPPING", "WATCH_WIN") and self.win_latched:
                self.drop_phase = "IDLE"
                self.grip_stage = "IDLE"
                self._release_active = False
                self.ty = 0.0
                self.te = 0.0
                self._finish_win()
                self._last_lcd_render_t = self.sim_time
                self.render_lcd()
                return

            # Drop state machine (100% physical — NO teleporting or forced win timer!)
            if self.drop_phase == "LOWERING" and (
                self.y >= self.ty - 0.01 or self.belt_slack_mm >= BELT_SLACK_STOP_MM or self._lower_blocked
            ):
                self._lower_blocked = False
                self._grip_stall_hit = False
                self.ty = self.y
                self.drop_phase = "GRIPPING"
                self.grip_stage = "PEAK"
                self.te = E_MAX_MM
                self.log_uart("STM32> EVENT DROP_PHASE GRIPPING")
            elif self.drop_phase == "GRIPPING" and (abs(self.e - self.te) < 0.01 or self._grip_stall_hit):
                self.drop_phase = "SETTLING"
                self.grip_stage = "PEAK"
                self.phase_deadline = self.sim_time + 0.4
                if self._grip_stall_hit:
                    peak_ma = int(round(1.18 * self.grip_ma))
                    self.log_uart(f"STM32> STALLGUARD GRIP E={self.e:.2f}MM ({peak_ma}MA PEAK)")
            elif self.drop_phase == "SETTLING" and self.sim_time >= self.phase_deadline:
                self.drop_phase = "LIFTING"
                self.y_lift_start = self.claw_y
                self.ty = 0.0
                self.log_uart("STM32> EVENT DROP_PHASE LIFTING")
            elif self.drop_phase == "LIFTING" and abs(self.y - 0.0) < 0.01 and abs(self.claw_y - 0.0) < 0.05:
                self.drop_phase = "CARRYING"
                self.tx, self.td = 10.0, 12.0
                self.log_uart("STM32> EVENT DROP_PHASE CARRYING")
            elif self.drop_phase == "CARRYING" and abs(self.x - self.tx) < 0.01 and abs(self.d - self.td) < 0.01:
                # CRITICAL FIX: emit RELEASING BEFORE claw finishes opening!
                # Cradled prize slips free naturally under gravity as fingers open.
                self.drop_phase = "RELEASING"
                self.grip_stage = "OPEN"
                self._release_active = True
                self.game_mode = "WATCH_WIN"
                self.watch_deadline = self.sim_time + 5.0
                self.te = 0.0
                self.log_uart("STM32> EVENT DROP_PHASE RELEASING")
            elif self.drop_phase == "RELEASING" and abs(self.e - 0.0) < 0.01:
                self._release_active = False
                self.drop_phase = "IDLE"
                self.grip_stage = "IDLE"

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
                int(self.claw_y),
                len(self.queue),
                self.grip_ma,
                int(self.drop_mm),
                self.arcade_hold_drop,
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
            hf = max(2, int((self.claw_y / Y_MAX_MM) * 37))
            fb.fill_rect(65, 22, 6, hf)
            fb.text(76, 24, f"X:{int(self.x):3d}")
            fb.text(76, 35, f"D:{int(self.d):3d}")
            if self.can_drop():
                drop_lbl = "DROP:OK"
            elif self.drop_phase != "IDLE" or self.y > 2.0:
                drop_lbl = {
                    "LOWERING": "DROP..",
                    "GRIPPING": "GRIP..",
                    "SETTLING": "SETTLE",
                    "LIFTING": "LIFT..",
                    "CARRYING": "CARRY",
                    "RELEASING": "OPEN..",
                }.get(self.drop_phase, "BUSY")
            else:
                drop_lbl = "CHUTE!"
            fb.text(76, 46, drop_lbl)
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
                    lbl = f"GRIP: {'ARCADE' if self.arcade_hold_drop else 'HONEST'}"
                elif idx == 9:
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
                "claw_y": round(self.claw_y, 2),
                "belt_slack": round(self.belt_slack_mm, 2),
                "e": round(self.e, 2),
                "homed": self.homed,
                "busy": self.drop_phase != "IDLE",
                "can_drop": self.can_drop(),
                "phase": self.drop_phase,
                "grip_stage": self.grip_stage,
                "arcade_mode": self.arcade_hold_drop,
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
                "claw_y": round(self.claw_y, 3),
                "belt_slack": round(self.belt_slack_mm, 3),
                "e": round(self.e, 3),
                "vx": round(self._prev_vx, 2),
                "vd": round(self._prev_vd, 2),
                "vy": round(self._prev_y_vel, 2),
                "claw_vy": round(self._claw_vy, 2),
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
                "grip_stage": self.grip_stage,
                "arcade_mode": self.arcade_hold_drop,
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
                    "speed_pct": self.vkb_speed_pct,
                    "sniper": self.vkb_sniper,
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
            elif action == "grip_mode":
                with machine.lock:
                    if "arcade" in body:
                        machine.arcade_hold_drop = bool(body["arcade"])
                    else:
                        machine.arcade_hold_drop = not machine.arcade_hold_drop
                    machine.log_uart(f"ESP32> GRIP MODE={'ARCADE' if machine.arcade_hold_drop else 'HONEST'}")
                    machine.render_lcd()
                self._json(
                    200,
                    {
                        "ok": True,
                        "action": action,
                        "arcade_mode": machine.arcade_hold_drop,
                        "mode": machine.game_mode,
                        "hud_mode": machine.hud_mode,
                        "sfx_seq": machine.sfx_seq,
                    },
                )
                return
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
                    raw_sp = body.get("speed_pct", None)
                    raw_sniper = body.get("sniper", None)
                try:
                    machine.apply_analog_stick(
                        float(raw_x),
                        float(raw_y),
                        float(raw_dt),
                        speed_pct=int(raw_sp) if raw_sp is not None else None,
                        sniper=bool(raw_sniper) if raw_sniper is not None else None,
                    )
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
            elif raw_path.startswith("/api/v1/toy_stl/"):
                raw_part = raw_path[len("/api/v1/toy_stl/"):]
                dec_part = decoded_path[len("/api/v1/toy_stl/"):]
                if (
                    not raw_part
                    or raw_part != dec_part
                    or ".." in dec_part
                    or "/" in dec_part
                    or "\\" in dec_part
                    or "\x00" in dec_part
                ):
                    self._json(404, {"ok": False, "error": "invalid_toy_stl_name"})
                    return
                norm_part = dec_part if dec_part.endswith(".stl") else f"{dec_part}.stl"
                if not _TOY_STL_NAME_RE.match(norm_part):
                    self._json(404, {"ok": False, "error": "invalid_toy_stl_name"})
                    return
                try:
                    assets = _load_sim3d_assets()
                    stl_bytes = assets.get_toy_stl_bytes(norm_part)
                    self._send_bytes(200, "application/octet-stream", stl_bytes, cache_control="public, max-age=3600")
                except (FileNotFoundError, KeyError, ValueError):
                    self._json(404, {"ok": False, "error": "toy_stl_not_found"})
                except Exception as exc:
                    self._json(500, {"ok": False, "error": f"toy_stl_error: {exc}"})
            elif raw_path == "/sim3d":
                html_path = WEB3D_DIR / "sim3d.html"
                if not html_path.is_file():
                    self._json(404, {"ok": False, "error": "sim3d_not_found"})
                    return
                self._send_bytes(200, "text/html; charset=utf-8", html_path.read_bytes(), cache_control="no-cache")
            elif raw_path.startswith("/web3d/textures/"):
                raw_name = raw_path[len("/web3d/textures/"):]
                dec_name = decoded_path[len("/web3d/textures/"):]
                if (
                    not raw_name
                    or raw_name != dec_name
                    or ".." in dec_name
                    or "/" in dec_name
                    or "\\" in dec_name
                    or "\x00" in dec_name
                    or not _WEB3D_NAME_RE.match(dec_name)
                ):
                    self._json(404, {"ok": False, "error": "invalid_texture_name"})
                    return
                ext = Path(dec_name).suffix.lower()
                if ext not in _TEXTURE_EXTS:
                    self._json(404, {"ok": False, "error": "unsupported_texture_extension"})
                    return
                mime = _WEB3D_MIME[ext]
                tex_dir = (WEB3D_DIR / "textures").resolve()
                target = (tex_dir / dec_name).resolve()
                if target.parent != tex_dir or not target.is_file():
                    self._json(404, {"ok": False, "error": "texture_not_found"})
                    return
                self._send_bytes(200, mime, target.read_bytes(), cache_control="public, max-age=86400")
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
                    if "arcade_hold_drop" in body:
                        machine.arcade_hold_drop = bool(body["arcade_hold_drop"])
                    elif "arcade_mode" in body:
                        machine.arcade_hold_drop = bool(body["arcade_mode"])
                self._json(200, {"ok": True})
            else:
                self._json(404, {"ok": False, "error": "not_found"})

    return Handler


def start_api_server(machine: NecroClawMachine, host: str = "127.0.0.1", port: int = 8080) -> ThreadingHTTPServer:
    srv = _SimHTTPServer((host, port), _make_handler(machine))
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv
