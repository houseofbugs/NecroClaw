#!/usr/bin/env python3
"""STL asset pipeline and parametric assembly manifest for the NecroClaw 3D simulator.

Serves the 34 repaired, watertight, flat-oriented binary STLs from `../stl/` with:
  - Strict filename whitelist validation (prevents path traversal).
  - In-memory byte caching for fast `/api/v1/stl/<part_name>` HTTP responses.
  - Fast numpy binary STL bounding-box parsing (~20 ms across all 34 STLs; ASCII fallback via trimesh).
  - Complete CAD-to-Three.js coordinate system metadata, PBR material palette,
    print-to-CAD orientation transforms, parametric 2040/2020 frame extrusions,
    acrylic panels, deck tiles, electronics envelopes, and EZNeo RGB LED bar layout.
"""
from __future__ import annotations

import copy
import re
import struct
import threading
from pathlib import Path
from typing import Any

import numpy as np

# Paths
SOFTWARE_DIR = Path(__file__).resolve().parent
REPO_ROOT = SOFTWARE_DIR.parent
STL_DIR = REPO_ROOT / "stl"

# Strict basename whitelist: lowercase ASCII, digits, underscores, hyphens, ending in .stl
_STL_NAME_RE = re.compile(r"^[a-z0-9_-]+\.stl$")
_STL_STEM_RE = re.compile(r"^[a-z0-9_-]+$")
_BINARY_STL_DTYPE = np.dtype(
    [("normal", "<f4", 3), ("verts", "<f4", (3, 3)), ("attr", "<u2")]
)

# Thread-safe caches
_CACHE_LOCK = threading.RLock()
_AVAILABLE_FILES: dict[str, Path] | None = None
_STL_BYTES_CACHE: dict[str, bytes] = {}
_MANIFEST_CACHE: dict[str, Any] | None = None

# ---------------------------------------------------------------------------
# Machine coordinate constants (CAD right-handed Z-up, mm)
# Matches firmware/ezboard-stm32/include/ezboard_pins.h & necroclaw_machine.py
# ---------------------------------------------------------------------------
MACHINE_WIDTH_X = 420.0
MACHINE_DEPTH_D = 460.0
MACHINE_HEIGHT_Z = 595.0
MACHINE_CENTER_CAD = [210.0, 210.0, 0.0]

TRAVEL_X_MAX = 246.0
TRAVEL_D_MAX = 255.0
TRAVEL_Y_MAX = 195.0
TRAVEL_E_MAX = 8.4

CLAW_X_BASE = 92.0
CLAW_D_BASE = 64.0
DECK_TOP_Z = 64.0
GANTRY_Z = 510.0
CLAW_YOKE_HOME_TOP_Z = 456.0

CHUTE_KEEP_X = 160.0
CHUTE_KEEP_D = 140.0
FRONT_MIN_D = 10.0
CHUTE_WORLD_X = [37.0, 147.0]
CHUTE_WORLD_D = [5.2, 125.0]
CHUTE_Z_RANGE = [64.0, 124.0]
CHUTE_SHELF_X = [147.0, 172.0]
CHUTE_SHELF_Z = [64.0, 72.0]

# ---------------------------------------------------------------------------
# PBR Material Palette (NecroClaw — TH3D Studio Undead Arcade Workshop)
# ---------------------------------------------------------------------------
MAT_PETG_DARK = {"color": "#262a31", "metalness": 0.10, "roughness": 0.56, "opacity": 1.0}
MAT_PETG_GRAPHITE = {"color": "#323741", "metalness": 0.12, "roughness": 0.58, "opacity": 1.0}
MAT_TH3D_CRIMSON = {"color": "#c42938", "metalness": 0.14, "roughness": 0.45, "opacity": 1.0}
MAT_TH3D_ORANGE = {"color": "#e07224", "metalness": 0.14, "roughness": 0.43, "opacity": 1.0}
MAT_CLAW_AMBER = {"color": "#e39b1e", "metalness": 0.16, "roughness": 0.40, "opacity": 1.0}
MAT_ALU_BLACK = {"color": "#1e2228", "metalness": 0.78, "roughness": 0.34, "opacity": 1.0}
MAT_ALU_SILVER = {"color": "#b4bcc6", "metalness": 0.85, "roughness": 0.30, "opacity": 1.0}
MAT_DECK_SLATE = {"color": "#313640", "metalness": 0.16, "roughness": 0.64, "opacity": 1.0}
MAT_ACRYLIC_SMOKED = {"color": "#9ec5d8", "metalness": 0.05, "roughness": 0.08, "opacity": 0.13}
MAT_PCB_GREEN = {"color": "#1b5e36", "metalness": 0.18, "roughness": 0.52, "opacity": 1.0}
MAT_ESP32_DARK = {"color": "#1a202c", "metalness": 0.22, "roughness": 0.48, "opacity": 1.0}
MAT_STEPPER_BLACK = {"color": "#17191d", "metalness": 0.42, "roughness": 0.45, "opacity": 1.0}
MAT_RUBBER_FOOT = {"color": "#1b1d21", "metalness": 0.04, "roughness": 0.86, "opacity": 1.0}

