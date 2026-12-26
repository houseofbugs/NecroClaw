#!/usr/bin/env python3
"""Deterministic STL repair, reorientation, and accessory generator for NecroClaw.

Production B-Rep edge rounding & STEP synchronization lives in `tools/round_printed_parts.py`
(pass `--round-brep` here to delegate directly via `uv run --python 3.11 --with build123d ...`).
This script also preserves the standalone `manifold3d` mesh-repair & verification fallback.

Fixes every geometry defect identified in the ClaudeMachine -> NecroClaw audit:
  1. Splits `carriage.stl` into `carriage.stl` (main body) and `carriage-belt-clamp.stl`.
  2. Heals `claw-cage.stl` from 3 severed 120-degree wedges (8.8 mm gap) into one
     watertight monolithic cage by boolean-unioning a continuous bridge ring at the
     top yoke flange (Z=[401.0, 408.0], r_in=23.5, r_out=29.2, center=(215, 191)),
     then flips it upside down so the flat top ring sits on Z=0 for support-free printing.
  3. Strips the sealed 6-vertex internal hollow void shell from `prize-chute.stl`.
  4. Reorients EVERY STL onto Z=0 in its strongest FDM print orientation:
       - `claw-finger.stl` laid flat on its side (perimeter loops follow the hook!)
       - `claw-link.stl` laid flat on its side (perimeter loops wrap both pivot holes!)
       - All other parts rotated/translated so their largest flat base rests on Z=0.
  5. Generates two new printable mounting brackets via exact CSG (`manifold3d`):
       - `stl/esp32-holder.stl`: dual-pattern 72 x 32 mm cradle (24 mm dual-USB-C cutout) for
         both ESP32-S3-DevKitC-1 N16R8 and classic ESP32-WROOM-32 DevKit on a 2040 frame.
       - `stl/lcd-12864-mount.stl`: 45-degree arcade mount for salvaged Ender 3 12864 LCD.
  6. Validates all 34 STLs are watertight, manifold, seated at Z=0, and single-shell
     (except `deck-pillars.stl`, which intentionally packs 2 pillars flat on Z=0).
"""
from __future__ import annotations

import math
import os
import sys
from pathlib import Path

import manifold3d as m3d
import numpy as np
import trimesh

ROOT = Path(__file__).resolve().parent.parent
STL_DIR = ROOT / "stl"


def to_manifold(mesh: trimesh.Trimesh) -> m3d.Manifold:
    """Convert a watertight Trimesh to a Manifold3D solid."""
    m = m3d.Mesh(
        vert_properties=np.asarray(mesh.vertices, dtype=np.float32),
        tri_verts=np.asarray(mesh.faces, dtype=np.uint32),
    )
    solid = m3d.Manifold(m)
    if solid.is_empty():
        raise RuntimeError("Manifold conversion returned empty solid")
    return solid


def from_manifold(solid: m3d.Manifold) -> trimesh.Trimesh:
    """Convert a Manifold3D solid back to a clean Trimesh."""
    out = solid.to_mesh()
    verts = np.asarray(out.vert_properties[:, :3], dtype=np.float64)
    faces = np.asarray(out.tri_verts, dtype=np.int64)
    mesh = trimesh.Trimesh(vertices=verts, faces=faces, process=True)
    mesh.fix_normals()
    return mesh


