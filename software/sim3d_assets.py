#!/usr/bin/env python3
"""STEP-verified STL asset pipeline and kinematic manifest for the NecroClaw 3D simulator.

Serves the 34 repaired, watertight, flat-oriented binary STLs from `../stl/` with:
  - Strict filename whitelist validation (prevents path traversal).
  - In-memory byte caching for fast `/api/v1/stl/<part_name>` HTTP responses.
  - Fast numpy binary STL bounding-box parsing (~20 ms across all 34 STLs; ASCII fallback via trimesh).
  - Sub-millimeter STEP-locked assembly transforms (`cad/claw-machine.step`, extracted via
    `tools/extract_step_truth.py` across all 24 proper SO(3) 90-degree rotations).
  - Exact intrinsic uppercase `'XYZ'` Euler degrees matching Three.js `rotation.set(rx, ry, rz, 'XYZ')`.
  - Complete `instances`, `step_reference` (incl. 4-bar claw linkage pins), and
    `hardware_kinematics` (12x 2040 extrusions, 2020 gantry beam, 9x V-slot wheels,
    7x F695-2RS bearings, 3x GT2-20T pulleys, 5x NEMA-17 steppers, M5 bolts, T8 drivetrain,
    and closed-loop GT2 belts).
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
TOY_STL_DIR = STL_DIR / "toys"

# Strict basename whitelist: lowercase ASCII, digits, underscores, hyphens, ending in .stl
_STL_NAME_RE = re.compile(r"^[a-z0-9_-]+\.stl$")
_STL_STEM_RE = re.compile(r"^[a-z0-9_-]+$")
_TOY_STL_NAME_RE = re.compile(r"^toy-[a-z0-9_-]+\.stl$")
_TOY_STL_STEM_RE = re.compile(r"^toy-[a-z0-9_-]+$")
_BINARY_STL_DTYPE = np.dtype(
    [("normal", "<f4", 3), ("verts", "<f4", (3, 3)), ("attr", "<u2")]
)

# Thread-safe caches (RLock because _build_manifest calls get_stl_bytes)
_CACHE_LOCK = threading.RLock()
_AVAILABLE_FILES: dict[str, Path] | None = None
_STL_BYTES_CACHE: dict[str, bytes] = {}
_TOY_STL_BYTES_CACHE: dict[str, bytes] = {}
_MANIFEST_CACHE: dict[str, Any] | None = None

_TOY_STL_KIND_PREFIXES: tuple[tuple[str, str], ...] = (
    ("toy-gachapon", "gachapon"),
    ("toy-chrome-skull", "chrome_skull"),
    ("toy-silk-spool", "silk_spool"),
    ("toy-zombie-duck", "zombie_duck"),
    ("toy-mystery-cube", "mystery_cube"),
    ("toy-trophy", "trophy"),
    ("toy-plush-octopus", "plush_octopus"),
    ("toy-maker-loot-box", "maker_loot_box"),
)

# ---------------------------------------------------------------------------
# Machine coordinate constants (CAD right-handed Z-up, mm)
# Matches cad/claw-machine.step, ezboard_pins.h & necroclaw_machine.py
# ---------------------------------------------------------------------------
MACHINE_WIDTH_X = 430.0  # Frame outer X=[5..425] (side rails X=[10..30] & [400..420], fascia/clips to 427)
MACHINE_DEPTH_D = 460.0  # Frame outer D=[-15..445]
MACHINE_HEIGHT_Z = 595.0
MACHINE_CENTER_CAD = [215.0, 215.0, 0.0]

TRAVEL_X_MAX = 246.0
TRAVEL_D_MAX = 255.0
TRAVEL_Y_MAX = 220.0
TRAVEL_E_MAX = 8.8

# Runtime coordinate mapping aligned with necroclaw_machine.py & STEP home reference
CLAW_X_BASE = 92.0
CLAW_D_BASE = 64.0
DECK_TOP_Z = 64.0
GANTRY_Z = 510.0
CLAW_YOKE_HOME_TOP_Z = 460.0  # Exact STEP yoke top Z=460.0 (claw_yoke Z=[408..460])

# STEP reference configuration where all STEP coordinates in `instances` / `hardware_kinematics` were captured
STEP_REF_CLAW_X = 215.0
STEP_REF_CLAW_D = 185.0
STEP_REF_GANTRY_D = 215.0
STEP_REF_YOKE_TOP_Z = 460.0

CHUTE_KEEP_X = 160.0
CHUTE_KEEP_D = 140.0
FRONT_MIN_D = 10.0
CHUTE_WORLD_X = [37.0, 147.0]
CHUTE_WORLD_D = [5.2, 125.0]
CHUTE_Z_RANGE = [64.0, 124.0]
CHUTE_SHELF_X = [147.0, 172.0]
CHUTE_SHELF_Z = [64.0, 72.0]

# Exact parent anchor origins in STEP world space (mm)
#   pos_mm of every instance is expressed relative to its `parent` anchor origin!
PARENT_ORIGINS_STEP_MM: dict[str, list[float]] = {
    "frame": [0.0, 0.0, 0.0],
    "deck": [0.0, 0.0, 0.0],
    "fascia": [0.0, 0.0, 0.0],
    "chute": [0.0, 0.0, 0.0],
    "electronics": [0.0, 0.0, 0.0],
    "lcd": [0.0, 0.0, 0.0],
    "paddle": [45.0, 18.4, 60.0],  # M3x20 pivot hinge on left side of prize-paddle
    "gantry": [0.0, STEP_REF_GANTRY_D, 0.0],  # Moves in D with gantry
    "carriage": [STEP_REF_CLAW_X, STEP_REF_GANTRY_D, 0.0],  # Moves in (X, D)
    "hoist_spool": [203.0, 182.8, 572.5],  # Child of carriage (shaft axis [0, 1, 0])
    "claw_body": [STEP_REF_CLAW_X, STEP_REF_CLAW_D, STEP_REF_YOKE_TOP_Z],  # Pendulum pivot at yoke top
    "nut_carrier": [STEP_REF_CLAW_X, STEP_REF_CLAW_D, 356.79],  # Child of claw_body; translates +e along +Z
    "finger_0": [STEP_REF_CLAW_X, STEP_REF_CLAW_D + 32.864, 341.362],
    "finger_1": [STEP_REF_CLAW_X - 28.461, STEP_REF_CLAW_D - 16.432, 341.362],
    "finger_2": [STEP_REF_CLAW_X + 28.461, STEP_REF_CLAW_D - 16.432, 341.362],
    "link_0": [STEP_REF_CLAW_X, STEP_REF_CLAW_D + 16.648, 356.79],
    "link_1": [STEP_REF_CLAW_X - 14.418, STEP_REF_CLAW_D - 8.324, 356.79],
    "link_2": [STEP_REF_CLAW_X + 14.418, STEP_REF_CLAW_D - 8.324, 356.79],
}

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
MAT_BRASS = {"color": "#cfa042", "metalness": 0.90, "roughness": 0.28, "opacity": 1.0}
MAT_DECK_SLATE = {"color": "#313640", "metalness": 0.16, "roughness": 0.64, "opacity": 1.0}
MAT_ACRYLIC_SMOKED = {"color": "#9ec8dc", "metalness": 0.0, "roughness": 0.03, "opacity": 1.0}
MAT_PCB_GREEN = {"color": "#1b5e36", "metalness": 0.18, "roughness": 0.52, "opacity": 1.0}
MAT_ESP32_DARK = {"color": "#1a202c", "metalness": 0.22, "roughness": 0.48, "opacity": 1.0}
MAT_STEPPER_BLACK = {"color": "#17191d", "metalness": 0.42, "roughness": 0.45, "opacity": 1.0}
MAT_RUBBER_FOOT = {"color": "#1b1d21", "metalness": 0.04, "roughness": 0.86, "opacity": 1.0}
MAT_BELT_RUBBER = {"color": "#181a1f", "metalness": 0.05, "roughness": 0.82, "opacity": 1.0}

# ---------------------------------------------------------------------------
# STEP-Verified Per-Part Metadata for ALL 34 STLs in `stl/`
#
# Conventions:
#   - Every STL in `stl/` is centered at (0, 0) in XY with minZ = 0.0 in print orientation.
#   - `rot_deg`: Intrinsic uppercase 'XYZ' Euler degrees applied to the mesh centered at
#     its bbox midpoint (0, 0, dz/2) -> Three.js `mesh.rotation.set(rx, ry, rz, 'XYZ')`.
#   - `pos_mm`: Mesh bbox-center coordinate relative to its `parent` anchor origin in
#     `step_reference.parent_origins_mm` (mm, CAD Z-up).
#   - Legacy single-instance keys (`print_to_cad_rot_deg`, `offset_mm`, `cad_pos_mm`) are
#     kept synchronized with `instances[0]` for backwards compatibility.
# ---------------------------------------------------------------------------
_PART_SPECS: dict[str, dict[str, Any]] = {
    # --- Frame, Feet & Window Clips ---
    "foot.stl": {
        "group": "frame",
        "qty": 4,
        "material": MAT_RUBBER_FOOT,
        "instances": [
            {"pos_mm": [20.0, 25.0, 10.0], "rot_deg": [0.0, 0.0, 180.0], "parent": "frame"},
            {"pos_mm": [20.0, 405.0, 10.0], "rot_deg": [0.0, 0.0, 180.0], "parent": "frame"},
            {"pos_mm": [410.0, 25.0, 10.0], "rot_deg": [0.0, 0.0, 180.0], "parent": "frame"},
            {"pos_mm": [410.0, 405.0, 10.0], "rot_deg": [0.0, 0.0, 180.0], "parent": "frame"},
        ],
        "notes": "4x rubberized feet resting flush on Z=0.0 under the 4 corner 2040 uprights (STEP rms 6.81mm, extErr 0.00mm).",
    },
    "base-bracket.stl": {
        "group": "frame",
        "qty": 4,
        "material": MAT_TH3D_CRIMSON,
        "instances": [
            {"pos_mm": [50.0, 160.0, 38.0], "rot_deg": [0.0, 0.0, 0.0], "parent": "frame"},
            {"pos_mm": [50.0, 360.0, 38.0], "rot_deg": [0.0, 0.0, 0.0], "parent": "frame"},
            {"pos_mm": [380.0, 160.0, 38.0], "rot_deg": [0.0, 0.0, 180.0], "parent": "frame"},
            {"pos_mm": [380.0, 360.0, 38.0], "rot_deg": [0.0, 0.0, 180.0], "parent": "frame"},
        ],
        "notes": "4x inside L-brackets tying lower side rails to lower cross beams (STEP extErr 0.00mm).",
    },
    "window-clip-lower.stl": {
        "group": "frame",
        "qty": 4,
        "material": MAT_PETG_DARK,
        "instances": [
            {"pos_mm": [6.5, 38.0, 44.0], "rot_deg": [0.0, 90.0, 0.0], "parent": "frame"},
            {"pos_mm": [6.5, 395.0, 44.0], "rot_deg": [0.0, 90.0, 0.0], "parent": "frame"},
            {"pos_mm": [423.5, 38.0, 44.0], "rot_deg": [180.0, -90.0, 0.0], "parent": "frame"},
            {"pos_mm": [423.5, 395.0, 44.0], "rot_deg": [180.0, -90.0, 0.0], "parent": "frame"},
        ],
        "notes": "4x lower side acrylic retaining clips (STEP Z=[24..64], extErr 0.00mm).",
    },
    "window-clip-upper.stl": {
        "group": "frame",
        "qty": 4,
        "material": MAT_PETG_DARK,
        "instances": [
            {"pos_mm": [6.5, 38.0, 475.5], "rot_deg": [0.0, 90.0, 0.0], "parent": "frame"},
            {"pos_mm": [6.5, 395.0, 475.5], "rot_deg": [0.0, 90.0, 0.0], "parent": "frame"},
            {"pos_mm": [423.5, 38.0, 475.5], "rot_deg": [180.0, -90.0, 0.0], "parent": "frame"},
            {"pos_mm": [423.5, 395.0, 475.5], "rot_deg": [180.0, -90.0, 0.0], "parent": "frame"},
        ],
        "notes": "4x upper side acrylic retaining clips (STEP Z=[453..498], extErr 0.00mm).",
    },
    "front-window-clip.stl": {
        "group": "frame",
        "qty": 2,
        "material": MAT_PETG_DARK,
        "instances": [
            {"pos_mm": [120.0, -5.65, 475.0], "rot_deg": [-180.0, 0.0, 180.0], "parent": "frame"},
            {"pos_mm": [310.0, -5.65, 475.0], "rot_deg": [-180.0, 0.0, 180.0], "parent": "frame"},
        ],
        "notes": "2x front acrylic upper clips (STEP Z=[470..480], extErr 0.00mm).",
    },
    # --- Deck ---
    "deck-front-left.stl": {
        "group": "deck",
        "qty": 1,
        "material": MAT_DECK_SLATE,
        "instances": [
            {"pos_mm": [112.5, 110.0, 62.0], "rot_deg": [0.0, 0.0, 0.0], "parent": "deck"},
        ],
        "notes": "Exact STEP rms=0.000mm. X=[10..215], D=[5..215], Z=[60..64], chute cutout.",
    },
    "deck-front-right.stl": {
        "group": "deck",
        "qty": 1,
        "material": MAT_DECK_SLATE,
        "instances": [
            {"pos_mm": [317.5, 110.0, 62.0], "rot_deg": [0.0, 0.0, 0.0], "parent": "deck"},
        ],
        "notes": "Exact STEP rms=0.000mm. X=[215..420], D=[5..215], Z=[60..64].",
    },
    "deck-rear-left.stl": {
        "group": "deck",
        "qty": 1,
        "material": MAT_DECK_SLATE,
        "instances": [
            {"pos_mm": [112.5, 320.0, 62.0], "rot_deg": [0.0, 0.0, 0.0], "parent": "deck"},
        ],
        "notes": "Exact STEP rms=0.000mm. X=[10..215], D=[215..425], Z=[60..64].",
    },
    "deck-rear-right.stl": {
        "group": "deck",
        "qty": 1,
        "material": MAT_DECK_SLATE,
        "instances": [
            {"pos_mm": [317.5, 320.0, 62.0], "rot_deg": [0.0, 0.0, 0.0], "parent": "deck"},
        ],
        "notes": "Exact STEP rms=0.000mm. X=[215..420], D=[215..425], Z=[60..64].",
    },
    "deck-pillars.stl": {
        "group": "deck",
        "qty": 1,
        "material": MAT_PETG_GRAPHITE,
        "instances": [
            {"pos_mm": [215.0, 260.0, 40.0], "rot_deg": [0.0, 0.0, 180.0], "parent": "deck"},
        ],
        "notes": "Exact STEP rms=0.000mm. 2-pillar pack supporting center deck seam (Z=[20..60]).",
    },
    # --- Fascia ---
    "front-fascia-left.stl": {
        "group": "fascia",
        "qty": 1,
        "material": MAT_PETG_DARK,
        "instances": [
            {"pos_mm": [122.5, 5.25, 40.0], "rot_deg": [-90.0, 0.0, -90.0], "parent": "fascia"},
        ],
        "notes": "Exact STEP X=[10..235], D=[-1.5..12.0], Z=[0..80], extErr=0.00mm.",
    },
    "front-fascia-right.stl": {
        "group": "fascia",
        "qty": 1,
        "material": MAT_PETG_DARK,
        "instances": [
            {"pos_mm": [317.5, 5.25, 40.0], "rot_deg": [-90.0, 0.0, -90.0], "parent": "fascia"},
        ],
        "notes": "Exact STEP X=[215..420], D=[-1.5..12.0], Z=[0..80], extErr=0.00mm.",
    },
    # --- Prize Chute & Paddle ---
    "prize-chute.stl": {
        "group": "chute",
        "qty": 1,
        "material": MAT_PETG_GRAPHITE,
        "instances": [
            {"pos_mm": [104.5, 67.6, 63.0], "rot_deg": [0.0, 0.0, 0.0], "parent": "chute"},
        ],
        "notes": "Exact fit against deck-front-left cutout: X=[37..147], D=[5.2..125], ramp/deck Z=64, shelf X=[147..172] Z=[64..72], wall top Z=124. Center Z=63.0 spans Z=[2..124].",
    },
    "prize-paddle.stl": {
        "group": "chute",
        "qty": 1,
        "material": MAT_TH3D_ORANGE,
        "instances": [
            # Pivot origin at [45.0, 18.4, 60.0] -> STEP center [100.5, 18.4, 40.1], Z=[15.0..65.2]
            {"pos_mm": [55.5, 0.0, -19.9], "rot_deg": [0.0, 0.0, 0.0], "parent": "paddle"},
        ],
        "notes": "Swings around left M3x20 hinge [45.0, 18.4, 60.0] by paddle_deg (0->38->0 deg) when a dropped prize exits chute.",
    },
    "paddle-cam.stl": {
        "group": "chute",
        "qty": 1,
        "material": MAT_TH3D_CRIMSON,
        "instances": [
            # STEP center [154.0, 18.4, 62.9], child of paddle so it rotates with paddle_deg
            {"pos_mm": [109.0, 0.0, 2.9], "rot_deg": [90.0, 0.0, 0.0], "parent": "paddle"},
        ],
        "notes": "Right-end cam triggering GPIO27 endstop microswitch at [160, 18.4, 50.7] when paddle swings.",
    },
    # --- Gantry Corner Mounts, Trolleys & Pulleys ---
    "front-corner-idler-left.stl": {
        "group": "gantry",
        "qty": 1,
        "material": MAT_TH3D_CRIMSON,
        "instances": [
            {"pos_mm": [51.0, 20.164, 499.0], "rot_deg": [0.0, 90.0, 0.0], "parent": "frame"},
        ],
        "notes": "Exact STEP X=[30..72], Z=[440..558]. Carries left front F695-2RS depth idlers at [43/47, 9/19, 549.3].",
    },
    "front-corner-idler-right.stl": {
        "group": "gantry",
        "qty": 1,
        "material": MAT_TH3D_CRIMSON,
        "instances": [
            {"pos_mm": [379.0, 20.164, 499.0], "rot_deg": [0.0, -90.0, 0.0], "parent": "frame"},
        ],
        "notes": "Exact STEP X=[358..400], Z=[440..558]. Carries right front F695-2RS depth idlers at [383/387, 9/19, 549.3].",
    },
    "rear-corner-motor-left.stl": {
        "group": "gantry",
        "qty": 1,
        "material": MAT_TH3D_CRIMSON,
        "instances": [
            {"pos_mm": [51.0, 410.0, 505.5], "rot_deg": [0.0, 90.0, 0.0], "parent": "frame"},
        ],
        "notes": "Exact STEP X=[30..72], D=[389..431], Z=[440..571], extErr=0.00mm.",
    },
    "rear-corner-motor-right.stl": {
        "group": "gantry",
        "qty": 1,
        "material": MAT_TH3D_CRIMSON,
        "instances": [
            {"pos_mm": [379.0, 410.0, 505.5], "rot_deg": [0.0, -90.0, 0.0], "parent": "frame"},
        ],
        "notes": "Exact STEP X=[358..400], D=[389..431], Z=[440..571], extErr=0.00mm.",
    },
    "trolley-left.stl": {
        "group": "gantry",
        "qty": 1,
        "material": MAT_TH3D_CRIMSON,
        "instances": [
            {"pos_mm": [30.0, 0.0, 524.75], "rot_deg": [180.0, 0.0, 0.0], "parent": "gantry"},
        ],
        "notes": "Exact STEP Z=[458..591.5] (height 133.5mm), X=[-12..72], extErr=0.00mm.",
    },
    "trolley-right.stl": {
        "group": "gantry",
        "qty": 1,
        "material": MAT_TH3D_CRIMSON,
        "instances": [
            {"pos_mm": [400.0, 0.0, 524.75], "rot_deg": [180.0, 0.0, 0.0], "parent": "gantry"},
        ],
        "notes": "Exact STEP Z=[458..591.5] (height 133.5mm), X=[358..442], extErr=0.00mm.",
    },
    "gt2-20t-pulley.stl": {
        "group": "gantry",
        "qty": 3,
        "material": MAT_ALU_SILVER,
        "instances": [
            # All 3 centered on their shaft axes (flange faces [9,235,566], [36,410,549.3], [394,410,549.3])
            {
                "pos_mm": [9.0, 26.75, 566.0],
                "rot_deg": [90.0, 0.0, 0.0],
                "parent": "gantry",
                "shaft_origin_mm": [9.0, 20.0, 566.0],
                "spin_axis_cad": [0.0, -1.0, 0.0],
                "spin_source": "pulley_x_rad",
            },
            {
                "pos_mm": [42.75, 410.0, 549.3],
                "rot_deg": [0.0, 90.0, 0.0],
                "parent": "frame",
                "shaft_origin_mm": [36.0, 410.0, 549.3],
                "spin_axis_cad": [1.0, 0.0, 0.0],
                "spin_source": "pulley_d_rad",
            },
            {
                "pos_mm": [387.25, 410.0, 549.3],
                "rot_deg": [0.0, -90.0, 0.0],
                "parent": "frame",
                "shaft_origin_mm": [394.0, 410.0, 549.3],
                "spin_axis_cad": [1.0, 0.0, 0.0],
                "spin_source": "pulley_d_rad",
            },
        ],
        "notes": "3x GT2-20T pulleys verified from STEP (rev_rms=0.64mm). Wrap in centered shaft-axis pivot so rotation is purely axial (zero tumbling).",
    },
    # --- X Carriage & Hoist ---
    "carriage.stl": {
        "group": "carriage",
        "qty": 1,
        "material": MAT_TH3D_CRIMSON,
        "instances": [
            {"pos_mm": [0.0, 8.0, 530.25], "rot_deg": [-90.0, 0.0, -90.0], "parent": "carriage"},
        ],
        "notes": "Exact STEP upright orientation: Z=[466..594.5] (height 128.5mm), X=[172..258], D=[198..248], extErr=0.00mm.",
    },
    "carriage-belt-clamp.stl": {
        "group": "carriage",
        "qty": 1,
        "material": MAT_TH3D_ORANGE,
        "instances": [
            {"pos_mm": [0.0, 31.8, 559.0], "rot_deg": [-90.0, 0.0, 0.0], "parent": "carriage"},
        ],
        "notes": "Split X-belt clamp cap seated at rear carriage belt channel (STEP X=[205..225], D=[244..248], Z=[555.5..563]).",
    },
    "hoist-outrigger.stl": {
        "group": "carriage",
        "qty": 1,
        "material": MAT_TH3D_CRIMSON,
        "instances": [
            {"pos_mm": [-12.0, -34.0, 572.5], "rot_deg": [-90.0, 0.0, -90.0], "parent": "carriage"},
        ],
        "notes": "Exact STEP X=[172..234], D=[164..198], Z=[559.5..585.5], extErr=0.00mm. Holds front F695-2RS spool bearing at [203,166.5,572.5].",
    },
    "hoist-spool.stl": {
        "group": "carriage",
        "qty": 1,
        "material": MAT_PETG_DARK,
        "instances": [
            {
                "pos_mm": [0.0, 0.0, 0.0],
                "rot_deg": [90.0, 0.0, 0.0],
                "parent": "hoist_spool",
                "shaft_origin_mm": [203.0, 197.0, 572.5],
                "spin_axis_cad": [0.0, 1.0, 0.0],
                "spin_source": "spool_rad",
            },
        ],
        "notes": "Shaft axis [0,1,0] aligned by Rx(+90 deg) inside hoist_spool pivot at [203.0, 182.8, 572.5] (child of carriage). Pure axial spin by spool_rad = y/18.0 paying downward on +X tangent.",
    },
    # --- Articulating 3-Finger Claw (child of claw_body pivot at [215, 185, 460 - y]) ---
    "claw-yoke.stl": {
        "group": "claw",
        "qty": 1,
        "material": MAT_CLAW_AMBER,
        "instances": [
            {"pos_mm": [-0.5, -8.125, -26.0], "rot_deg": [0.0, 0.0, 0.0], "parent": "claw_body"},
        ],
        "notes": "Exact STEP Z=[408..460] (top tabs at yoke pivot Z=460, base flange Z=408 meets claw-cage).",
    },
    "claw-cage.stl": {
        "group": "claw",
        "qty": 1,
        "material": MAT_CLAW_AMBER,
        "instances": [
            {"pos_mm": [0.0, 0.393, -88.0], "rot_deg": [0.0, 0.0, 0.0], "parent": "claw_body"},
        ],
        "notes": "Exact STEP Z=[336..408]. Monolithic top bridge ring (r=23.5..29.6, Z=401..408) meets yoke base; finger forks hang down.",
    },
    "claw-nut-carrier.stl": {
        "group": "claw",
        "qty": 1,
        "material": MAT_TH3D_CRIMSON,
        "instances": [
            {"pos_mm": [0.0, -5.319, 4.8], "rot_deg": [0.0, 0.0, 0.0], "parent": "nut_carrier"},
        ],
        "notes": "Exact STEP Z=[353.19..369.99], extErr=0.00mm. Moves +e UP along T8x2 leadscrew to close fingers.",
    },
    "claw-finger.stl": {
        "group": "claw",
        "qty": 3,
        "material": MAT_CLAW_AMBER,
        "instances": [
            # Local offset relative to pivot bore [r=32.864, z_rel=-118.638] inside each azimuth-rotated finger_i group
            {"pos_mm": [0.0, 8.772, -36.483], "rot_deg": [0.0, -90.0, 0.0], "parent": "finger_0", "azimuth_deg": 0.0},
            {"pos_mm": [0.0, 8.772, -36.483], "rot_deg": [0.0, -90.0, 0.0], "parent": "finger_1", "azimuth_deg": 120.0},
            {"pos_mm": [0.0, 8.772, -36.483], "rot_deg": [0.0, -90.0, 0.0], "parent": "finger_2", "azimuth_deg": 240.0},
        ],
        "notes": "3x curved fingers mounted at exact M3 pivot bore (r=32.864, z=341.362). Rotated by 2D 4-bar linkage solver around local radial tangent (0 -> 36.01 deg closing as e goes 0 -> 8.8 mm).",
    },
    "claw-link.stl": {
        "group": "claw",
        "qty": 3,
        "material": MAT_TH3D_CRIMSON,
        "instances": [
            # Local offset relative to top pin bore [r=16.648, z_rel=-103.210]; pin-to-pin 20.000 mm along +Z (pointing down via rot or angle)
            {"pos_mm": [0.0, 0.0, -10.0], "rot_deg": [0.0, -90.0, 0.0], "parent": "link_0", "azimuth_deg": 0.0},
            {"pos_mm": [0.0, 0.0, -10.0], "rot_deg": [0.0, -90.0, 0.0], "parent": "link_1", "azimuth_deg": 120.0},
            {"pos_mm": [0.0, 0.0, -10.0], "rot_deg": [0.0, -90.0, 0.0], "parent": "link_2", "azimuth_deg": 240.0},
        ],
        "notes": "3x 20.000mm pin-to-pin links connecting nut-carrier clevis (r=16.648, z=356.79+e) to finger inner ear (14.0mm arm).",
    },
    # --- Electronics Bay & LCD Console ---
    "board-tray.stl": {
        "group": "electronics",
        "qty": 1,
        "material": MAT_PETG_DARK,
        "instances": [
            {"pos_mm": [85.0, 260.0, 39.0], "rot_deg": [0.0, 0.0, 0.0], "parent": "electronics"},
        ],
        "notes": "Exact STEP X=[30..140], D=[190..330], Z=[22..56], left under-deck bay, extErr=0.00mm.",
    },
    "esp32-holder.stl": {
        "group": "electronics",
        "qty": 1,
        "material": MAT_PETG_GRAPHITE,
        "instances": [
            {"pos_mm": [165.0, 260.0, 26.0], "rot_deg": [0.0, 0.0, 0.0], "parent": "electronics"},
        ],
        "notes": "NecroClaw accessory bracket mounted beside EZBoard V2 in lower electronics bay.",
    },
    "lcd-12864-mount.stl": {
        "group": "lcd",
        "qty": 1,
        "material": MAT_PETG_DARK,
        "instances": [
            {"pos_mm": [320.0, -35.0, 20.0], "rot_deg": [0.0, 0.0, 0.0], "parent": "lcd"},
        ],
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
            size = mx - mn
            return (
                [round(float(size[0]), 2), round(float(size[1]), 2), round(float(size[2]), 2)],
                [
                    [round(float(mn[0]), 2), round(float(mn[1]), 2), round(float(mn[2]), 2)],
                    [round(float(mx[0]), 2), round(float(mx[1]), 2), round(float(mx[2]), 2)],
                ],
                int(tri_count),
            )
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


def _scan_toy_stl_files() -> dict[str, Path]:
    found: dict[str, Path] = {}
    if TOY_STL_DIR.is_dir():
        for p in sorted(TOY_STL_DIR.glob("toy-*.stl")):
            if _TOY_STL_NAME_RE.fullmatch(p.name) and p.is_file():
                found[p.name] = p
    return found


def _normalize_toy_stl_name(name: str) -> str:
    """Validate strictly against traversal and return canonical `toy-<name>.stl`."""
    if not isinstance(name, str) or not name:
        raise FileNotFoundError(f"Invalid toy STL name: {name!r}")
    if "/" in name or "\\" in name or ".." in name or "\x00" in name:
        raise FileNotFoundError(f"Invalid toy STL path: {name!r}")
    if _TOY_STL_NAME_RE.fullmatch(name):
        canonical = name
    elif _TOY_STL_STEM_RE.fullmatch(name):
        canonical = f"{name}.stl"
    else:
        raise FileNotFoundError(f"Invalid toy STL name format: {name!r}")
    files = _scan_toy_stl_files()
    if canonical not in files:
        raise FileNotFoundError(f"Unknown toy STL part: {name!r}")
    return canonical


def _infer_toy_stl_kind(filename: str) -> str:
    stem = filename[:-4] if filename.endswith(".stl") else filename
    for prefix, kind in _TOY_STL_KIND_PREFIXES:
        if stem == prefix or stem.startswith(f"{prefix}-"):
            return kind
    return stem[4:].replace("-", "_") if stem.startswith("toy-") else stem.replace("-", "_")


def list_toy_stl_names() -> list[str]:
    """Return sorted list of valid printable toy STL filenames in `stl/toys/`."""
    return sorted(_scan_toy_stl_files().keys())


def get_toy_stl_bytes(name: str) -> bytes:
    """Return cached binary STL bytes for a printable toy in `stl/toys/`.

    Enforces strict whitelist regex `^toy-[a-z0-9_-]+\\.stl$` and verifies the file
    exists inside `stl/toys/`. Raises `FileNotFoundError` on invalid or unknown names.
    """
    canonical = _normalize_toy_stl_name(name)
    with _CACHE_LOCK:
        cached = _TOY_STL_BYTES_CACHE.get(canonical)
        if cached is not None:
            return cached
        path = _scan_toy_stl_files()[canonical]
        data = path.read_bytes()
        _TOY_STL_BYTES_CACHE[canonical] = data
        return data


def _build_toy_stls_manifest() -> dict[str, Any]:
    toy_stls: dict[str, Any] = {}
    for name, path in _scan_toy_stl_files().items():
        raw = get_toy_stl_bytes(name)
        size_mm, bounds_mm, tri_count = _parse_stl_bounds_fast(raw, path)
        toy_stls[name] = {
            "filename": name,
            "url": f"/api/v1/toy_stl/{name}",
            "kind": _infer_toy_stl_kind(name),
            "size_mm": size_mm,
            "bounds_mm": bounds_mm,
            "triangles": tri_count,
        }
    return toy_stls


def _build_hardware_kinematics() -> dict[str, Any]:
    """Exact STEP world hardware tables extracted from `cad/claw-machine.step`."""
    extrusions_2040 = [
        # 4 corner vertical uprights: 20x40x420, Z=[60..480]
        {"id": "upright_fl", "profile_mm": [20.0, 40.0], "length_mm": 420.0, "axis": "z", "center_mm": [20.0, 25.0, 270.0], "size_mm": [20.0, 40.0, 420.0], "min_mm": [10.0, 5.0, 60.0], "max_mm": [30.0, 45.0, 480.0], "material": MAT_ALU_BLACK},
        {"id": "upright_rl", "profile_mm": [20.0, 40.0], "length_mm": 420.0, "axis": "z", "center_mm": [20.0, 405.0, 270.0], "size_mm": [20.0, 40.0, 420.0], "min_mm": [10.0, 385.0, 60.0], "max_mm": [30.0, 425.0, 480.0], "material": MAT_ALU_BLACK},
        {"id": "upright_fr", "profile_mm": [20.0, 40.0], "length_mm": 420.0, "axis": "z", "center_mm": [410.0, 25.0, 270.0], "size_mm": [20.0, 40.0, 420.0], "min_mm": [400.0, 5.0, 60.0], "max_mm": [420.0, 45.0, 480.0], "material": MAT_ALU_BLACK},
        {"id": "upright_rr", "profile_mm": [20.0, 40.0], "length_mm": 420.0, "axis": "z", "center_mm": [410.0, 405.0, 270.0], "size_mm": [20.0, 40.0, 420.0], "min_mm": [400.0, 385.0, 60.0], "max_mm": [420.0, 425.0, 480.0], "material": MAT_ALU_BLACK},
        # 2 lower side rails: 20x420x40, Z=[20..60]
        {"id": "lower_side_l", "profile_mm": [20.0, 40.0], "length_mm": 420.0, "axis": "d", "center_mm": [20.0, 215.0, 40.0], "size_mm": [20.0, 420.0, 40.0], "min_mm": [10.0, 5.0, 20.0], "max_mm": [30.0, 425.0, 60.0], "material": MAT_ALU_BLACK},
        {"id": "lower_side_r", "profile_mm": [20.0, 40.0], "length_mm": 420.0, "axis": "d", "center_mm": [410.0, 215.0, 40.0], "size_mm": [20.0, 420.0, 40.0], "min_mm": [400.0, 5.0, 20.0], "max_mm": [420.0, 425.0, 60.0], "material": MAT_ALU_BLACK},
        # 2 top side rails: standing 40mm tall Z=[480..520], 20mm wide in X!
        {"id": "top_side_l", "profile_mm": [20.0, 40.0], "length_mm": 420.0, "axis": "d", "center_mm": [20.0, 215.0, 500.0], "size_mm": [20.0, 420.0, 40.0], "min_mm": [10.0, 5.0, 480.0], "max_mm": [30.0, 425.0, 520.0], "material": MAT_ALU_BLACK},
        {"id": "top_side_r", "profile_mm": [20.0, 40.0], "length_mm": 420.0, "axis": "d", "center_mm": [410.0, 215.0, 500.0], "size_mm": [20.0, 420.0, 40.0], "min_mm": [400.0, 5.0, 480.0], "max_mm": [420.0, 425.0, 520.0], "material": MAT_ALU_BLACK},
        # 2 top front/rear cross beams: 420x20x40, Z=[480..520]
        {"id": "top_cross_f", "profile_mm": [20.0, 40.0], "length_mm": 420.0, "axis": "x", "center_mm": [215.0, -5.0, 500.0], "size_mm": [420.0, 20.0, 40.0], "min_mm": [5.0, -15.0, 480.0], "max_mm": [425.0, 5.0, 520.0], "material": MAT_ALU_BLACK},
        {"id": "top_cross_r", "profile_mm": [20.0, 40.0], "length_mm": 420.0, "axis": "x", "center_mm": [215.0, 435.0, 500.0], "size_mm": [420.0, 20.0, 40.0], "min_mm": [5.0, 425.0, 480.0], "max_mm": [425.0, 445.0, 520.0], "material": MAT_ALU_BLACK},
        # 2 lower cross beams: 420x40x20, Z=[0..20]
        {"id": "lower_cross_f", "profile_mm": [20.0, 40.0], "length_mm": 420.0, "axis": "x", "center_mm": [215.0, 160.0, 10.0], "size_mm": [420.0, 40.0, 20.0], "min_mm": [5.0, 140.0, 0.0], "max_mm": [425.0, 180.0, 20.0], "material": MAT_ALU_BLACK},
        {"id": "lower_cross_r", "profile_mm": [20.0, 40.0], "length_mm": 420.0, "axis": "x", "center_mm": [215.0, 360.0, 10.0], "size_mm": [420.0, 40.0, 20.0], "min_mm": [5.0, 340.0, 0.0], "max_mm": [425.0, 380.0, 20.0], "material": MAT_ALU_BLACK},
    ]

    gantry_beam_2020 = {
        "id": "gantry_x_beam",
        "profile_mm": [20.0, 20.0],
        "length_mm": 345.0,
        "axis": "x",
        "center_mm": [215.0, 215.0, 510.0],
        "size_mm": [345.0, 20.0, 20.0],
        "min_mm": [42.5, 205.0, 500.0],
        "max_mm": [387.5, 225.0, 520.0],
        "material": MAT_ALU_BLACK,
        "parent": "gantry",
    }

    v_slot_wheels = [
        # 6x gantry trolley wheels (roll around X by wheel_d_rad)
        {"id": "wheel_tl_f", "center_mm": [20.0, 190.0, 530.35], "od_mm": 23.9, "width_mm": 11.0, "axis": [1.0, 0.0, 0.0], "parent": "gantry", "spin_source": "wheel_d_rad", "spin_sign": -1.0},
        {"id": "wheel_tl_r", "center_mm": [20.0, 240.0, 530.35], "od_mm": 23.9, "width_mm": 11.0, "axis": [1.0, 0.0, 0.0], "parent": "gantry", "spin_source": "wheel_d_rad", "spin_sign": -1.0},
        {"id": "wheel_tl_b", "center_mm": [20.0, 215.0, 469.65], "od_mm": 23.9, "width_mm": 11.0, "axis": [1.0, 0.0, 0.0], "parent": "gantry", "spin_source": "wheel_d_rad", "spin_sign": 1.0},
        {"id": "wheel_tr_f", "center_mm": [410.0, 190.0, 530.35], "od_mm": 23.9, "width_mm": 11.0, "axis": [1.0, 0.0, 0.0], "parent": "gantry", "spin_source": "wheel_d_rad", "spin_sign": -1.0},
        {"id": "wheel_tr_r", "center_mm": [410.0, 240.0, 530.35], "od_mm": 23.9, "width_mm": 11.0, "axis": [1.0, 0.0, 0.0], "parent": "gantry", "spin_source": "wheel_d_rad", "spin_sign": -1.0},
        {"id": "wheel_tr_b", "center_mm": [410.0, 215.0, 469.65], "od_mm": 23.9, "width_mm": 11.0, "axis": [1.0, 0.0, 0.0], "parent": "gantry", "spin_source": "wheel_d_rad", "spin_sign": 1.0},
        # 3x X-carriage wheels (roll around Y_cad by wheel_x_rad)
        {"id": "wheel_c_tl", "center_mm": [190.0, 215.0, 530.35], "od_mm": 23.9, "width_mm": 11.0, "axis": [0.0, 1.0, 0.0], "parent": "carriage", "spin_source": "wheel_x_rad", "spin_sign": 1.0},
        {"id": "wheel_c_tr", "center_mm": [240.0, 215.0, 530.35], "od_mm": 23.9, "width_mm": 11.0, "axis": [0.0, 1.0, 0.0], "parent": "carriage", "spin_source": "wheel_x_rad", "spin_sign": 1.0},
        {"id": "wheel_c_b", "center_mm": [215.0, 215.0, 489.65], "od_mm": 23.9, "width_mm": 11.0, "axis": [0.0, 1.0, 0.0], "parent": "carriage", "spin_source": "wheel_x_rad", "spin_sign": -1.0},
    ]

    f695_bearings = [
        {"id": "f695_xr_1", "center_mm": [421.0, 242.0, 566.0], "z_axis": [0.0, 1.0, 0.0], "flange_mm": 15.0, "od_mm": 13.0, "id_mm": 5.0, "width_mm": 4.0, "parent": "gantry", "spin_source": "pulley_x_rad", "spin_sign": -1.0},
        {"id": "f695_xr_2", "center_mm": [421.0, 246.0, 566.0], "z_axis": [0.0, -1.0, 0.0], "flange_mm": 15.0, "od_mm": 13.0, "id_mm": 5.0, "width_mm": 4.0, "parent": "gantry", "spin_source": "pulley_x_rad", "spin_sign": 1.0},
        {"id": "f695_hoist", "center_mm": [203.0, 166.5, 572.5], "z_axis": [0.0, -1.0, 0.0], "flange_mm": 15.0, "od_mm": 13.0, "id_mm": 5.0, "width_mm": 4.0, "parent": "carriage", "spin_source": "spool_rad", "spin_sign": -1.0},
        {"id": "f695_dl_1", "center_mm": [43.0, 14.0, 549.3], "z_axis": [1.0, 0.0, 0.0], "flange_mm": 15.0, "od_mm": 13.0, "id_mm": 5.0, "width_mm": 4.0, "parent": "frame", "spin_source": "pulley_d_rad", "spin_sign": 1.0},
        {"id": "f695_dl_2", "center_mm": [47.0, 14.0, 549.3], "z_axis": [-1.0, 0.0, 0.0], "flange_mm": 15.0, "od_mm": 13.0, "id_mm": 5.0, "width_mm": 4.0, "parent": "frame", "spin_source": "pulley_d_rad", "spin_sign": -1.0},
        {"id": "f695_dr_1", "center_mm": [383.0, 14.0, 549.3], "z_axis": [-1.0, 0.0, 0.0], "flange_mm": 15.0, "od_mm": 13.0, "id_mm": 5.0, "width_mm": 4.0, "parent": "frame", "spin_source": "pulley_d_rad", "spin_sign": -1.0},
        {"id": "f695_dr_2", "center_mm": [387.0, 14.0, 549.3], "z_axis": [1.0, 0.0, 0.0], "flange_mm": 15.0, "od_mm": 13.0, "id_mm": 5.0, "width_mm": 4.0, "parent": "frame", "spin_source": "pulley_d_rad", "spin_sign": 1.0},
    ]

    gt2_pulleys = [
        {"id": "pulley_x", "shaft_origin_mm": [9.0, 235.0, 566.0], "center_mm": [9.0, 241.75, 566.0], "z_axis": [0.0, 1.0, 0.0], "spin_axis_cad": [0.0, -1.0, 0.0], "parent": "gantry", "spin_source": "pulley_x_rad", "pitch_radius_mm": 6.3662},
        {"id": "pulley_dl", "shaft_origin_mm": [36.0, 410.0, 549.3], "center_mm": [42.75, 410.0, 549.3], "z_axis": [1.0, 0.0, 0.0], "spin_axis_cad": [1.0, 0.0, 0.0], "parent": "frame", "spin_source": "pulley_d_rad", "pitch_radius_mm": 6.3662},
        {"id": "pulley_dr", "shaft_origin_mm": [394.0, 410.0, 549.3], "center_mm": [387.25, 410.0, 549.3], "z_axis": [-1.0, 0.0, 0.0], "spin_axis_cad": [1.0, 0.0, 0.0], "parent": "frame", "spin_source": "pulley_d_rad", "pitch_radius_mm": 6.3662},
    ]

    steppers_nema17 = [
        {"id": "motor_d_left", "center_mm": [24.0, 410.0, 549.3], "body_center_mm": [30.0, 410.0, 549.3], "shaft_axis": [1.0, 0.0, 0.0], "size_mm": [42.3, 42.3, 34.0], "material": MAT_STEPPER_BLACK, "parent": "frame"},
        {"id": "motor_d_right", "center_mm": [406.0, 410.0, 549.3], "body_center_mm": [400.0, 410.0, 549.3], "shaft_axis": [-1.0, 0.0, 0.0], "size_mm": [42.3, 42.3, 34.0], "material": MAT_STEPPER_BLACK, "parent": "frame"},
        {"id": "motor_x_trolley", "center_mm": [9.0, 221.0, 566.0], "body_center_mm": [9.0, 227.0, 566.0], "shaft_axis": [0.0, 1.0, 0.0], "size_mm": [42.3, 42.3, 34.0], "material": MAT_STEPPER_BLACK, "parent": "gantry"},
        {"id": "motor_y_hoist", "center_mm": [203.0, 210.0, 572.5], "body_center_mm": [203.0, 204.0, 572.5], "shaft_axis": [0.0, -1.0, 0.0], "size_mm": [42.3, 42.3, 34.0], "material": MAT_STEPPER_BLACK, "parent": "carriage"},
        {"id": "motor_e_claw", "center_mm": [215.0, 185.0, 420.0], "body_center_mm": [215.0, 185.0, 414.0], "shaft_axis": [0.0, 0.0, -1.0], "size_mm": [42.3, 42.3, 34.0], "material": MAT_STEPPER_BLACK, "parent": "claw_body"},
    ]

    m5x45_bolts = [
        {"center_mm": [18.875, d, z], "z_axis": [0.0, 0.0, 1.0 if z > 200 else -1.0]}
        for d in (15.0, 35.0, 395.0, 415.0)
        for z in (40.0, 500.0)
    ] + [
        {"center_mm": [408.875, d, z], "z_axis": [0.0, 0.0, 1.0 if z > 200 else -1.0]}
        for d in (15.0, 35.0, 395.0, 415.0)
        for z in (40.0, 500.0)
    ]

    m5x16_bolts = [
        {"center_mm": [20.5, 190.0, 530.35], "z_axis": [-1.0, 0.0, 0.0], "parent": "gantry"},
        {"center_mm": [20.5, 240.0, 530.35], "z_axis": [-1.0, 0.0, 0.0], "parent": "gantry"},
        {"center_mm": [20.5, 215.0, 469.65], "z_axis": [-1.0, 0.0, 0.0], "parent": "gantry"},
        {"center_mm": [409.5, 190.0, 530.35], "z_axis": [1.0, 0.0, 0.0], "parent": "gantry"},
        {"center_mm": [409.5, 240.0, 530.35], "z_axis": [1.0, 0.0, 0.0], "parent": "gantry"},
        {"center_mm": [409.5, 215.0, 469.65], "z_axis": [1.0, 0.0, 0.0], "parent": "gantry"},
        {"center_mm": [421.0, 242.0, 566.0], "z_axis": [0.0, 1.0, 0.0], "parent": "gantry"},
        {"center_mm": [190.0, 214.5, 530.35], "z_axis": [0.0, 1.0, 0.0], "parent": "carriage"},
        {"center_mm": [240.0, 214.5, 530.35], "z_axis": [0.0, 1.0, 0.0], "parent": "carriage"},
        {"center_mm": [215.0, 214.5, 489.65], "z_axis": [0.0, 1.0, 0.0], "parent": "carriage"},
        {"center_mm": [203.0, 170.5, 572.5], "z_axis": [0.0, -1.0, 0.0], "parent": "carriage"},
        {"center_mm": [43.0, 14.0, 549.3], "z_axis": [1.0, 0.0, 0.0], "parent": "frame"},
        {"center_mm": [387.0, 14.0, 549.3], "z_axis": [-1.0, 0.0, 0.0], "parent": "frame"},
    ]

    return {
        "extrusions_2040": extrusions_2040,
        "gantry_2020": gantry_beam_2020,
        "v_slot_wheels": v_slot_wheels,
        "f695_bearings": f695_bearings,
        "gt2_pulleys": gt2_pulleys,
        "steppers_nema17": steppers_nema17,
        "m5x45_bolts": m5x45_bolts,
        "m5x16_bolts": m5x16_bolts,
        "t8_leadscrew": {
            "center_mm": [215.0, 185.0, 366.9],
            "length_mm": 54.0,
            "diameter_mm": 8.0,
            "lead_mm": 2.0,
            "z_min_mm": 342.0,
            "z_max_mm": 396.0,
            "parent": "claw_body",
            "spin_source": "screw_rad",
        },
        "t8_brass_nut": {
            "center_mm": [215.0, 185.0, 365.99],
            "flange_od_mm": 22.0,
            "barrel_od_mm": 10.2,
            "height_mm": 15.0,
            "material": MAT_BRASS,
            "parent": "nut_carrier",
        },
        "plum_coupler": {
            "center_mm": [215.0, 185.0, 397.0],
            "od_mm": 19.0,
            "height_mm": 25.0,
            "bore_in_mm": 5.0,
            "bore_out_mm": 8.0,
            "material": MAT_ALU_SILVER,
            "parent": "claw_body",
            "spin_source": "screw_rad",
        },
        "gt2_belts": {
            "depth_left": {
                "x_mm": 45.0,
                "d_front_mm": 14.0,
                "d_rear_mm": 410.0,
                "z_center_mm": 549.3,
                "z_lower_mm": 542.93,
                "z_upper_mm": 555.67,
                "width_mm": 6.0,
                "thickness_mm": 1.4,
                "radius_mm": 6.37,
                "parent": "frame",
                "material": MAT_BELT_RUBBER,
            },
            "depth_right": {
                "x_mm": 385.0,
                "d_front_mm": 14.0,
                "d_rear_mm": 410.0,
                "z_center_mm": 549.3,
                "z_lower_mm": 542.93,
                "z_upper_mm": 555.67,
                "width_mm": 6.0,
                "thickness_mm": 1.4,
                "radius_mm": 6.37,
                "parent": "frame",
                "material": MAT_BELT_RUBBER,
            },
            "gantry_x": {
                "d_mm": 244.0,
                "x_left_mm": 9.0,
                "x_right_mm": 421.0,
                "z_center_mm": 566.0,
                "z_lower_mm": 559.63,
                "z_upper_mm": 572.37,
                "width_mm": 6.0,
                "thickness_mm": 1.4,
                "radius_mm": 6.37,
                "parent": "gantry",
                "material": MAT_BELT_RUBBER,
            },
            "hoist_twin": {
                "spool_center_mm": [203.0, 182.8, 572.5],
                "spool_radius_mm": 18.0,
                "spool_groove_radius_mm": 12.0,
                "spool_outer_max_mm": 15.6,
                "spool_outer_min_mm": 12.8,
                "belt_x_mm": 216.85,
                "belt_d_list_mm": [177.25, 185.25],
                "yoke_attach_z_mm": 456.0,
                "width_mm": 6.0,
                "thickness_mm": 1.4,
                "material": MAT_BELT_RUBBER,
            },
        },
        "endstops": [
            {"id": "endstop_x", "center_mm": [43.0, 198.5, 505.0], "size_mm": [12.0, 10.0, 20.0]},
            {"id": "endstop_y", "center_mm": [245.0, 193.0, 470.0], "size_mm": [20.0, 10.0, 12.0]},
            {"id": "endstop_d", "center_mm": [35.0, 50.0, 505.0], "size_mm": [10.0, 12.0, 20.0]},
            {"id": "endstop_win", "center_mm": [160.0, 18.4, 50.7], "size_mm": [20.0, 10.0, 12.0]},
        ],
    }


def _build_frame_extrusions(hw: dict[str, Any]) -> dict[str, Any]:
    """Build backwards-compatible `frame_extrusions` populated with exact STEP positions."""
    ezneo_leds: list[list[float]] = []
    for i in range(7):
        ezneo_leds.append([round(50.0 + i * 55.0, 1), 24.0, 476.0])
    for i in range(4):
        ezneo_leds.append([32.0, round(85.0 + i * 85.0, 1), 476.0])
        ezneo_leds.append([398.0, round(85.0 + i * 85.0, 1), 476.0])

    return {
        "members_2040": hw["extrusions_2040"],
        "gantry_beam_2020": hw["gantry_2020"],
        "deck_tiles": [
            {"id": "deck_fl", "stl": "deck-front-left.stl", "center_mm": [112.5, 110.0, 62.0], "size_mm": [205.0, 210.0, 4.0], "top_z_mm": 64.0, "has_chute_cutout": True},
            {"id": "deck_fr", "stl": "deck-front-right.stl", "center_mm": [317.5, 110.0, 62.0], "size_mm": [205.0, 210.0, 4.0], "top_z_mm": 64.0, "has_chute_cutout": False},
            {"id": "deck_rl", "stl": "deck-rear-left.stl", "center_mm": [112.5, 320.0, 62.0], "size_mm": [205.0, 210.0, 4.0], "top_z_mm": 64.0, "has_chute_cutout": False},
            {"id": "deck_rr", "stl": "deck-rear-right.stl", "center_mm": [317.5, 320.0, 62.0], "size_mm": [205.0, 210.0, 4.0], "top_z_mm": 64.0, "has_chute_cutout": False},
        ],
        "acrylic_windows": [
            {"id": "window_left", "center_mm": [8.5, 215.0, 259.2], "size_mm": [3.0, 406.4, 406.4], "material": MAT_ACRYLIC_SMOKED},
            {"id": "window_right", "center_mm": [421.5, 215.0, 259.2], "size_mm": [3.0, 406.4, 406.4], "material": MAT_ACRYLIC_SMOKED},
            {"id": "window_front", "center_mm": [215.0, 3.5, 275.2], "size_mm": [406.4, 3.0, 406.4], "material": MAT_ACRYLIC_SMOKED},
            {"id": "window_rear_optional", "center_mm": [215.0, 423.5, 259.2], "size_mm": [406.4, 3.0, 406.4], "material": MAT_ACRYLIC_SMOKED},
        ],
        "electronics": {
            "psu_24v": {
                "label": "Ender 3 Pro 24V Slim PSU",
                "center_mm": [297.5, 280.0, 35.0],
                "size_mm": [115.0, 240.0, 30.0],
                "material": MAT_ALU_SILVER,
            },
            "ezboard_v2": {
                "label": "TH3D EZBoard V2 (STM32F405)",
                "center_mm": [88.5, 260.0, 39.0],
                "size_mm": [93.0, 100.0, 14.0],
                "material": MAT_PCB_GREEN,
            },
            "esp32_wroom": {
                "label": "ESP32-WROOM-32 DevKit",
                "center_mm": [165.0, 260.0, 32.0],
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
        "steppers_nema17": hw["steppers_nema17"],
        "ezneo_leds_mm": ezneo_leds,
    }


def _build_manifest() -> dict[str, Any]:
    files = _scan_stl_files()
    parts: dict[str, Any] = {}
    for name, path in files.items():
        raw = get_stl_bytes(name)
        size_mm, bounds_mm, tri_count = _parse_stl_bounds_fast(raw, path)
        spec = _PART_SPECS.get(name, {})
        insts = copy.deepcopy(spec.get("instances", [{"pos_mm": [0.0, 0.0, 0.0], "rot_deg": [0.0, 0.0, 0.0], "parent": "frame"}]))
        first = insts[0]
        parts[name] = {
            "filename": name,
            "url": f"/api/v1/stl/{name}",
            "size_mm": size_mm,
            "bounds_mm": bounds_mm,
            "triangles": tri_count,
            "euler_order": "XYZ",
            "instances": insts,
            # Backwards-compatible convenience fields aligned to instances[0]
            "print_to_cad_rot_deg": list(first["rot_deg"]),
            "offset_mm": list(first["pos_mm"]),
            "cad_pos_mm": list(first["pos_mm"]),
            "group": spec.get("group", "misc"),
            "qty": int(spec.get("qty", len(insts))),
            "material": dict(spec.get("material", MAT_PETG_DARK)),
            "notes": spec.get("notes", ""),
        }

    hw = _build_hardware_kinematics()
    toy_stls = _build_toy_stls_manifest()

    return {
        "version": "2.0",
        "title": "NecroClaw STEP-Verified 3D Asset Manifest",
        "stl_url_prefix": "/api/v1/stl/",
        "stl_count": len(parts),
        "toy_stl_url_prefix": "/api/v1/toy_stl/",
        "toy_stls": toy_stls,
        "step_reference": {
            "source_file": "cad/claw-machine.step",
            "claw_x_mm": STEP_REF_CLAW_X,
            "claw_d_mm": STEP_REF_CLAW_D,
            "gantry_d_mm": STEP_REF_GANTRY_D,
            "yoke_top_z_mm": STEP_REF_YOKE_TOP_Z,
            "parent_origins_mm": PARENT_ORIGINS_STEP_MM,
            "claw_linkage": {
                "nut_clevis_r_mm": 16.648,
                "nut_clevis_z_mm": 356.790,
                "nut_clevis_z_rel_yoke_mm": -103.210,
                "finger_pivot_r_mm": 32.864,
                "finger_pivot_z_mm": 341.362,
                "finger_pivot_z_rel_yoke_mm": -118.638,
                "finger_ear_offset_r_mm": -13.352,
                "finger_ear_offset_z_mm": -4.210,
                "finger_ear_radius_mm": 14.000,
                "link_pin_to_pin_mm": 20.000,
                "finger_angles_deg": [0.0, 120.0, 240.0],
                "nut_travel_closes_up": True,
                "e_max_mm": TRAVEL_E_MAX,
                "finger_closed_swing_deg": 36.01,
            },
        },
        "coordinate_system": {
            "units": "mm",
            "euler_order": "XYZ",
            "cad_axes": "Right-handed Z-up: +X right, +D/+Y_cad depth into cabinet, +Z up",
            "threejs_axes": "Right-handed Y-up: +X right, +Y up, +Z toward viewer (front of machine)",
            "cad_to_threejs": {
                "formula": "three = [(cad_x - 215.0) * s, cad_z * s, -(cad_d - 215.0) * s]",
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
                "finger_closed_deg": 36.01,
                "spool_radius_mm": 18.0,
                "pulley_pitch_radius_mm": 6.3662,
                "wheel_rolling_radius_mm": 10.5,
                "leadscrew_lead_mm": 2.0,
                "finger_pivot_radius_mm": 32.864,
                "finger_count": 3,
                "link_length_mm": 20.0,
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
        "hardware_kinematics": hw,
        "frame_extrusions": _build_frame_extrusions(hw),
    }


def get_manifest_dict() -> dict[str, Any]:
    """Return a JSON-serializable copy of the NecroClaw STEP-verified 3D manifest."""
    global _MANIFEST_CACHE
    with _CACHE_LOCK:
        if _MANIFEST_CACHE is None:
            _MANIFEST_CACHE = _build_manifest()
        elif not _MANIFEST_CACHE.get("toy_stls") and TOY_STL_DIR.is_dir():
            fresh_toys = _build_toy_stls_manifest()
            if fresh_toys:
                _MANIFEST_CACHE["toy_stls"] = fresh_toys
        return copy.deepcopy(_MANIFEST_CACHE)


if __name__ == "__main__":
    import time

    t0 = time.perf_counter()
    manifest = get_manifest_dict()
    elapsed = time.perf_counter() - t0
    print(
        f"NecroClaw v2 STEP manifest ready: {manifest['stl_count']} STLs, "
        f"{len(manifest['hardware_kinematics']['extrusions_2040'])}x 2040 extrusions, "
        f"{len(manifest['hardware_kinematics']['v_slot_wheels'])}x V-wheels, "
        f"{len(manifest['hardware_kinematics']['f695_bearings'])}x F695 bearings, "
        f"{len(manifest['hardware_kinematics']['gt2_pulleys'])}x GT2 pulleys, "
        f"built in {elapsed * 1000:.1f} ms"
    )