# ---------------------------------------------------------------------------
# Per-part CAD metadata for all 34 STLs in `stl/`
#
# Conventions:
#   - Every STL in `stl/` is centered at (0, 0) in XY with minZ = 0.0 in print orientation.
#   - `print_to_cad_rot_deg`: Euler XYZ degrees applied to the print-oriented STL
#     to align it with CAD Z-up coordinates (+X right, +D depth into cabinet, +Z up).
#   - `offset_mm`: local mount offset [dx, dy, dz] in CAD space relative to the part's
#     parent assembly pivot/anchor.
#   - `cad_pos_mm`: default assembled CAD world position [x, d, z] when machine is at
#     home/parked center reference (static parts sit at their final world position).
# ---------------------------------------------------------------------------
_PART_SPECS: dict[str, dict[str, Any]] = {
    # --- Frame & Feet ---
    "foot.stl": {
        "group": "frame",
        "qty": 4,
        "print_to_cad_rot_deg": [0.0, 0.0, 0.0],
        "offset_mm": [0.0, 0.0, 0.0],
        "cad_pos_mm": [10.0, 20.0, 0.0],
        "material": MAT_RUBBER_FOOT,
        "notes": "Mounted under each of the 4 vertical 2040 uprights (Z=0..20). Instances at (10,20,0), (410,20,0), (10,400,0), (410,400,0).",
    },
    "base-bracket.stl": {
        "group": "frame",
        "qty": 4,
        "print_to_cad_rot_deg": [0.0, 0.0, 0.0],
        "offset_mm": [0.0, 0.0, 0.0],
        "cad_pos_mm": [30.0, 40.0, 20.0],
        "material": MAT_TH3D_CRIMSON,
        "notes": "Inside corner L-brackets tying lower side rails to lower cross rails.",
    },
    "window-clip-lower.stl": {
        "group": "frame",
        "qty": 4,
        "print_to_cad_rot_deg": [90.0, 0.0, 0.0],
        "offset_mm": [0.0, 0.0, 0.0],
        "cad_pos_mm": [10.0, 40.0, 64.0],
        "material": MAT_PETG_DARK,
        "notes": "Lower acrylic panel retaining clips along side rails.",
    },
    "window-clip-upper.stl": {
        "group": "frame",
        "qty": 4,
        "print_to_cad_rot_deg": [90.0, 0.0, 0.0],
        "offset_mm": [0.0, 0.0, 0.0],
        "cad_pos_mm": [10.0, 40.0, 466.0],
        "material": MAT_PETG_DARK,
        "notes": "Upper acrylic panel retaining clips beneath top frame rails.",
    },
    "front-window-clip.stl": {
        "group": "frame",
        "qty": 2,
        "print_to_cad_rot_deg": [90.0, 0.0, 0.0],
        "offset_mm": [0.0, 0.0, 0.0],
        "cad_pos_mm": [210.0, 4.0, 68.0],
        "material": MAT_PETG_DARK,
        "notes": "Front acrylic window bottom/top retaining clips.",
    },
    # --- Deck ---
    "deck-front-left.stl": {
        "group": "deck",
        "qty": 1,
        "print_to_cad_rot_deg": [0.0, 0.0, 0.0],
        "offset_mm": [0.0, 0.0, 0.0],
        "cad_pos_mm": [112.5, 110.2, 60.0],
        "material": MAT_DECK_SLATE,
        "notes": "Front-left 205x210x4 deck tile with chute cutout; top surface at Z=64.0.",
    },
    "deck-front-right.stl": {
        "group": "deck",
        "qty": 1,
        "print_to_cad_rot_deg": [0.0, 0.0, 0.0],
        "offset_mm": [0.0, 0.0, 0.0],
        "cad_pos_mm": [317.5, 110.2, 60.0],
        "material": MAT_DECK_SLATE,
        "notes": "Front-right 205x210x4 deck tile; top surface at Z=64.0.",
    },
    "deck-rear-left.stl": {
        "group": "deck",
        "qty": 1,
        "print_to_cad_rot_deg": [0.0, 0.0, 0.0],
        "offset_mm": [0.0, 0.0, 0.0],
        "cad_pos_mm": [112.5, 320.2, 60.0],
        "material": MAT_DECK_SLATE,
        "notes": "Rear-left 205x210x4 deck tile; top surface at Z=64.0.",
    },
    "deck-rear-right.stl": {
        "group": "deck",
        "qty": 1,
        "print_to_cad_rot_deg": [0.0, 0.0, 0.0],
        "offset_mm": [0.0, 0.0, 0.0],
        "cad_pos_mm": [317.5, 320.2, 60.0],
        "material": MAT_DECK_SLATE,
        "notes": "Rear-right 205x210x4 deck tile; top surface at Z=64.0.",
    },
    "deck-pillars.stl": {
        "group": "deck",
        "qty": 1,
        "print_to_cad_rot_deg": [0.0, 0.0, 0.0],
        "offset_mm": [0.0, 0.0, 0.0],
        "cad_pos_mm": [210.0, 210.0, 20.0],
        "material": MAT_PETG_GRAPHITE,
        "notes": "Center support pillar pair (2 shells) supporting deck seam at Z=20..60.",
    },
    # --- Fascia ---
    "front-fascia-left.stl": {
        "group": "fascia",
        "qty": 1,
        "print_to_cad_rot_deg": [90.0, 0.0, -90.0],
        "offset_mm": [0.0, 0.0, 0.0],
        "cad_pos_mm": [112.5, -2.0, 40.0],
        "material": MAT_PETG_DARK,
        "notes": "Lower front fascia left section (225x80) framing the prize chute exit opening.",
    },
    "front-fascia-right.stl": {
        "group": "fascia",
        "qty": 1,
        "print_to_cad_rot_deg": [90.0, 0.0, -90.0],
        "offset_mm": [0.0, 0.0, 0.0],
        "cad_pos_mm": [317.5, -2.0, 40.0],
        "material": MAT_PETG_DARK,
        "notes": "Lower front fascia right section (205x80) flanking the front bay.",
    },
    # --- Prize Chute & Paddle ---
    "prize-chute.stl": {
        "group": "chute",
        "qty": 1,
        "print_to_cad_rot_deg": [0.0, 0.0, 0.0],
        "offset_mm": [0.0, 0.0, 0.0],
        "cad_pos_mm": [104.5, 67.6, 2.0],
        "material": MAT_PETG_GRAPHITE,
        "notes": "Exact fit: chute box X=[37,147], D=[5.2,125], ramp slopes toward -D front exit, shelf X=[147,172], shelf Z=[64,72], wall top Z=124.",
    },
    "prize-paddle.stl": {
        "group": "chute",
        "qty": 1,
        "print_to_cad_rot_deg": [0.0, 0.0, 0.0],
        "offset_mm": [-54.5, 0.0, 44.0],
        "cad_pos_mm": [92.0, 12.0, 10.0],
        "material": MAT_TH3D_ORANGE,
        "notes": "Hinged chute exit flapper; pivots around left M3x20 axis by paddle_deg (0->38->0 deg) when a dropped prize hits.",
    },
    "paddle-cam.stl": {
        "group": "chute",
        "qty": 1,
        "print_to_cad_rot_deg": [90.0, 0.0, 0.0],
        "offset_mm": [0.0, 0.0, 0.0],
        "cad_pos_mm": [37.0, 12.0, 54.0],
        "material": MAT_TH3D_CRIMSON,
        "notes": "Actuates the ESP32 GPIO27 chute microswitch lever when prize-paddle rotates.",
    },
    # --- Gantry Corner Mounts, Pulleys & Trolleys ---
    "front-corner-idler-left.stl": {
        "group": "gantry",
        "qty": 1,
        "print_to_cad_rot_deg": [90.0, 0.0, 0.0],
        "offset_mm": [0.0, 0.0, 0.0],
        "cad_pos_mm": [10.0, 19.0, 500.0],
        "material": MAT_TH3D_CRIMSON,
        "notes": "Front-left top rail idler bracket holding front GT2 depth belt pulley.",
    },
    "front-corner-idler-right.stl": {
        "group": "gantry",
        "qty": 1,
        "print_to_cad_rot_deg": [90.0, 0.0, 0.0],
        "offset_mm": [0.0, 0.0, 0.0],
        "cad_pos_mm": [410.0, 19.0, 500.0],
        "material": MAT_TH3D_CRIMSON,
        "notes": "Front-right top rail idler bracket holding front GT2 depth belt pulley.",
    },
    "rear-corner-motor-left.stl": {
        "group": "gantry",
        "qty": 1,
        "print_to_cad_rot_deg": [90.0, 0.0, 0.0],
        "offset_mm": [0.0, 0.0, 0.0],
        "cad_pos_mm": [10.0, 405.0, 500.0],
        "material": MAT_TH3D_CRIMSON,
        "notes": "Rear-left top rail motor mount for dual-Z depth stepper.",
    },
    "rear-corner-motor-right.stl": {
        "group": "gantry",
        "qty": 1,
        "print_to_cad_rot_deg": [90.0, 0.0, 0.0],
        "offset_mm": [0.0, 0.0, 0.0],
        "cad_pos_mm": [410.0, 405.0, 500.0],
        "material": MAT_TH3D_CRIMSON,
        "notes": "Rear-right top rail motor mount for dual-Z depth stepper.",
    },
    "trolley-left.stl": {
        "group": "gantry",
        "qty": 1,
        "print_to_cad_rot_deg": [0.0, 0.0, 0.0],
        "offset_mm": [-185.0, 0.0, -52.0],
        "cad_pos_mm": [30.0, 191.5, 458.0],
        "material": MAT_TH3D_CRIMSON,
        "notes": "Left X-beam gantry trolley riding on left 2040 top rail; translates in D with gantry.",
    },
    "trolley-right.stl": {
        "group": "gantry",
        "qty": 1,
        "print_to_cad_rot_deg": [0.0, 0.0, 0.0],
        "offset_mm": [185.0, 0.0, -52.0],
        "cad_pos_mm": [400.0, 191.5, 458.0],
        "material": MAT_TH3D_CRIMSON,
        "notes": "Right X-beam gantry trolley riding on right 2040 top rail; translates in D with gantry.",
    },
    "gt2-20t-pulley.stl": {
        "group": "gantry",
        "qty": 3,
        "print_to_cad_rot_deg": [90.0, 0.0, 0.0],
        "offset_mm": [0.0, 0.0, 0.0],
        "cad_pos_mm": [10.0, 19.0, 528.0],
        "material": MAT_ALU_SILVER,
        "notes": "GT2 20-tooth timing pulley (16 mm OD x 13.5 mm wide). Used on dual-Z/X drive and idler corners.",
    },
    # --- X Carriage & Hoist ---
    "carriage.stl": {
        "group": "carriage",
        "qty": 1,
        "print_to_cad_rot_deg": [-90.0, 0.0, 0.0],
        "offset_mm": [0.0, -10.0, 0.0],
        "cad_pos_mm": [215.0, 191.5, 510.0],
        "material": MAT_TH3D_CRIMSON,
        "notes": "Main X-carriage riding on 2020 gantry beam; carries hoist NEMA-17 stepper and spool outrigger.",
    },
    "carriage-belt-clamp.stl": {
        "group": "carriage",
        "qty": 1,
        "print_to_cad_rot_deg": [-90.0, 0.0, 0.0],
        "offset_mm": [0.0, -24.0, 14.0],
        "cad_pos_mm": [215.0, 167.5, 524.0],
        "material": MAT_TH3D_ORANGE,
        "notes": "Split X-belt clamp cap seated on carriage front.",
    },
    "hoist-outrigger.stl": {
        "group": "carriage",
        "qty": 1,
        "print_to_cad_rot_deg": [0.0, 0.0, 90.0],
        "offset_mm": [0.0, -22.0, 12.0],
        "cad_pos_mm": [215.0, 169.5, 522.0],
        "material": MAT_TH3D_CRIMSON,
        "notes": "Front bearing bracket holding the F695-2RS hoist spool outboard bearing.",
    },
    "hoist-spool.stl": {
        "group": "carriage",
        "qty": 1,
        "print_to_cad_rot_deg": [90.0, 0.0, 0.0],
        "offset_mm": [0.0, -12.0, 28.0],
        "cad_pos_mm": [215.0, 179.5, 538.0],
        "material": MAT_PETG_DARK,
        "notes": "36 mm OD x 28.4 mm dual-belt hoist drum; rotates around CAD X axis by spool_rad (= y / 18.0 rad).",
    },
    # --- Articulating 3-Finger Claw (pendulum pivot at yoke top = (X_claw, D_claw, 456.0 - y)) ---
    "claw-yoke.stl": {
        "group": "claw",
        "qty": 1,
        "print_to_cad_rot_deg": [0.0, 0.0, 0.0],
        "offset_mm": [0.0, 0.0, -52.0],
        "cad_pos_mm": [215.0, 191.5, 404.0],
        "material": MAT_CLAW_AMBER,
        "notes": "Right-side up in print STL (circular flange z=0 bolts to claw-cage top, belt anchor tabs z=52 at yoke top = 456 - y). Houses claw NEMA-17 stepper.",
    },
    "claw-cage.stl": {
        "group": "claw",
        "qty": 1,
        "print_to_cad_rot_deg": [0.0, 0.0, 0.0],
        "offset_mm": [0.0, 0.0, -124.0],
        "cad_pos_mm": [215.0, 191.5, 332.0],
        "material": MAT_CLAW_AMBER,
        "notes": "Verified from STL vertices: wide finger-pivot ring (r=39.1) is at z=0 (bottom), bridge flange (r=29.7) is at z=72 (top meeting yoke base at -52). NO flip needed.",
    },
    "claw-nut-carrier.stl": {
        "group": "claw",
        "qty": 1,
        "print_to_cad_rot_deg": [0.0, 0.0, 0.0],
        "offset_mm": [0.0, 0.0, -104.0],
        "cad_pos_mm": [215.0, 191.5, 352.0],
        "material": MAT_TH3D_CRIMSON,
        "notes": "Right-side up (wide 3-arm wings z=16.8 at top, clevis ears z=0 at bottom). Translates vertically by -e (0..8.4 mm) along T8x8 leadscrew.",
    },
    "claw-finger.stl": {
        "group": "claw",
        "qty": 3,
        "print_to_cad_rot_deg": [0.0, -90.0, 0.0],
        "offset_mm": [9.6, 35.0, -35.0],
        "cad_pos_mm": [215.0, 226.5, 297.0],
        "material": MAT_CLAW_AMBER,
        "notes": "Laid flat on side in STL (+X=pivot end, -X=wide curved scoop tip, +Y=outer spine, -Y=inner clevis). rot_y(-90) stands upright facing -Y inward; instance 3x at 120 deg around Z. Pivots 0->28 deg inward as e goes 0->8.4 mm.",
    },
    "claw-link.stl": {
        "group": "claw",
        "qty": 3,
        "print_to_cad_rot_deg": [0.0, -90.0, 0.0],
        "offset_mm": [1.4, 24.0, -13.0],
        "cad_pos_mm": [215.0, 215.5, 319.0],
        "material": MAT_TH3D_CRIMSON,
        "notes": "26.6 mm long connecting link between claw-nut-carrier clevis and claw-finger inner ear. Instance 3x at 120 deg around Z.",
    },
    # --- Electronics Bay & LCD Console ---
    "board-tray.stl": {
        "group": "electronics",
        "qty": 1,
        "print_to_cad_rot_deg": [0.0, 0.0, 0.0],
        "offset_mm": [0.0, 0.0, 0.0],
        "cad_pos_mm": [325.0, 250.0, 20.0],
        "material": MAT_PETG_DARK,
        "notes": "Under-deck mounting tray for TH3D EZBoard V2 on right lower rails.",
    },
    "esp32-holder.stl": {
        "group": "electronics",
        "qty": 1,
        "print_to_cad_rot_deg": [0.0, 0.0, 0.0],
        "offset_mm": [0.0, 0.0, 0.0],
        "cad_pos_mm": [325.0, 125.0, 20.0],
        "material": MAT_PETG_GRAPHITE,
        "notes": "2040-mounted bracket holding the ESP32-WROOM-32 DevKit inside the under-deck bay.",
    },
    "lcd-12864-mount.stl": {
        "group": "lcd",
        "qty": 1,
        "print_to_cad_rot_deg": [0.0, 0.0, 0.0],
        "offset_mm": [0.0, 0.0, 0.0],
        "cad_pos_mm": [320.0, -32.0, 20.0],
        "material": MAT_PETG_DARK,
        "notes": "55-degree tilted front-right arcade bezel for salvaged Ender 3 ST7920 12864 LCD + rotary knob.",
    },
}


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------
def _scan_stl_files() -> dict[str, Path]:
    global _AVAILABLE_FILES
    with _CACHE_LOCK:
        if _AVAILABLE_FILES is None:
            found: dict[str, Path] = {}
            if STL_DIR.is_dir():
                for p in sorted(STL_DIR.glob("*.stl")):
                    if _STL_NAME_RE.fullmatch(p.name) and p.is_file():
                        found[p.name] = p
            _AVAILABLE_FILES = found
        return _AVAILABLE_FILES