def center_on_bed(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    """Translate mesh so XY bounding box is centered at (0, 0) and min Z is 0.0."""
    bounds = mesh.bounds
    cx = 0.5 * (bounds[0, 0] + bounds[1, 0])
    cy = 0.5 * (bounds[0, 1] + bounds[1, 1])
    z0 = bounds[0, 2]
    mesh.apply_translation([-cx, -cy, -z0])
    return mesh


def rot_matrix(axis: str, deg: float) -> np.ndarray:
    rad = math.radians(deg)
    c, s = math.cos(rad), math.sin(rad)
    R = np.eye(4)
    if axis == "x":
        R[1, 1], R[1, 2], R[2, 1], R[2, 2] = c, -s, s, c
    elif axis == "y":
        R[0, 0], R[0, 2], R[2, 0], R[2, 2] = c, s, -s, c
    elif axis == "z":
        R[0, 0], R[0, 1], R[1, 0], R[1, 1] = c, -s, s, c
    return R


def largest_flat_orientation(mesh: trimesh.Trimesh, prefer_axes_only: bool = True) -> trimesh.Trimesh:
    """Orient mesh so the largest-area flat face normal (within axis candidates) faces -Z."""
    normals = mesh.face_normals
    areas = mesh.area_faces

    if prefer_axes_only:
        candidates = [
            np.array([0.0, 0.0, -1.0]),
            np.array([0.0, 0.0, 1.0]),
            np.array([1.0, 0.0, 0.0]),
            np.array([-1.0, 0.0, 0.0]),
            np.array([0.0, 1.0, 0.0]),
            np.array([0.0, -1.0, 0.0]),
        ]
    else:
        candidates = []

    best_score = -1.0
    best_n = np.array([0.0, 0.0, -1.0])

    # Evaluate plane-contact area at the extreme bound along each candidate normal
    verts = mesh.vertices
    for cand in candidates:
        proj = verts @ cand
        extreme = proj.max()
        # Triangles pointing close to cand and sitting right on the outer extreme face
        tri_align = normals @ cand
        tri_proj = (verts[mesh.faces] @ cand).mean(axis=1)
        mask = (tri_align > 0.985) & (tri_proj >= extreme - 0.15)
        score = float(areas[mask].sum())
        if score > best_score:
            best_score = score
            best_n = cand

    target = np.array([0.0, 0.0, -1.0])
    if np.allclose(best_n, target, atol=1e-4):
        return center_on_bed(mesh)
    if np.allclose(best_n, -target, atol=1e-4):
        mesh.apply_transform(rot_matrix("x", 180.0))
        return center_on_bed(mesh)
    R = trimesh.geometry.align_vectors(best_n, target)
    mesh.apply_transform(R)
    return center_on_bed(mesh)


def make_box(sx: float, sy: float, sz: float, cx: float = 0.0, cy: float = 0.0, z0: float = 0.0) -> m3d.Manifold:
    b = m3d.Manifold.cube([sx, sy, sz], center=True)
    return b.translate([cx, cy, z0 + sz * 0.5])


def make_cyl(r: float, h: float, cx: float = 0.0, cy: float = 0.0, z0: float = 0.0, segs: int = 48) -> m3d.Manifold:
    c = m3d.Manifold.cylinder(height=h, radius_low=r, radius_high=r, quality=segs, center=False)
    return c.translate([cx, cy, z0])


def build_esp32_holder() -> trimesh.Trimesh:
    """Printable PETG 2040 bracket fitting BOTH ESP32-S3-DevKitC-1 N16R8 & classic ESP32-WROOM-32.

    - Expanded 72 x 32 mm inner cradle (78 x 38 mm end-wall span) with open sides for airflow/pins.
    - Wide 24 mm dual-USB-C cutout on the -X wall clears simultaneous UART + USB-OTG (T.16000M) plugs.
    - Dual-pattern PCB standoffs (6 mm tall, 2.5 mm self-tapping pilot bores):
        * ESP32-S3-DevKitC-1 N16R8 pattern: 63.5 x 20.5 mm (sx=+-31.75, sy=+-10.25)
        * Classic ESP32-WROOM-32 pattern:   51.0 x 23.0 mm (sx=+-25.50, sy=+-11.50)
    - Four M5 T-nut mounting holes on +Y/-Y ears at 20 mm pitch matching 2040 extrusion slots.
    """
    # Main base plate (78 x 44 x 4 mm) + 2040 rail mounting ears on +Y and -Y sides
    base = make_box(78.0, 44.0, 4.0, z0=0.0)
    ear_l = make_box(48.0, 12.0, 4.0, cx=0.0, cy=-28.0, z0=0.0)
    ear_r = make_box(48.0, 12.0, 4.0, cx=0.0, cy=28.0, z0=0.0)
    solid = base + ear_l + ear_r

    # Raised retention end walls spaced 72.0 mm apart internally (inner X = [-36, +36])
    # Width 38.0 mm (Y = [-19, +19]) cleanly frames the 32 mm PCB cradle + side clearance
    wall_usb = make_box(3.0, 38.0, 8.0, cx=-37.5, cy=0.0, z0=4.0)
    wall_ant = make_box(3.0, 38.0, 8.0, cx=37.5, cy=0.0, z0=4.0)
    # Side retention lips leaving 32.0 mm clear cradle width (Y = [-16, +16])
    lip_l = make_box(78.0, 3.0, 4.0, cx=0.0, cy=-17.5, z0=4.0)
    lip_r = make_box(78.0, 3.0, 4.0, cx=0.0, cy=17.5, z0=4.0)
    # Wide 24 mm dual-USB-C cutout on -X wall (clears both UART + USB-OTG plugs on S3-DevKitC-1)
    usb_cut = make_box(10.0, 24.0, 12.0, cx=-37.5, cy=0.0, z0=5.5)
    # Antenna relief cutout on +X wall so RF keepout clears PETG cleanly
    ant_cut = make_box(10.0, 22.0, 8.0, cx=37.5, cy=0.0, z0=6.5)
    solid = (solid + wall_usb + wall_ant + lip_l + lip_r) - usb_cut - ant_cut

    # Dual-pattern corner PCB standoffs (both patterns non-overlapping inside 72 x 32 mm cradle!)
    patterns = [
        (25.5, 11.5),   # Classic ESP32-WROOM-32 DevKit (51.0 x 23.0 mm)
        (31.75, 10.25), # ESP32-S3-DevKitC-1 N16R8 (63.5 x 20.5 mm)
    ]
    for px, py in patterns:
        for sx in (-px, px):
            for sy in (-py, py):
                solid = solid + make_cyl(2.8, 6.0, cx=sx, cy=sy, z0=4.0, segs=32)
                solid = solid - make_cyl(1.25, 11.0, cx=sx, cy=sy, z0=-0.5, segs=24)

    # Center airflow / wire-tie slot (clears all 8 standoffs)
    solid = solid - make_box(38.0, 10.0, 6.0, cx=0.0, cy=0.0, z0=-1.0)

    # M5 mounting holes on ears (20 mm pitch matches 2040 extrusion slots)
    for sx in (-10.0, 10.0):
        for sy in (-28.0, 28.0):
            solid = solid - make_cyl(2.75, 6.0, cx=sx, cy=sy, z0=-1.0, segs=32)

    return center_on_bed(from_manifold(solid))


def build_lcd_12864_mount() -> trimesh.Trimesh:
    """Printable 45-degree arcade console mount for the salvaged stock Ender 3 12864 ST7920 LCD.

    - Flat base foot bolts to a 2040 extrusion face (two M5 holes at 20 mm slot pitch, 50 mm wide).
    - Angled faceplate (100 x 72 x 5 mm) fits standard 93 x 70 mm Ender 3 12864 LCD boards
      with central viewing cutout (78 x 45 mm), knob/encoder hole, and 4x M3 PCB mounting holes.
    """
    # Base flange resting on extrusion
    base = make_box(96.0, 34.0, 6.0, cx=0.0, cy=0.0, z0=0.0)
    # 2x M5 extrusion mounting holes spaced 60 mm apart (two along the same 20 mm slot)
    for sx in (-30.0, 30.0):
        base = base - make_cyl(2.75, 8.0, cx=sx, cy=0.0, z0=-1.0, segs=32)
    # Gusset legs rising from base
    gus_l = make_box(6.0, 30.0, 56.0, cx=-45.0, cy=2.0, z0=0.0)
    gus_r = make_box(6.0, 30.0, 56.0, cx=45.0, cy=2.0, z0=0.0)

    # Front bezel plate rotated back 55 deg for comfortable arcade viewing
    plate2 = make_box(96.0, 74.0, 5.0, cx=0.0, cy=0.0, z0=0.0)
    # Cut LCD window in XY plane (X width 74 mm, Y height 42 mm)
    plate2 = plate2 - make_box(74.0, 42.0, 10.0, cx=-2.0, cy=7.0, z0=-2.0)
    # Cut rotary knob clearance hole
    plate2 = plate2 - make_cyl(7.5, 10.0, cx=0.0, cy=-24.0, z0=-2.0, segs=32)
    # 4x M3 holes (88 x 64 mm Ender 3 12864 mounting pattern)
    for sx in (-44.0, 44.0):
        for sy in (-32.0, 32.0):
            plate2 = plate2 - make_cyl(1.65, 10.0, cx=sx, cy=sy, z0=-2.0, segs=24)

    # Rotate faceplate to stand at 45 deg and fuse onto base + gussets
    plate_rot = plate2.translate([0.0, 37.0, 0.0]).rotate([55.0, 0.0, 0.0]).translate([0.0, -17.0, 2.0])
    # Trim anything below Z=0 so base remains perfectly flat
    clip_box = make_box(200.0, 200.0, 200.0, cx=0.0, cy=0.0, z0=0.0)
    combined = ((base + gus_l + gus_r) + plate_rot) ^ clip_box
    return center_on_bed(from_manifold(combined))


def repair_claw_cage(path: Path) -> trimesh.Trimesh:
    """Fuse the 3 severed claw-cage wedges into 1 continuous monolithic ring cage."""
    raw = trimesh.load(path, force="mesh")
    parts = raw.split(only_watertight=False)
    print(f"  claw-cage input shells: {len(parts)} (original Z=[{raw.bounds[0,2]:.2f}, {raw.bounds[1,2]:.2f}])")
    if len(parts) == 1:
        raw.fix_normals()
        return center_on_bed(raw)

    # Convert each wedge to Manifold and union
    cage = to_manifold(parts[0])
    for p in parts[1:]:
        cage = cage + to_manifold(p)

    # Measure cage center from bounding box (X=215.0, Y=190.89; true CAD axis is (215.0, 191.0))
    cx = 0.5 * (raw.bounds[0, 0] + raw.bounds[1, 0])
    cy = 0.5 * (raw.bounds[0, 1] + raw.bounds[1, 1]) + 0.11  # exact 191.0 axis
    z_top = float(raw.bounds[1, 2])  # 408.0

    # Continuous top stiffening / yoke-mounting bridge ring:
    #   Z = [z_top - 7.0, z_top] -> [401.0, 408.0] (matches top flange thickness)
    #   r_in = 23.5 mm (clears r=11 mm coupler/motor boss by 12.5 mm!)
    #   r_out = 29.6 mm (overlaps 0.75 mm into all 3 wedges' r_min=28.85 mm walls, avoids M3 bolts at r>31 mm!)
    outer_ring = make_cyl(29.6, 7.0, cx=cx, cy=cy, z0=z_top - 7.0, segs=72)
    inner_hole = make_cyl(23.5, 9.0, cx=cx, cy=cy, z0=z_top - 8.0, segs=72)
    bridge_ring = outer_ring - inner_hole

    # Also add a thin continuous lower lip bridge inside the pivot ring at Z=[336.0, 340.0]?
    # Check: fingers pivot around M3x25 pins at r~32..36 mm and swing inward; do NOT block finger sweep!
    # The upper flange ring [401.0, 408.0] keeps all 3 posts locked in rigid 120-deg alignment
    # AND bolts straight to claw-yoke, leaving full 100% clearance for the fingers below.
    healed = cage + bridge_ring
    out = from_manifold(healed)

    # Flip upside down so the flat continuous top flange rests squarely on Z=0 for support-free printing!
    out.apply_transform(rot_matrix("x", 180.0))
    return center_on_bed(out)


def repair_carriage(path: Path) -> tuple[trimesh.Trimesh, trimesh.Trimesh]:
    """Split floating X-belt clamp cap out of `carriage.stl` and lay both flat on Z=0."""
    raw = trimesh.load(path, force="mesh")
    parts = sorted(raw.split(only_watertight=False), key=lambda m: len(m.faces), reverse=True)
    if len(parts) < 2:
        clamp_path = STL_DIR / "carriage-belt-clamp.stl"
        if clamp_path.exists():
            print("  carriage already split (skipping)")
            return center_on_bed(parts[0]), center_on_bed(trimesh.load(clamp_path, force="mesh"))
        raise RuntimeError(f"Expected 2 shells in carriage.stl, found {len(parts)}")
    main_body = parts[0]
    clamp_cap = parts[1]
    print(f"  carriage split: main={len(main_body.faces)} tris, clamp_cap={len(clamp_cap.faces)} tris")
    main_body = largest_flat_orientation(main_body)
    clamp_cap = largest_flat_orientation(clamp_cap)
    return main_body, clamp_cap


def repair_prize_chute(path: Path) -> trimesh.Trimesh:
    """Strip the sealed internal 6-vertex hollow void shell from `prize-chute.stl`."""
    raw = trimesh.load(path, force="mesh")
    parts = sorted(raw.split(only_watertight=False), key=lambda m: abs(m.volume), reverse=True)
    print(f"  prize-chute input shells: {len(parts)} (kept outer shell {len(parts[0].faces)} tris, dropped {len(parts)-1} internal void shell(s))")
    outer = parts[0]
    outer.fix_normals()
    return center_on_bed(outer)


def verify_stl(p: Path) -> bool:
    m = trimesh.load(p, force="mesh")
    parts = m.split(only_watertight=False)
    n_shells = len(parts)
    min_z = float(m.bounds[0, 2])
    wt = bool(m.is_watertight)
    tri_zmax = m.vertices[m.faces][:, :, 2].max(axis=1)
    bed_area = float(m.area_faces[(tri_zmax <= 0.05) & (m.face_normals[:, 2] < -0.95)].sum())
    ok_shells = (n_shells == 1) or (p.name == "deck-pillars.stl" and n_shells == 2)
    ok_z = abs(min_z) < 0.01
    min_bed = 25.0 if p.name == "claw-finger.stl" else 40.0
    ok = wt and ok_shells and ok_z and bed_area >= min_bed
    status = "OK" if ok else "FAIL"
    print(
        f"  [{status:4s}] {p.name:28s} | shells={n_shells} | wt={str(wt):5s} | "
        f"minZ={min_z:5.2f} | bed={bed_area:7.1f}mm2 | size={m.extents[0]:5.1f}x{m.extents[1]:5.1f}x{m.extents[2]:5.1f}"
    )
    return ok


def main() -> int:
    if "--round-brep" in sys.argv[1:]:
        import subprocess
        cmd = [
            "uv", "run", "--python", "3.11",
            "--with", "build123d", "--with", "trimesh", "--with", "scipy", "--with", "numpy",
            "python", "-u", str(ROOT / "tools" / "round_printed_parts.py"),
        ]
        print("Delegating to production B-Rep edge rounding pipeline:", " ".join(cmd))
        return subprocess.call(cmd, cwd=str(ROOT))

    if "--only-esp32-holder" in sys.argv[1:]:
        print("=== NecroClaw: Regenerating ONLY stl/esp32-holder.stl ===")
        esp32_holder = build_esp32_holder()
        out_path = STL_DIR / "esp32-holder.stl"
        esp32_holder.export(out_path)
        print(f"  generated esp32-holder.stl ({len(esp32_holder.faces)} tris, size={esp32_holder.extents.round(1)})")
        if not verify_stl(out_path):
            print("\nERROR: esp32-holder.stl failed verification!")
            return 1
        print("\nSUCCESS: esp32-holder.stl passed watertight, manifold & Z=0 checks.")
        return 0

    print("=== NecroClaw Deterministic STL Repair & Orientation ===")

    # 1. Special geometry repairs
    cage = repair_claw_cage(STL_DIR / "claw-cage.stl")
    cage.export(STL_DIR / "claw-cage.stl")

    carriage_main, clamp_cap = repair_carriage(STL_DIR / "carriage.stl")
    carriage_main.export(STL_DIR / "carriage.stl")
    clamp_cap.export(STL_DIR / "carriage-belt-clamp.stl")

    chute = repair_prize_chute(STL_DIR / "prize-chute.stl")
    chute.export(STL_DIR / "prize-chute.stl")

    # 2. Explicit optimal FDM orientations for critical strength parts
    # claw-finger: narrowest dim is width along X (~19 mm blade, curved in YZ) -> lay flat on side!
    finger = trimesh.load(STL_DIR / "claw-finger.stl", force="mesh")
    if finger.extents[2] > finger.extents[0]:
        finger.apply_transform(rot_matrix("y", 90.0))
    finger = center_on_bed(finger)
    finger.export(STL_DIR / "claw-finger.stl")

    # claw-link: thin 2.8 mm along X, 6.6 x 26.6 mm in YZ -> lay flat on X side so loops wrap both holes!
    link = trimesh.load(STL_DIR / "claw-link.stl", force="mesh")
    if link.extents[2] > link.extents[0]:
        link.apply_transform(rot_matrix("y", 90.0))
    link = center_on_bed(link)
    link.export(STL_DIR / "claw-link.stl")

    # claw-yoke: flip so wide flat base flange rests on Z=0
    yoke = trimesh.load(STL_DIR / "claw-yoke.stl", force="mesh")
    yoke = largest_flat_orientation(yoke)
    yoke.export(STL_DIR / "claw-yoke.stl")

    # 3. Remaining existing STLs: drop flat on largest outer axis face, centered at Z=0
    already_handled = {
        "claw-cage.stl",
        "carriage.stl",
        "carriage-belt-clamp.stl",
        "prize-chute.stl",
        "claw-finger.stl",
        "claw-link.stl",
        "claw-yoke.stl",
        "deck-pillars.stl",
        "esp32-holder.stl",
        "lcd-12864-mount.stl",
    }
    keep_as_is_flat = {
        "foot.stl",
        "gt2-20t-pulley.stl",
        "hoist-spool.stl",
        "deck-front-left.stl",
        "deck-front-right.stl",
        "deck-rear-left.stl",
        "deck-rear-right.stl",
        "board-tray.stl",
        "base-bracket.stl",
        "claw-nut-carrier.stl",
    }
    for p in sorted(STL_DIR.glob("*.stl")):
        if p.name in already_handled:
            continue
        mesh = trimesh.load(p, force="mesh")
        if p.name in keep_as_is_flat:
            mesh = center_on_bed(mesh)
        else:
            mesh = largest_flat_orientation(mesh)
        mesh.export(p)

    # deck-pillars intentionally holds 2 identical blocks; drop onto Z=0 cleanly
    pillars = trimesh.load(STL_DIR / "deck-pillars.stl", force="mesh")
    pillars = center_on_bed(pillars)
    pillars.export(STL_DIR / "deck-pillars.stl")

    # 4. Generate 2 new NecroClaw hardware mounts
    esp32_holder = build_esp32_holder()
    esp32_holder.export(STL_DIR / "esp32-holder.stl")
    print(f"  generated esp32-holder.stl ({len(esp32_holder.faces)} tris, size={esp32_holder.extents.round(1)})")

    lcd_mount = build_lcd_12864_mount()
    lcd_mount.export(STL_DIR / "lcd-12864-mount.stl")
    print(f"  generated lcd-12864-mount.stl ({len(lcd_mount.faces)} tris, size={lcd_mount.extents.round(1)})")

    # 5. Full verification gate across ALL STLs
    print("\n=== VERIFICATION REPORT ===")
    failures = 0
    for p in sorted(STL_DIR.glob("*.stl")):
        m = trimesh.load(p, force="mesh")
        parts = m.split(only_watertight=False)
        n_shells = len(parts)
        min_z = float(m.bounds[0, 2])
        wt = bool(m.is_watertight)
        # Check bed contact area at Z <= 0.05
        tri_zmax = m.vertices[m.faces][:, :, 2].max(axis=1)
        bed_area = float(m.area_faces[(tri_zmax <= 0.05) & (m.face_normals[:, 2] < -0.95)].sum())
        ok_shells = (n_shells == 1) or (p.name == "deck-pillars.stl" and n_shells == 2)
        ok_z = abs(min_z) < 0.01
        min_bed = 25.0 if p.name == "claw-finger.stl" else 40.0
        ok = wt and ok_shells and ok_z and bed_area >= min_bed
        status = "OK" if ok else "FAIL"
        if not ok:
            failures += 1
        print(
            f"  [{status:4s}] {p.name:28s} | shells={n_shells} | wt={str(wt):5s} | "
            f"minZ={min_z:5.2f} | bed={bed_area:7.1f}mm2 | size={m.extents[0]:5.1f}x{m.extents[1]:5.1f}x{m.extents[2]:5.1f}"
        )

    if failures:
        print(f"\nERROR: {failures} STL(s) failed verification!")
        return 1
    print(f"\nSUCCESS: All {len(list(STL_DIR.glob('*.stl')))} STLs passed watertight, manifold, orientation & Z=0 checks.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