def _normalize_stl_name(name: str) -> str:
    """Validate strictly against traversal and return canonical `<name>.stl`."""
    if not isinstance(name, str) or not name:
        raise FileNotFoundError(f"Invalid STL name: {name!r}")
    if "/" in name or "\\" in name or ".." in name or "\x00" in name:
        raise FileNotFoundError(f"Invalid STL path: {name!r}")
    if _STL_NAME_RE.fullmatch(name):
        canonical = name
    elif _STL_STEM_RE.fullmatch(name):
        canonical = f"{name}.stl"
    else:
        raise FileNotFoundError(f"Invalid STL name format: {name!r}")
    files = _scan_stl_files()
    if canonical not in files:
        raise FileNotFoundError(f"Unknown STL part: {name!r}")
    return canonical


def _parse_stl_bounds_fast(raw: bytes, path: Path) -> tuple[list[float], list[list[float]], int]:
    """Compute [size_mm, bounds_mm, triangle_count] fast via numpy binary STL parsing."""
    if len(raw) >= 84:
        tri_count = struct.unpack_from("<I", raw, 80)[0]
        expected_len = 84 + tri_count * 50
        if expected_len == len(raw) and tri_count > 0:
            arr = np.frombuffer(raw, dtype=_BINARY_STL_DTYPE, count=tri_count, offset=84)
            pts = arr["verts"].reshape(-1, 3)
            mn = pts.min(axis=0).astype(float)
            mx = pts.max(axis=0).astype(float)
            size = (mx - mn)
            return (
                [round(float(size[0]), 2), round(float(size[1]), 2), round(float(size[2]), 2)],
                [
                    [round(float(mn[0]), 2), round(float(mn[1]), 2), round(float(mn[2]), 2)],
                    [round(float(mx[0]), 2), round(float(mx[1]), 2), round(float(mx[2]), 2)],
                ],
                int(tri_count),
            )
    # Fallback for ASCII or non-standard STL headers
    import trimesh

    mesh = trimesh.load(path, force="mesh")
    b = mesh.bounds
    e = mesh.extents
    return (
        [round(float(e[0]), 2), round(float(e[1]), 2), round(float(e[2]), 2)],
        [
            [round(float(b[0, 0]), 2), round(float(b[0, 1]), 2), round(float(b[0, 2]), 2)],
            [round(float(b[1, 0]), 2), round(float(b[1, 1]), 2), round(float(b[1, 2]), 2)],
        ],
        int(len(mesh.faces)),
    )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
def list_stl_names() -> list[str]:
    """Return sorted list of valid STL filenames in `stl/`."""
    return sorted(_scan_stl_files().keys())


def get_stl_bytes(name: str) -> bytes:
    """Return cached binary STL bytes for `name` (with or without `.stl`).

    Enforces strict whitelist regex `^[a-z0-9_-]+\\.stl$` and verifies the file
    exists inside `stl/`. Raises `FileNotFoundError` on invalid or unknown names.
    """
    canonical = _normalize_stl_name(name)
    with _CACHE_LOCK:
        cached = _STL_BYTES_CACHE.get(canonical)
        if cached is not None:
            return cached
        path = _scan_stl_files()[canonical]
        data = path.read_bytes()
        _STL_BYTES_CACHE[canonical] = data
        return data


def _build_frame_extrusions() -> dict[str, Any]:
    """Parametric layout of the 12x 2040 frame extrusions, gantry beam, deck, acrylic & electronics."""
    # 12x 2040 aluminum V-slot members (all 420 mm donor extrusions):
    #   - 4 corner vertical uprights at X={10, 410}, D={20, 400}, Z=[60, 480] (length 420 mm)
    #   - 2 lower side rails along D at X={10, 410}, Z=[20, 60] (deck sits flat at Z=60..64)
    #   - 2 lower cross beams along X at D={135, 295}, Z=[20, 60] (support PSU & board tray)
    #   - 2 top side rails along D at X={10, 410}, Z=[480, 500] (gantry trolley rails)
    #   - 2 top front/rear cross beams along X at D={20, 400}, Z=[480, 500]
    members_2040 = [
        # 4 vertical corner uprights (20 x 40 x 420)
        {"id": "upright_fl", "profile_mm": [20.0, 40.0], "length_mm": 420.0, "axis": "z", "center_mm": [10.0, 20.0, 270.0], "size_mm": [20.0, 40.0, 420.0]},
        {"id": "upright_fr", "profile_mm": [20.0, 40.0], "length_mm": 420.0, "axis": "z", "center_mm": [410.0, 20.0, 270.0], "size_mm": [20.0, 40.0, 420.0]},
        {"id": "upright_rl", "profile_mm": [20.0, 40.0], "length_mm": 420.0, "axis": "z", "center_mm": [10.0, 400.0, 270.0], "size_mm": [20.0, 40.0, 420.0]},
        {"id": "upright_rr", "profile_mm": [20.0, 40.0], "length_mm": 420.0, "axis": "z", "center_mm": [410.0, 400.0, 270.0], "size_mm": [20.0, 40.0, 420.0]},
        # 2 lower side rails (20 x 40 x 420) supporting deck at Z=60
        {"id": "lower_side_l", "profile_mm": [20.0, 40.0], "length_mm": 420.0, "axis": "d", "center_mm": [10.0, 210.0, 40.0], "size_mm": [20.0, 420.0, 40.0]},
        {"id": "lower_side_r", "profile_mm": [20.0, 40.0], "length_mm": 420.0, "axis": "d", "center_mm": [410.0, 210.0, 40.0], "size_mm": [20.0, 420.0, 40.0]},
        # 2 lower interior cross beams (40 x 20 x 420, trimmed visually inside uprights 380 mm span)
        {"id": "lower_cross_f", "profile_mm": [20.0, 40.0], "length_mm": 380.0, "axis": "x", "center_mm": [210.0, 145.0, 40.0], "size_mm": [380.0, 40.0, 20.0]},
        {"id": "lower_cross_r", "profile_mm": [20.0, 40.0], "length_mm": 380.0, "axis": "x", "center_mm": [210.0, 295.0, 40.0], "size_mm": [380.0, 40.0, 20.0]},
        # 2 top side rails (20 x 40 x 420)
        {"id": "top_side_l", "profile_mm": [20.0, 40.0], "length_mm": 420.0, "axis": "d", "center_mm": [10.0, 210.0, 490.0], "size_mm": [40.0, 420.0, 20.0]},
        {"id": "top_side_r", "profile_mm": [20.0, 40.0], "length_mm": 420.0, "axis": "d", "center_mm": [410.0, 210.0, 490.0], "size_mm": [40.0, 420.0, 20.0]},
        # 2 top front/rear cross beams (20 x 40 x 420)
        {"id": "top_cross_f", "profile_mm": [20.0, 40.0], "length_mm": 420.0, "axis": "x", "center_mm": [210.0, 10.0, 490.0], "size_mm": [420.0, 20.0, 40.0]},
        {"id": "top_cross_r", "profile_mm": [20.0, 40.0], "length_mm": 420.0, "axis": "x", "center_mm": [210.0, 410.0, 490.0], "size_mm": [420.0, 20.0, 40.0]},
    ]
    for m in members_2040:
        m["material"] = MAT_ALU_BLACK

    # 15 addressable EZNeo WS2812B LEDs lining the upper interior frame (front + left + right)
    ezneo_leds: list[list[float]] = []
    for i in range(7):
        ezneo_leds.append([round(45.0 + i * 55.0, 1), 24.0, 474.0])
    for i in range(4):
        ezneo_leds.append([28.0, round(85.0 + i * 85.0, 1), 474.0])
        ezneo_leds.append([392.0, round(85.0 + i * 85.0, 1), 474.0])

    return {
        "members_2040": members_2040,
        "gantry_beam_2020": {
            "id": "gantry_x_beam",
            "profile_mm": [20.0, 20.0],
            "length_mm": 345.0,
            "axis": "x",
            "center_mm": [215.0, 191.5, 510.0],
            "size_mm": [345.0, 20.0, 20.0],
            "material": MAT_ALU_BLACK,
            "moves_with": "d",
        },
        "deck_tiles": [
            {"id": "deck_fl", "stl": "deck-front-left.stl", "center_mm": [112.5, 110.2, 62.0], "size_mm": [205.0, 210.0, 4.0], "top_z_mm": 64.0, "has_chute_cutout": True},
            {"id": "deck_fr", "stl": "deck-front-right.stl", "center_mm": [317.5, 110.2, 62.0], "size_mm": [205.0, 210.0, 4.0], "top_z_mm": 64.0, "has_chute_cutout": False},
            {"id": "deck_rl", "stl": "deck-rear-left.stl", "center_mm": [112.5, 320.2, 62.0], "size_mm": [205.0, 210.0, 4.0], "top_z_mm": 64.0, "has_chute_cutout": False},
            {"id": "deck_rr", "stl": "deck-rear-right.stl", "center_mm": [317.5, 320.2, 62.0], "size_mm": [205.0, 210.0, 4.0], "top_z_mm": 64.0, "has_chute_cutout": False},
        ],
        "acrylic_windows": [
            {"id": "window_left", "center_mm": [1.5, 210.0, 267.0], "size_mm": [3.0, 406.0, 406.0], "material": MAT_ACRYLIC_SMOKED},
            {"id": "window_right", "center_mm": [418.5, 210.0, 267.0], "size_mm": [3.0, 406.0, 406.0], "material": MAT_ACRYLIC_SMOKED},
            {"id": "window_front", "center_mm": [210.0, 1.5, 267.0], "size_mm": [406.0, 3.0, 406.0], "material": MAT_ACRYLIC_SMOKED},
            {"id": "window_rear_optional", "center_mm": [210.0, 418.5, 267.0], "size_mm": [406.0, 3.0, 406.0], "material": {**MAT_ACRYLIC_SMOKED, "opacity": 0.08}},
        ],
        "electronics": {
            "psu_24v": {
                "label": "Ender 3 Pro 24V Slim PSU",
                "center_mm": [110.0, 240.0, 37.0],
                "size_mm": [115.0, 215.0, 34.0],
                "material": MAT_ALU_SILVER,
            },
            "ezboard_v2": {
                "label": "TH3D EZBoard V2 (STM32F405)",
                "center_mm": [325.0, 250.0, 34.0],
                "size_mm": [76.0, 102.0, 16.0],
                "material": MAT_PCB_GREEN,
            },
            "esp32_wroom": {
                "label": "ESP32-WROOM-32 DevKit",
                "center_mm": [325.0, 125.0, 32.0],
                "size_mm": [55.0, 28.0, 12.0],
                "material": MAT_ESP32_DARK,
            },
            "lcd_12864": {
                "label": "Ender 3 ST7920 12864 LCD",
                "center_mm": [320.0, -35.0, 58.0],
                "pcb_size_mm": [93.0, 70.0, 10.0],
                "screen_size_mm": [74.0, 42.0],
                "tilt_deg": 55.0,
                "resolution_px": [128, 64],
                "material": MAT_PCB_GREEN,
            },
        },
        "steppers_nema17": [
            {"id": "motor_d_left", "center_mm": [10.0, 426.0, 514.0], "size_mm": [42.0, 34.0, 42.0], "material": MAT_STEPPER_BLACK, "moves_with": "static"},
            {"id": "motor_d_right", "center_mm": [410.0, 426.0, 514.0], "size_mm": [42.0, 34.0, 42.0], "material": MAT_STEPPER_BLACK, "moves_with": "static"},
            {"id": "motor_x_trolley", "center_mm": [12.0, 191.5, 526.0], "size_mm": [34.0, 42.0, 42.0], "material": MAT_STEPPER_BLACK, "moves_with": "d"},
            {"id": "motor_y_hoist", "center_mm": [215.0, 210.5, 534.0], "size_mm": [42.0, 34.0, 42.0], "material": MAT_STEPPER_BLACK, "moves_with": "xd"},
            {"id": "motor_e_claw", "center_mm": [215.0, 191.5, 422.0], "size_mm": [42.0, 42.0, 34.0], "material": MAT_STEPPER_BLACK, "moves_with": "claw"},
        ],
        "ezneo_leds_mm": ezneo_leds,
    }


def _build_manifest() -> dict[str, Any]:
    files = _scan_stl_files()
    parts: dict[str, Any] = {}
    for name, path in files.items():
        raw = get_stl_bytes(name)
        size_mm, bounds_mm, tri_count = _parse_stl_bounds_fast(raw, path)
        spec = _PART_SPECS.get(name, {})
        parts[name] = {
            "filename": name,
            "url": f"/api/v1/stl/{name}",
            "size_mm": size_mm,
            "bounds_mm": bounds_mm,
            "triangles": tri_count,
            "print_to_cad_rot_deg": list(spec.get("print_to_cad_rot_deg", [0.0, 0.0, 0.0])),
            "offset_mm": list(spec.get("offset_mm", [0.0, 0.0, 0.0])),
            "cad_pos_mm": list(spec.get("cad_pos_mm", [0.0, 0.0, 0.0])),
            "group": spec.get("group", "misc"),
            "qty": int(spec.get("qty", 1)),
            "material": dict(spec.get("material", MAT_PETG_DARK)),
            "notes": spec.get("notes", ""),
        }

    return {
        "version": "1.0",
        "title": "NecroClaw 3D Asset Manifest",
        "stl_url_prefix": "/api/v1/stl/",
        "stl_count": len(parts),
        "coordinate_system": {
            "units": "mm",
            "cad_axes": "Right-handed Z-up: +X right, +D/+Y_cad depth into cabinet, +Z up",
            "threejs_axes": "Right-handed Y-up: +X right, +Y up, +Z toward viewer (front of machine)",
            "cad_to_threejs": {
                "formula": "three = [(cad_x - 210.0) * s, cad_z * s, -(cad_d - 210.0) * s]",
                "matrix_note": "Proper rotation Rx(-90 deg), det=+1 (no mirroring, preserves outward normals).",
                "recommended_scale": 0.01,
                "origin_cad_mm": MACHINE_CENTER_CAD,
            },
            "machine_envelope_mm": {
                "width_x": MACHINE_WIDTH_X,
                "depth_d": MACHINE_DEPTH_D,
                "height_z": MACHINE_HEIGHT_Z,
                "width_with_motors_x": 450.0,
            },
            "travel_mm": {
                "x": [0.0, TRAVEL_X_MAX],
                "d": [0.0, TRAVEL_D_MAX],
                "y": [0.0, TRAVEL_Y_MAX],
                "e": [0.0, TRAVEL_E_MAX],
            },
            "claw_world": {
                "x_base_mm": CLAW_X_BASE,
                "d_base_mm": CLAW_D_BASE,
                "deck_top_z_mm": DECK_TOP_Z,
                "gantry_z_mm": GANTRY_Z,
                "yoke_home_top_z_mm": CLAW_YOKE_HOME_TOP_Z,
                "finger_open_deg": 0.0,
                "finger_closed_deg": 28.0,
                "spool_radius_mm": 18.0,
                "leadscrew_lead_mm": 8.0,
                "finger_pivot_radius_mm": 35.0,
                "finger_count": 3,
                "link_length_mm": 26.59,
            },
            "keepouts": {
                "chute_x_max_mm": CHUTE_KEEP_X,
                "chute_d_max_mm": CHUTE_KEEP_D,
                "front_window_min_d_mm": FRONT_MIN_D,
                "chute_world_x_mm": CHUTE_WORLD_X,
                "chute_world_d_mm": CHUTE_WORLD_D,
                "chute_z_range_mm": CHUTE_Z_RANGE,
                "chute_shelf_world_x_mm": CHUTE_SHELF_X,
                "chute_shelf_z_mm": CHUTE_SHELF_Z,
            },
        },
        "parts": parts,
        "frame_extrusions": _build_frame_extrusions(),
    }


def get_manifest_dict() -> dict[str, Any]:
    """Return a JSON-serializable copy of the NecroClaw 3D simulator asset manifest."""
    global _MANIFEST_CACHE
    with _CACHE_LOCK:
        if _MANIFEST_CACHE is None:
            _MANIFEST_CACHE = _build_manifest()
        return copy.deepcopy(_MANIFEST_CACHE)


if __name__ == "__main__":
    import time

    t0 = time.perf_counter()
    manifest = get_manifest_dict()
    elapsed = time.perf_counter() - t0
    print(
        f"NecroClaw manifest ready: {manifest['stl_count']} STLs, "
        f"{len(manifest['frame_extrusions']['members_2040'])}x 2040 extrusions, "
        f"built in {elapsed * 1000:.1f} ms"
    )
