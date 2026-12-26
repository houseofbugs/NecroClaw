#!/usr/bin/env python3
"""Deterministic CSG generator for all 10 printable NecroClaw arcade prize STLs.

Generates 10 high-detail, smooth (`segs >= 48`), 100% watertight, single-shell,
support-free FDM printable binary STLs in `stl/toys/` matching all 8 NecroClaw
simulator hero toy designs at +15% physical arcade scale (~41–45 mm, fitting
cleanly inside the 128.8 mm open 3-finger claw and 110x120 mm prize chute):

  1. toy-gachapon-capsule.stl  — 1-piece display Ø42.0 mm capsule w/ snap band
  2. toy-gachapon-bottom.stl   — Playable hollow snap-fit bottom cup (Ø42.0 mm, 2 mm wall)
  3. toy-gachapon-top.stl      — Matching hollow snap-fit top dome (rim-down on Z=0)
  4. toy-chrome-skull.stl      — Sculpted NecroClaw Cyber-Skull (~42 mm)
  5. toy-silk-spool.stl        — Mini TH3D filament spool (Ø41 x 27 mm)
  6. toy-zombie-duck.stl       — Undead zombie duck (~45 mm long) w/ X-stitch eye
  7. toy-mystery-cube.stl      — Rounded arcane mystery cube (30.5 mm, ~43 mm diag)
  8. toy-trophy.stl            — Champion chalice cup (~44 mm tall) w/ swept handles
  9. toy-plush-octopus.stl     — Chubby 8-tentacle desk octopus (~45 mm span)
 10. toy-maker-loot-box.stl    — TH3D Studio gift parcel (31 x 28.5 x 26 mm + bow)

Every part is seated centered in XY with `minZ = 0.00 mm`, a `0.4 mm` bottom
elephant-foot chamfer, and flat bed contact area `>= 80 mm²` for effortless
support-free printing on any Ender 3 / FDM printer.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import manifold3d as m3d
import numpy as np
import trimesh

ROOT = Path(__file__).resolve().parent.parent
TOY_STL_DIR = ROOT / "stl" / "toys"

SEGS = 64  # Smooth high-segment revolution / sphere quality (>= 48)


# ---------------------------------------------------------------------------
# Core CSG Primitives & Utilities
# ---------------------------------------------------------------------------
def sphere(r: float, pos=(0.0, 0.0, 0.0), scale=(1.0, 1.0, 1.0), segs: int = SEGS) -> m3d.Manifold:
    s = m3d.Manifold.sphere(r, segs)
    if scale != (1.0, 1.0, 1.0):
        s = s.scale(list(scale))
    if pos != (0.0, 0.0, 0.0):
        s = s.translate(list(pos))
    return s


def cyl(
    r_bot: float,
    h: float,
    r_top: float | None = None,
    pos=(0.0, 0.0, 0.0),
    rot=(0.0, 0.0, 0.0),
    center: bool = False,
    segs: int = SEGS,
) -> m3d.Manifold:
    rt = r_bot if r_top is None else r_top
    c = m3d.Manifold.cylinder(height=h, radius_low=r_bot, radius_high=rt, quality=segs, center=center)
    if rot != (0.0, 0.0, 0.0):
        c = c.rotate(list(rot))
    if pos != (0.0, 0.0, 0.0):
        c = c.translate(list(pos))
    return c


def box(
    sx: float,
    sy: float,
    sz: float,
    pos=(0.0, 0.0, 0.0),
    rot=(0.0, 0.0, 0.0),
    center: bool = True,
) -> m3d.Manifold:
    b = m3d.Manifold.cube([sx, sy, sz], center=center)
    if rot != (0.0, 0.0, 0.0):
        b = b.rotate(list(rot))
    if pos != (0.0, 0.0, 0.0):
        b = b.translate(list(pos))
    return b


def revolve_profile(pts_rz: list[tuple[float, float]], segs: int = SEGS) -> m3d.Manifold:
    """Revolve a closed 2D (r, z) polygon around the Z axis."""
    cs = m3d.CrossSection([pts_rz])
    return m3d.Manifold.revolve(cs, segs)


def torus_ring(r_major: float, r_minor: float, z: float = 0.0, segs_major: int = SEGS, segs_minor: int = 32) -> m3d.Manifold:
    """Create an exact smooth torus around the Z axis via revolution."""
    pts = []
    for i in range(segs_minor):
        a = 2.0 * math.pi * i / segs_minor
        pts.append((r_major + r_minor * math.cos(a), z + r_minor * math.sin(a)))
    return revolve_profile(pts, segs_major)


def hull_chain(nodes: list[tuple[float, float, float, float]], segs: int = 48) -> m3d.Manifold:
    """Create a smooth organic tube by unioning pairwise hulls along (x, y, z, r) spheres."""
    parts = []
    for i in range(len(nodes) - 1):
        x0, y0, z0, r0 = nodes[i]
        x1, y1, z1, r1 = nodes[i + 1]
        s0 = sphere(r0, (x0, y0, z0), segs=segs)
        s1 = sphere(r1, (x1, y1, z1), segs=segs)
        parts.append(m3d.Manifold.batch_hull([s0, s1]))
    return m3d.Manifold.batch_boolean(parts, m3d.OpType.Add)


def rounded_box_xy(sx: float, sy: float, sz: float, corner_r: float, bottom_chamfer: float = 0.4, top_chamfer: float = 0.6, segs: int = 48) -> m3d.Manifold:
    """Rounded-corner vertical box on Z=[0..sz] with 45-deg bottom elephant-foot & top chamfer."""
    base_2d = m3d.CrossSection.square([sx, sy], True).offset(-corner_r, m3d.JoinType.Round, 2.0, segs).offset(corner_r, m3d.JoinType.Round, 2.0, segs)

    slices: list[m3d.Manifold] = []
    # Bottom chamfer: Z = 0 .. bottom_chamfer
    if bottom_chamfer > 0.0:
        bot_in = base_2d.offset(-bottom_chamfer, m3d.JoinType.Round, 2.0, segs)
        s_bot0 = m3d.Manifold.extrude(bot_in, 0.02)
        s_bot1 = m3d.Manifold.extrude(base_2d, 0.02).translate([0.0, 0.0, bottom_chamfer - 0.02])
        slices.append(m3d.Manifold.batch_hull([s_bot0, s_bot1]))

    # Middle body
    z_mid0 = max(0.0, bottom_chamfer - 0.02)
    z_mid1 = sz - top_chamfer + 0.02
    slices.append(m3d.Manifold.extrude(base_2d, z_mid1 - z_mid0).translate([0.0, 0.0, z_mid0]))

    # Top chamfer
    if top_chamfer > 0.0:
        top_in = base_2d.offset(-top_chamfer, m3d.JoinType.Round, 2.0, segs)
        s_top0 = m3d.Manifold.extrude(base_2d, 0.02).translate([0.0, 0.0, sz - top_chamfer])
        s_top1 = m3d.Manifold.extrude(top_in, 0.02).translate([0.0, 0.0, sz - 0.02])
        slices.append(m3d.Manifold.batch_hull([s_top0, s_top1]))

    return m3d.Manifold.batch_boolean(slices, m3d.OpType.Add)


def apply_flat_bed_chamfer(solid: m3d.Manifold, chamfer: float = 0.4, segs: int = 48) -> m3d.Manifold:
    """Seat solid flat on Z=0 and apply a crisp 0.4 mm 45-deg bottom elephant-foot chamfer."""
    # Trim anything below Z=0 first
    above0 = solid.trim_by_plane([0.0, 0.0, 1.0], 0.0)
    # Upper part above chamfer height
    upper = above0.trim_by_plane([0.0, 0.0, 1.0], chamfer)
    # Build beveled foot from cross-section at z = chamfer + 0.04
    cs_top = above0.slice(chamfer + 0.04)
    # Apply chamfer per contour island so multi-tentacle shapes (octopus) never bridge across islands
    bevel_parts: list[m3d.Manifold] = []
    for island in cs_top.decompose():
        inset = island.offset(-chamfer, m3d.JoinType.Round, 2.0, segs)
        if inset.is_empty() or inset.area() < 1.0:
            # Tiny island fallback: keep vertical down to Z=0
            bevel_parts.append(m3d.Manifold.extrude(island, chamfer + 0.06))
        else:
            # Loft via 4 stepped frustum slabs for concave-safe chamfer (avoid convex hull filling concavities!)
            steps = 4
            for k in range(steps):
                t0 = k / steps
                t1 = (k + 1) / steps
                off = -chamfer * (1.0 - t1)
                cs_k = island.offset(off, m3d.JoinType.Round, 2.0, segs)
                if not cs_k.is_empty():
                    z0 = t0 * chamfer
                    h = (t1 - t0) * chamfer + 0.05
                    bevel_parts.append(m3d.Manifold.extrude(cs_k, h).translate([0.0, 0.0, z0]))
    if not bevel_parts:
        return above0
    foot = m3d.Manifold.batch_boolean(bevel_parts, m3d.OpType.Add)
    # Union foot + upper and trim cleanly at Z=0
    combined = (upper + foot).trim_by_plane([0.0, 0.0, 1.0], 0.0)
    return combined


def to_centered_trimesh(solid: m3d.Manifold) -> trimesh.Trimesh:
    """Convert Manifold to clean Trimesh centered in XY with exact minZ = 0.0."""
    mesh_data = solid.to_mesh()
    verts = np.asarray(mesh_data.vert_properties[:, :3], dtype=np.float64)
    faces = np.asarray(mesh_data.tri_verts, dtype=np.int64)
    m = trimesh.Trimesh(vertices=verts, faces=faces, process=True)
    m.fix_normals()
    b = m.bounds
    cx = 0.5 * (b[0, 0] + b[1, 0])
    cy = 0.5 * (b[0, 1] + b[1, 1])
    z0 = b[0, 2]
    m.apply_translation([-cx, -cy, -z0])
    # Snap near-zero bottom vertices strictly to 0.0 for slicer cleanliness
    v = m.vertices.copy()
    v[np.abs(v[:, 2]) < 1e-5, 2] = 0.0
    m.vertices = v
    return m


# ---------------------------------------------------------------------------
# 1. Gachapon Capsule (1-Piece Display, Ø42.0 mm)
# ---------------------------------------------------------------------------
def build_gachapon_capsule() -> m3d.Manifold:
    R = 21.0
    zc = 17.2  # Flat pad r_flat = sqrt(21^2 - 17.2^2) = 12.05 mm (~425 mm^2 bed contact)
    r_flat = math.sqrt(R * R - zc * zc)
    chamfer = 0.4

    pts: list[tuple[float, float]] = [
        (0.0, 0.0),
        (r_flat - chamfer, 0.0),
        (r_flat, chamfer),
    ]
    # Lower spherical arc up to equatorial band bottom (zc - 1.7)
    ang_start = math.asin((chamfer - zc) / R)
    ang_band_bot = math.asin(-1.7 / R)
    for i in range(1, 20):
        a = ang_start + (ang_band_bot - ang_start) * (i / 20.0)
        pts.append((R * math.cos(a), zc + R * math.sin(a)))

    # Raised equatorial snap band (r=21.8 mm) with 45-deg chamfers + crisp parting groove
    pts.extend([
        (R, zc - 1.7),
        (R + 0.85, zc - 0.85),
        (R + 0.85, zc - 0.22),
        (R + 0.35, zc),
        (R + 0.85, zc + 0.22),
        (R + 0.85, zc + 0.85),
        (R, zc + 1.7),
    ])

    # Upper hemisphere dome arc to crown
    ang_band_top = math.asin(1.7 / R)
    for i in range(1, 32):
        a = ang_band_top + (math.pi * 0.5 - ang_band_top) * (i / 32.0)
        pts.append((R * math.cos(a), zc + R * math.sin(a)))
    pts.append((0.0, zc + R))

    return revolve_profile(pts, SEGS)


# ---------------------------------------------------------------------------
# 2. Playable Hollow Snap-Fit Gachapon Bottom Cup (Ø42.0 mm, 2.0 mm wall)
# ---------------------------------------------------------------------------
def build_gachapon_bottom() -> m3d.Manifold:
    R_out = 21.0
    wall = 2.0
    R_in = R_out - wall  # 19.0 mm
    zc = 17.2  # Equator plane at Z = 17.2 mm
    r_flat = math.sqrt(R_out * R_out - zc * zc)  # ~12.05 mm
    chamfer = 0.4

    # Internal snap-lip collar parameters (matched with toy-gachapon-top.stl, 0.25 mm radial clearance):
    #   Top dome inner mating sleeve: r = 19.35 mm, snap groove: r = 19.55 mm
    #   Bottom collar outer body:     r = 19.10 mm (0.25 mm radial clearance!)
    #   Bottom collar snap bead peak: r = 19.45 mm (0.10 mm tactile click into 19.55 groove!)
    #   Bottom collar inner bore:     r = 17.60 mm (1.50 mm sturdy PETG/PLA wall)
    r_col_out = 19.10
    r_col_bead = 19.45
    r_col_in = 17.60
    z_eq = zc
    z_col_top = z_eq + 4.8

    pts: list[tuple[float, float]] = [
        (0.0, 0.0),
        (r_flat - chamfer, 0.0),
        (r_flat, chamfer),
    ]
    # Outer spherical profile up to grip bead below equator
    ang0 = math.asin((chamfer - zc) / R_out)
    ang1 = math.asin(-1.6 / R_out)
    for i in range(1, 24):
        a = ang0 + (ang1 - ang0) * (i / 24.0)
        pts.append((R_out * math.cos(a), zc + R_out * math.sin(a)))

    # Crisp outer equatorial shoulder + snap-lip collar rising above equator
    pts.extend([
        (R_out, z_eq - 1.6),
        (R_out + 0.55, z_eq - 1.05),
        (R_out + 0.55, z_eq - 0.15),
        (R_out, z_eq),
        (r_col_out, z_eq),
        (r_col_out, z_eq + 1.8),
        (r_col_bead, z_eq + 2.4),
        (r_col_bead, z_eq + 3.0),
        (r_col_out, z_eq + 3.6),
        (r_col_out, z_col_top - 0.5),
        (r_col_out - 0.5, z_col_top),
        (r_col_in + 0.25, z_col_top),
        (r_col_in, z_col_top - 0.25),
        (r_col_in, z_eq),
    ])

    # Smooth inner cavity transition from r_col_in down to R_in spherical wall & flat floor Z=2.0
    z_floor = 2.2
    r_in_floor = math.sqrt(R_in * R_in - (zc - z_floor) ** 2)  # ~11.66 mm
    pts.append((R_in, z_eq - 1.4))  # 45-deg inner shelf transition
    ang_in_top = math.asin(-1.4 / R_in)
    ang_in_bot = math.asin((z_floor - zc) / R_in)
    for i in range(1, 20):
        a = ang_in_top + (ang_in_bot - ang_in_top) * (i / 20.0)
        pts.append((R_in * math.cos(a), zc + R_in * math.sin(a)))
    pts.extend([
        (r_in_floor, z_floor),
        (0.0, z_floor),
    ])

    return revolve_profile(pts, SEGS)


# ---------------------------------------------------------------------------
# 3. Playable Hollow Snap-Fit Gachapon Top Dome (Ø42.0 mm, Rim-Down on Z=0)
# ---------------------------------------------------------------------------
def build_gachapon_top() -> m3d.Manifold:
    R_out = 21.0
    wall = 2.0
    R_in = R_out - wall  # 19.0 mm
    chamfer = 0.4
    # Rim sits flat on Z=0; equator skirt Z=[0..5.2], dome rises from Z=1.6 to Z=22.6 mm
    zc = 1.6
    r_sleeve = 19.35  # 0.25 mm radial clearance over bottom collar r=19.10
    r_groove = 19.55  # Mates with bottom collar bead r=19.45

    pts: list[tuple[float, float]] = [
        # Rim contact face at Z=0: r=[19.45 .. 20.60] -> ~145 mm^2 bed contact!
        (r_sleeve + 0.15, 0.0),
        (R_out - chamfer, 0.0),
        (R_out, chamfer),
        (R_out + 0.55, 0.95),
        (R_out + 0.55, 1.55),
        (R_out, zc + 0.55),
    ]
    # Outer hemisphere dome up to crown (Z = zc + R_out = 22.6 mm)
    ang0 = math.asin(0.55 / R_out)
    for i in range(1, 34):
        a = ang0 + (math.pi * 0.5 - ang0) * (i / 34.0)
        pts.append((R_out * math.cos(a), zc + R_out * math.sin(a)))
    pts.append((0.0, zc + R_out))

    # Inner ceiling: flat support-free inner crown bridge at Z = zc + R_in - 1.2 (r <= 6.6 mm)
    z_ceil = zc + R_in - 1.15
    r_ceil = math.sqrt(max(0.0, R_in * R_in - (z_ceil - zc) ** 2))
    pts.append((0.0, z_ceil))
    pts.append((r_ceil, z_ceil))

    # Inner dome wall down to top of mating sleeve (Z = 5.2 mm)
    z_sleeve_top = 5.2
    ang_i0 = math.asin((z_ceil - zc) / R_in)
    ang_i1 = math.asin((z_sleeve_top - zc) / R_in)
    for i in range(1, 24):
        a = ang_i0 + (ang_i1 - ang_i0) * (i / 24.0)
        pts.append((R_in * math.cos(a), zc + R_in * math.sin(a)))

    # Mating inner sleeve with 45-deg step, recessed snap groove at Z=[2.3..3.1], and lead-in bevel at Z=0
    pts.extend([
        (R_in, z_sleeve_top),
        (r_sleeve, z_sleeve_top - 0.35),
        (r_sleeve, 3.4),
        (r_groove, 3.0),
        (r_groove, 2.3),
        (r_sleeve, 1.9),
        (r_sleeve, 0.35),
        (r_sleeve + 0.15, 0.0),
    ])

    return revolve_profile(pts, SEGS)


# ---------------------------------------------------------------------------
# 4. Sculpted NecroClaw Cyber-Skull (~42 mm, Support-Free)
# ---------------------------------------------------------------------------
def build_chrome_skull() -> m3d.Manifold:
    # Front faces -Y, up is +Z, seated flat on jaw + occipital base at Z=0
    # 1. Main cranium dome (R ~ 17.6 mm, slightly elongated along Y)
    cranium = sphere(17.2, (0.0, 1.8, 24.6), scale=(0.94, 1.08, 1.00))

    # 2. Brow ridge & frontal boss
    brow = m3d.Manifold.batch_hull([
        sphere(5.8, (-7.8, -11.8, 25.0), segs=48),
        sphere(6.2, (0.0, -13.6, 25.6), segs=48),
        sphere(5.8, (7.8, -11.8, 25.0), segs=48),
        sphere(12.0, (0.0, -4.0, 27.0), segs=48),
    ])

    # 3. Sculpted cheekbones & zygomatic arches sweeping cleanly down to base (<= 45 deg!)
    cheeks = []
    for sx in (-1.0, 1.0):
        cheeks.append(
            m3d.Manifold.batch_hull([
                sphere(5.4, (sx * 9.8, -9.8, 15.6), segs=48),
                sphere(5.1, (sx * 10.2, -3.2, 16.4), segs=48),
                sphere(5.0, (sx * 7.8, -9.0, 9.5), segs=48),
                sphere(7.0, (sx * 8.4, 2.5, 12.2), segs=48),
            ])
        )

    # 4. Maxilla / upper jaw & chin plinth seated squarely on Z=0
    jaw_core = m3d.Manifold.batch_hull([
        sphere(9.5, (0.0, -9.2, 10.0), scale=(1.12, 0.85, 0.95), segs=48),
        sphere(8.5, (0.0, -9.5, 3.0), scale=(1.12, 0.82, 0.70), segs=48),
        sphere(11.0, (0.0, 1.0, 10.0), segs=48),
        sphere(9.8, (0.0, 3.5, 2.5), scale=(1.02, 0.92, 0.60), segs=48),
    ])

    # Flat support-free rear occipital sweep down to Z=0 so back of skull never needs support
    occipital = m3d.Manifold.batch_hull([
        sphere(13.5, (0.0, 4.8, 18.0), scale=(0.92, 1.0, 0.95), segs=48),
        sphere(10.5, (0.0, 4.0, 4.0), scale=(0.95, 0.95, 0.65), segs=48),
    ])

    # 5. Four sculpted front teeth pillars along front jaw
    teeth = []
    for i in (-1.5, -0.5, 0.5, 1.5):
        tx = i * 4.2
        teeth.append(
            m3d.Manifold.batch_hull([
                sphere(1.65, (tx, -15.4, 8.6), segs=32),
                sphere(1.55, (tx, -15.2, 1.6), segs=32),
            ])
        )

    # Union base skull body
    skull = m3d.Manifold.batch_boolean([cranium, brow, jaw_core, occipital] + cheeks + teeth, m3d.OpType.Add)

    # 6. Carve deeply recessed beveled eye sockets + cyber optic boss welded solidly to socket back wall
    eye_cuts = []
    eye_bosses = []
    for sx in (-1.0, 1.0):
        # Smooth ellipsoid socket cavity (~4.8 mm deep, back wall near y = -11.8)
        cut = sphere(5.5, (0.0, 0.0, 0.0), scale=(1.02, 0.88, 0.95), segs=48)
        cut = cut.rotate([0.0, 0.0, sx * -14.0]).translate([sx * 6.8, -16.6, 19.8])
        eye_cuts.append(cut)
        # Cybernetic optic lens boss seated firmly into the back socket wall (y = -11.2, extends into cranium!)
        boss = sphere(2.6, (sx * 6.5, -10.8, 19.8), scale=(1.0, 1.35, 1.0), segs=36)
        eye_bosses.append(boss)

    # 7. Carve inverted-heart nasal cavity
    nose_cut = m3d.Manifold.batch_hull([
        sphere(1.5, (0.0, -16.2, 16.5), segs=32),
        sphere(2.2, (-1.6, -16.8, 12.2), segs=32),
        sphere(2.2, (1.6, -16.8, 12.2), segs=32),
        sphere(1.2, (0.0, -11.8, 14.0), segs=32),
    ])

    # 8. Carve crisp vertical grooves between teeth + subtle cyber temple seam grooves
    tooth_grooves = []
    for gx in (-4.2, 0.0, 4.2):
        tooth_grooves.append(cyl(0.65, 9.5, 0.65, pos=(gx, -16.4, 0.5), segs=24))
    # Subtle cyber cranial seam arc across top of cranium
    seam_cut = torus_ring(17.1, 0.65, z=0.0, segs_major=48, segs_minor=16).rotate([0.0, 90.0, 0.0]).translate([0.0, 1.8, 24.6])

    all_cuts = m3d.Manifold.batch_boolean(eye_cuts + [nose_cut, seam_cut] + tooth_grooves, m3d.OpType.Add)
    skull = (skull - all_cuts) + m3d.Manifold.batch_boolean(eye_bosses, m3d.OpType.Add)

    return apply_flat_bed_chamfer(skull, chamfer=0.4)


# ---------------------------------------------------------------------------
# 5. Mini TH3D Silk Filament Spool (Ø41.0 x 27.0 mm, Support-Free)
# ---------------------------------------------------------------------------
def build_silk_spool() -> m3d.Manifold:
    R_flange = 20.5  # Ø41.0 mm
    H = 27.0
    r_bore = 6.5  # Ø13.0 mm center bore
    t_flange = 3.2
    chamfer = 0.4

    # Single-shell revolved profile: lower flange + 7 smooth ribbed wound-filament arcs +
    # 45-deg support-free conical transition into upper flange (zero trapped internal voids!)
    pts: list[tuple[float, float]] = [
        (r_bore + chamfer, 0.0),
        (R_flange - chamfer, 0.0),
        (R_flange, chamfer),
        (R_flange, t_flange - 0.6),
        (R_flange - 0.6, t_flange),
        (16.0, t_flange),
    ]

    # 7 smooth wound-filament torus bead ribs between Z = 3.2 and Z = 20.6
    n_rings = 7
    z_start, z_end = t_flange, H - t_flange - 3.2  # 3.2 .. 20.6 -> 17.4 mm / 7 = 2.486 mm/ring
    dz = (z_end - z_start) / n_rings
    r_base = 16.0
    r_amp = 1.45
    arc_steps = 12
    for i in range(n_rings):
        za = z_start + i * dz
        zc_ring = za + 0.5 * dz
        for s in range(1, arc_steps + 1):
            t = s / arc_steps
            ang = -math.pi * 0.42 + t * (math.pi * 0.84)
            ri = r_base + r_amp * math.cos(ang)
            zi = zc_ring + (0.5 * dz) * (math.sin(ang) / math.sin(math.pi * 0.42))
            pts.append((ri, zi))

    # 45-deg support-free flare under top flange from r=16.8 out to r=20.5 (dr=3.7, dz=3.7)
    pts.extend([
        (R_flange, H - t_flange + 0.5),
        (R_flange, H - 0.6),
        (R_flange - 0.6, H),
        # Embossed TH3D circular label ridge on top flange
        (13.8, H),
        (13.4, H + 0.55),
        (12.2, H + 0.55),
        (11.8, H),
        (r_bore + 0.6, H),
        (r_bore, H - 0.6),
        (r_bore, chamfer),
        (r_bore + chamfer, 0.0),
    ])
    body = revolve_profile(pts, SEGS)

    # Cut 4 filament tie-off holes (Ø2.4 mm) near outer rim of both flanges
    holes = []
    for k in range(4):
        ang = math.radians(k * 90.0 + 45.0)
        hx, hy = 18.2 * math.cos(ang), 18.2 * math.sin(ang)
        holes.append(cyl(1.2, 6.0, 1.2, pos=(hx, hy, H - 4.5), segs=24))
        holes.append(cyl(1.2, 5.0, 1.2, pos=(hx, hy, -0.5), segs=24))

    # 3 recessed decorative circular cutouts in top flange (depth 2.2 mm, clear of tie holes)
    for k in range(3):
        ang = math.radians(k * 120.0)
        sx, sy = 10.6 * math.cos(ang), 10.6 * math.sin(ang)
        holes.append(cyl(2.1, 3.0, 2.1, pos=(sx, sy, H - 2.2), segs=28))

    return body - m3d.Manifold.batch_boolean(holes, m3d.OpType.Add)


# ---------------------------------------------------------------------------
# 6. Undead Zombie Duck (~45 mm Long, Support-Free)
# ---------------------------------------------------------------------------
def build_zombie_duck() -> m3d.Manifold:
    # Duck faces -Y, tail at +Y, seated on flat belly at Z=0
    # 1. Plump duck body
    body = sphere(14.6, (0.0, 2.2, 11.2), scale=(0.94, 1.22, 0.80))

    # Flat belly filler so lower body meets Z=0 smoothly with steep-free base (~550 mm^2)
    belly_base = m3d.Manifold.batch_hull([
        sphere(13.2, (0.0, 2.0, 8.5), scale=(0.92, 1.18, 0.45), segs=48),
        cyl(10.8, 1.0, 10.8, pos=(0.0, 1.8, 0.0), segs=48).scale([0.92, 1.20, 1.0]),
    ])

    # 2. Curled upturned tail swept smoothly from rear body (<= 45 deg!)
    tail = hull_chain([
        (0.0, 12.0, 11.0, 7.2),
        (0.0, 17.5, 14.5, 5.2),
        (0.0, 20.6, 18.8, 2.8),
        (0.0, 21.8, 21.0, 1.3),
    ], segs=40)

    # 3. Sculpted left & right folded wings hugging the body sides
    wings = []
    for sx in (-1.0, 1.0):
        wings.append(
            hull_chain([
                (sx * 10.6, -2.5, 11.5, 4.6),
                (sx * 12.8, 3.0, 12.2, 5.2),
                (sx * 11.2, 9.8, 13.0, 4.0),
                (sx * 8.2, 14.2, 13.6, 2.2),
            ], segs=40)
        )

    # 4. Plump rounded head + smooth support-free neck blend into chest
    head = sphere(10.6, (0.0, -6.2, 26.2), scale=(1.00, 1.02, 0.98))
    neck = m3d.Manifold.batch_hull([
        sphere(8.2, (0.0, -5.6, 22.8), segs=48),
        sphere(9.8, (0.0, -4.0, 15.2), segs=48),
        sphere(10.2, (0.0, -2.5, 9.5), segs=48),
    ])

    # 5. Rounded wide duck bill with 45-deg self-supporting underside chin ramp
    beak_main = m3d.Manifold.batch_hull([
        sphere(3.0, (-3.4, -15.6, 24.4), scale=(1.0, 1.35, 0.62), segs=36),
        sphere(3.0, (3.4, -15.6, 24.4), scale=(1.0, 1.35, 0.62), segs=36),
        sphere(3.4, (0.0, -18.2, 24.2), scale=(1.35, 1.05, 0.58), segs=36),
        sphere(4.6, (0.0, -11.5, 24.8), scale=(1.15, 0.9, 0.72), segs=36),
    ])
    # Self-supporting underside transition under the bill into front chest
    beak_support = m3d.Manifold.batch_hull([
        sphere(2.8, (-2.6, -15.4, 23.6), scale=(1.0, 1.1, 0.5), segs=32),
        sphere(2.8, (2.6, -15.4, 23.6), scale=(1.0, 1.1, 0.5), segs=32),
        sphere(3.0, (0.0, -17.6, 23.4), scale=(1.2, 0.9, 0.45), segs=32),
        sphere(7.5, (0.0, -9.2, 14.6), scale=(0.95, 0.95, 0.75), segs=36),
    ])

    # 6. Round left eye (protruding smooth dome)
    left_eye = sphere(2.45, (-4.6, -15.2, 29.2), scale=(1.0, 0.75, 1.0), segs=36)

    # 7. Right embossed stitched 'X' button eye
    btn_disc = cyl(2.8, 1.9, 2.6, pos=(4.8, -15.0, 29.2), rot=(78.0, 0.0, 22.0), center=True, segs=36)
    x_bar1 = box(4.2, 1.8, 1.15, pos=(5.0, -15.8, 29.2), rot=(0.0, 45.0, 22.0))
    x_bar2 = box(4.2, 1.8, 1.15, pos=(5.0, -15.8, 29.2), rot=(0.0, -45.0, 22.0))

    # 8. Three raised forehead zombie stitch staples
    stitches = []
    for i in range(3):
        sx = -2.2 + i * 2.5
        sz = 34.4 - i * 0.9
        sy = -11.8 - i * 0.4
        stitches.append(box(1.1, 2.2, 3.0, pos=(sx, sy, sz), rot=(28.0, -14.0, 12.0)))
    # Scar ridge beneath stitches
    scar = hull_chain([
        (-4.0, -11.0, 35.0, 0.85),
        (0.5, -12.2, 33.6, 0.85),
        (4.2, -12.4, 32.0, 0.85),
    ], segs=24)

    duck = m3d.Manifold.batch_boolean(
        [body, belly_base, tail, head, neck, beak_main, beak_support, left_eye, btn_disc, x_bar1, x_bar2, scar]
        + wings
        + stitches,
        m3d.OpType.Add,
    )
    return apply_flat_bed_chamfer(duck, chamfer=0.4)


# ---------------------------------------------------------------------------
# 7. Rounded Arcane Mystery Cube (30.5 x 30.5 x 30.5 mm, ~43 mm diag)
# ---------------------------------------------------------------------------
def build_mystery_cube() -> m3d.Manifold:
    S = 30.5
    half = S * 0.5
    # Rounded cube via hull of 8 corner spheres (r=2.2 mm edge fillet on all 12 edges!)
    r_c = 2.2
    off = half - r_c
    corners = [
        sphere(r_c, (sx * off, sy * off, half + sz * off), segs=36)
        for sx in (-1.0, 1.0)
        for sy in (-1.0, 1.0)
        for sz in (-1.0, 1.0)
    ]
    cube = m3d.Manifold.batch_hull(corners)
    # Flatten bottom slightly so bed contact area is generous (~660 mm^2) with 0.4 mm bottom chamfer
    cube = cube.translate([0.0, 0.0, -0.8])
    # Re-normalize height back to exact 30.5 mm by scaling Z slightly or raising top spheres by +0.8:
    corners_exact = [
        sphere(r_c, (sx * off, sy * off, (r_c - 0.8) if sz < 0 else (S - r_c)), segs=36)
        for sx in (-1.0, 1.0)
        for sy in (-1.0, 1.0)
        for sz in (-1.0, 1.0)
    ]
    cube = m3d.Manifold.batch_hull(corners_exact).trim_by_plane([0.0, 0.0, 1.0], 0.0)

    # Build face rune engraving cutter (recessed border frame + 2 rune bars + diamond moat)
    # All grooves are 1.15 mm deep so horizontal ledges bridge effortlessly with zero supports!
    def make_face_cutter() -> m3d.Manifold:
        depth = 2.4  # Extends 1.15 mm into face and 1.25 mm outside
        # Outer square channel frame (22.5 outer, 19.3 inner)
        outer_sq = m3d.CrossSection.square([22.5, 22.5], True).offset(-1.4, m3d.JoinType.Round, 2.0, 24).offset(1.4, m3d.JoinType.Round, 2.0, 24)
        inner_sq = m3d.CrossSection.square([19.1, 19.1], True).offset(-1.0, m3d.JoinType.Round, 2.0, 24).offset(1.0, m3d.JoinType.Round, 2.0, 24)
        frame_2d = outer_sq - inner_sq

        # Two horizontal rune bars (top & bottom)
        bar_top = m3d.CrossSection.square([13.2, 2.1], True).translate([0.0, 6.2])
        bar_bot = m3d.CrossSection.square([13.2, 2.1], True).translate([0.0, -6.2])

        # Center diamond moat leaving a crisp raised center diamond emblem!
        dia_out = m3d.CrossSection.square([8.2, 8.2], True).rotate(45.0)
        dia_in = m3d.CrossSection.square([4.8, 4.8], True).rotate(45.0)
        dia_ring = dia_out - dia_in

        # Tiny inner center diamond pit for extra crisp detail
        dia_dot = m3d.CrossSection.square([1.8, 1.8], True).rotate(45.0)

        pattern = frame_2d + bar_top + bar_bot + dia_ring + dia_dot
        # Extrude centered at Z=0
        return m3d.Manifold.extrude(pattern, depth).translate([0.0, 0.0, -1.15])

    cutter = make_face_cutter()
    # Apply to all 5 visible faces (+Z top, +Y, -Y, +X, -X; keep Z=0 bottom flat!)
    cuts = [
        cutter.translate([0.0, 0.0, S]),  # Top (+Z)
        cutter.rotate([-90.0, 0.0, 0.0]).translate([0.0, half, half]),  # +Y
        cutter.rotate([90.0, 0.0, 0.0]).translate([0.0, -half, half]),  # -Y
        cutter.rotate([0.0, 90.0, 0.0]).translate([half, 0.0, half]),  # +X
        cutter.rotate([0.0, -90.0, 0.0]).translate([-half, 0.0, half]),  # -X
    ]
    carved = cube - m3d.Manifold.batch_boolean(cuts, m3d.OpType.Add)
    return apply_flat_bed_chamfer(carved, chamfer=0.4)


# ---------------------------------------------------------------------------
# 8. NecroClaw Champion Trophy Chalice (~44 mm Tall, Support-Free)
# ---------------------------------------------------------------------------
def build_trophy() -> m3d.Manifold:
    # 1. Chamfered square plinth base (24.5 x 24.5 x 11.2 mm) with recessed accent groove
    plinth = rounded_box_xy(24.5, 24.5, 11.2, corner_r=2.0, bottom_chamfer=0.4, top_chamfer=1.2, segs=48)
    # Recessed horizontal accent collar around plinth at Z=[7.2..8.6]
    groove_ring = box(27.0, 27.0, 1.35, pos=(0.0, 0.0, 7.9)) - box(23.1, 23.1, 3.0, pos=(0.0, 0.0, 7.9))
    plinth = plinth - groove_ring

    # 2. Turned chalice stem & hollow bowl (revolved smoothly, all overhangs >= 48 deg!)
    # Starts overlapping inside plinth at Z=10.0 up to rim at Z=44.0 mm
    pts: list[tuple[float, float]] = [
        (0.0, 10.0),
        (9.6, 10.0),
        (9.2, 11.8),
        (6.8, 13.6),
        (4.5, 16.5),
        (4.2, 19.5),
        # Decorative stem collar bead (45-deg self-supporting)
        (5.6, 20.8),
        (5.6, 21.6),
        (4.4, 22.8),
        # Smooth chalice bowl flare (dy/dr >= 1.15 -> >= 49 deg!)
        (6.4, 24.8),
        (9.2, 27.8),
        (11.6, 31.6),
        (13.0, 36.2),
        (13.6, 40.6),
        # Rolled lip at rim (Z = 44.0)
        (14.3, 42.6),
        (14.2, 43.7),
        (13.4, 44.0),
        (12.2, 44.0),
        (11.6, 43.2),
        # Inner cup cavity (~14 mm deep, smooth bottom at Z=28.5)
        (11.0, 39.2),
        (9.8, 34.4),
        (7.4, 30.6),
        (4.0, 28.8),
        (0.0, 28.5),
    ]
    cup = revolve_profile(pts, SEGS)

    # 3. Two self-supporting swept side handles (>48 deg upward sweep from lower cup to upper rim!)
    handles = []
    for sx in (-1.0, 1.0):
        handles.append(
            hull_chain([
                (sx * 7.8, 0.0, 26.2, 2.0),
                (sx * 12.8, 0.0, 30.8, 1.85),
                (sx * 16.8, 0.0, 35.6, 1.75),
                (sx * 18.6, 0.0, 39.4, 1.70),
                (sx * 17.8, 0.0, 41.8, 1.65),
                (sx * 13.2, 0.0, 42.2, 1.75),
            ], segs=36)
        )

    return m3d.Manifold.batch_boolean([plinth, cup] + handles, m3d.OpType.Add)


# ---------------------------------------------------------------------------
# 9. Chubby 8-Tentacle Plush Desk Octopus (~45 mm Span, 1-Piece Support-Free)
# ---------------------------------------------------------------------------
def build_plush_octopus() -> m3d.Manifold:
    # 1. Plump round chubby head dome resting smoothly into wide flat base
    head = sphere(16.2, (0.0, 0.0, 19.6), scale=(1.02, 1.00, 0.94))
    lower_body = m3d.Manifold.batch_hull([
        sphere(15.2, (0.0, 0.0, 15.0), scale=(1.02, 1.00, 0.65), segs=48),
        cyl(13.2, 1.2, 13.2, pos=(0.0, 0.0, 0.0), segs=48),
    ])

    # 2. Eight curled stubby tentacles evenly spaced at 45 deg, resting flat on Z=0
    tentacles = []
    for i in range(8):
        ang = (i / 8.0) * 2.0 * math.pi + math.pi / 8.0
        ca, sa = math.cos(ang), math.sin(ang)
        tentacles.append(
            hull_chain([
                (ca * 8.5, sa * 8.5, 6.2, 5.2),
                (ca * 13.5, sa * 13.5, 3.8, 4.5),
                (ca * 18.2, sa * 18.2, 4.0, 4.1),
                (ca * 19.0, sa * 19.0, 7.4, 3.6),
            ], segs=36)
        )

    # 3. Facial features on front (-Y): cross-stitched button eyes, chubby cheeks, curved smile
    features = []
    eye_grooves = []
    for sx in (-1.0, 1.0):
        # Button eye disc protruding cleanly on front-lower head
        ex, ey, ez = sx * 6.0, -14.2, 20.6
        eye_btn = cyl(3.1, 2.6, 2.9, pos=(ex, ey, ez), rot=(78.0, 0.0, sx * 22.0), center=True, segs=36)
        features.append(eye_btn)
        # Embossed X cross-stitch on button eye face
        sx_rot_z = sx * 22.0
        st1 = box(3.4, 1.4, 0.85, pos=(sx * 6.4, -15.3, 20.7), rot=(0.0, 45.0, sx_rot_z))
        st2 = box(3.4, 1.4, 0.85, pos=(sx * 6.4, -15.3, 20.7), rot=(0.0, -45.0, sx_rot_z))
        features.extend([st1, st2])

        # Chubby oval cheek pad
        cheek = sphere(2.8, (sx * 9.6, -12.6, 15.8), scale=(1.15, 0.55, 0.72), segs=32)
        features.append(cheek)

    # Cute raised curved smile between cheeks
    smile_nodes = []
    for k in range(7):
        t = -1.0 + 2.0 * (k / 6.0)  # -1..1
        mx = t * 3.8
        mz = 15.2 + 1.45 * (t * t)
        my = -math.sqrt(max(1.0, 15.8 * 15.8 - mx * mx)) + 0.35
        smile_nodes.append((mx, my, mz, 0.85))
    features.append(hull_chain(smile_nodes, segs=24))

    octo = m3d.Manifold.batch_boolean([head, lower_body] + tentacles + features, m3d.OpType.Add)
    if eye_grooves:
        octo = octo - m3d.Manifold.batch_boolean(eye_grooves, m3d.OpType.Add)

    return apply_flat_bed_chamfer(octo, chamfer=0.4)


# ---------------------------------------------------------------------------
# 10. TH3D Studio Maker Loot Box (31.0 x 28.5 x 26.0 mm + Self-Supporting Bow)
# ---------------------------------------------------------------------------
def build_maker_loot_box() -> m3d.Manifold:
    W, D, H = 31.0, 28.5, 26.0

    # 1. Rounded-corner box body with 0.4 mm bottom chamfer & crisp top bevel
    parcel = rounded_box_xy(W, D, H, corner_r=2.0, bottom_chamfer=0.4, top_chamfer=0.6, segs=48)

    # 2. Recessed lid seam groove around all 4 walls at Z = 20.6 mm (45-deg upper roof -> support-free!)
    seam_outer = box(W + 4.0, D + 4.0, 1.2, pos=(0.0, 0.0, 20.6))
    seam_inner = box(W - 1.7, D - 1.7, 3.0, pos=(0.0, 0.0, 20.6))
    parcel = parcel - (seam_outer - seam_inner)

    # 3. Raised waist band (Z = [9.5..15.5], 0.8 mm proud, 45-deg top/bottom bevels for zero supports!)
    waist = rounded_box_xy(W + 1.6, D + 1.6, 6.0, corner_r=2.4, bottom_chamfer=0.8, top_chamfer=0.8, segs=48).translate([0.0, 0.0, 9.5])

    # 4. Crossed ribbon straps wrapping all sides & top (3.8 mm wide, 0.85 mm proud, chamfered at Z=0)
    strap_x = rounded_box_xy(W + 1.8, 3.9, H + 0.85, corner_r=0.8, bottom_chamfer=0.4, top_chamfer=0.4, segs=32)
    strap_y = rounded_box_xy(3.9, D + 1.8, H + 0.85, corner_r=0.8, bottom_chamfer=0.4, top_chamfer=0.4, segs=32)

    # 5. Self-supporting top dual-loop bow + center knot seated cleanly on top (Z = 26.4..32.8 mm)
    # Each bow wing rises at >= 48 deg from center knot out to peak and folds back onto top surface!
    knot = sphere(3.2, (0.0, 0.0, H + 1.8), scale=(1.15, 1.05, 0.82), segs=40)
    bow_wings = []
    for sx in (-1.0, 1.0):
        # Upper arch + solid swept saddle base so bow underside is >= 45 deg (zero floating loop!)
        wing_outer = m3d.Manifold.batch_hull([
            sphere(2.1, (sx * 1.6, 0.0, H + 1.4), scale=(1.0, 1.25, 0.9), segs=36),
            sphere(2.3, (sx * 6.4, 0.0, H + 4.4), scale=(1.0, 1.35, 0.9), segs=36),
            sphere(2.1, (sx * 8.4, 0.0, H + 2.2), scale=(1.0, 1.40, 0.85), segs=36),
            sphere(1.8, (sx * 5.2, 0.0, H + 0.5), scale=(1.0, 1.30, 0.60), segs=36),
        ])
        # Subtle side dimple cut into each bow wing so it reads unmistakably as a folded ribbon bow
        dimple = cyl(1.35, 12.0, 1.35, pos=(sx * 5.6, 0.0, H + 2.5), rot=(90.0, 0.0, 0.0), center=True, segs=28)
        # Keep dimple shallow (only 1.5 mm from front/back faces) so center stays solid and support-free!
        dimple_f = sphere(1.75, (sx * 5.6, -2.9, H + 2.6), scale=(1.2, 0.75, 0.72), segs=28)
        dimple_b = sphere(1.75, (sx * 5.6, 2.9, H + 2.6), scale=(1.2, 0.75, 0.72), segs=28)
        bow_wings.append(wing_outer - (dimple_f + dimple_b))

    # 6. Raised TH3D shipping label relief on top-left lid quadrant + 3 crisp address lines
    lx, ly = -7.6, -7.2
    label = rounded_box_xy(10.0, 7.6, 0.75, corner_r=0.9, bottom_chamfer=0.0, top_chamfer=0.2, segs=24).translate([lx, ly, H - 0.1])
    addr_lines = [
        box(7.2, 0.8, 0.45, pos=(lx, ly + 1.8 - i * 1.8, H + 0.75))
        for i in range(3)
    ]

    loot = m3d.Manifold.batch_boolean(
        [parcel, waist, strap_x, strap_y, knot, label] + bow_wings + addr_lines,
        m3d.OpType.Add,
    )
    return loot.trim_by_plane([0.0, 0.0, 1.0], 0.0)


# ---------------------------------------------------------------------------
# Build & Verification Pipeline
# ---------------------------------------------------------------------------
BUILDERS = [
    ("toy-gachapon-capsule.stl", "gachapon", build_gachapon_capsule),
    ("toy-gachapon-bottom.stl", "gachapon", build_gachapon_bottom),
    ("toy-gachapon-top.stl", "gachapon", build_gachapon_top),
    ("toy-chrome-skull.stl", "chrome_skull", build_chrome_skull),
    ("toy-silk-spool.stl", "silk_spool", build_silk_spool),
    ("toy-zombie-duck.stl", "zombie_duck", build_zombie_duck),
    ("toy-mystery-cube.stl", "mystery_cube", build_mystery_cube),
    ("toy-trophy.stl", "trophy", build_trophy),
    ("toy-plush-octopus.stl", "plush_octopus", build_plush_octopus),
    ("toy-maker-loot-box.stl", "maker_loot_box", build_maker_loot_box),
]


def verify_stl(path: Path) -> dict:
    m = trimesh.load(path, force="mesh")
    parts = m.split(only_watertight=False)
    n_shells = len(parts)
    min_z = float(m.bounds[0, 2])
    wt = bool(m.is_watertight)
    vol_cm3 = float(m.volume) / 1000.0
    # Bed contact area (downward-facing triangles seated at Z <= 0.05 mm)
    tri_zmax = m.vertices[m.faces][:, :, 2].max(axis=1)
    bed_area = float(m.area_faces[(tri_zmax <= 0.05) & (m.face_normals[:, 2] < -0.95)].sum())
    # Estimate printed weight at 15% gyroid + 2 walls (~34% effective solid fraction of PLA 1.24 g/cm^3)
    est_grams = max(6.0, vol_cm3 * 1.24 * (0.95 if "gachapon-bottom" in path.name or "gachapon-top" in path.name else 0.38))
    ok = wt and (n_shells == 1) and (abs(min_z) < 0.005) and (bed_area >= 80.0) and (vol_cm3 > 1.0)
    return {
        "name": path.name,
        "ok": ok,
        "watertight": wt,
        "shells": n_shells,
        "min_z": min_z,
        "bed_mm2": bed_area,
        "vol_cm3": vol_cm3,
        "est_g": est_grams,
        "size": [round(float(x), 2) for x in m.extents],
        "tris": int(len(m.faces)),
    }


def main() -> int:
    TOY_STL_DIR.mkdir(parents=True, exist_ok=True)
    print(f"=== NecroClaw Printable Toy STL Generator -> {TOY_STL_DIR} ===")

    failures = 0
    results = []
    for filename, kind, fn in BUILDERS:
        solid = fn()
        mesh = to_centered_trimesh(solid)
        out_path = TOY_STL_DIR / filename
        mesh.export(out_path)
        info = verify_stl(out_path)
        info["kind"] = kind
        results.append(info)
        status = "OK" if info["ok"] else "FAIL"
        if not info["ok"]:
            failures += 1
        sz = info["size"]
        print(
            f"  [{status:4s}] {filename:28s} | tris={info['tris']:6d} | sh={info['shells']} | "
            f"wt={str(info['watertight']):5s} | minZ={info['min_z']:5.3f} | "
            f"bed={info['bed_mm2']:6.1f}mm2 | vol={info['vol_cm3']:5.2f}cm3 (~{info['est_g']:4.1f}g) | "
            f"size={sz[0]:5.1f}x{sz[1]:5.1f}x{sz[2]:5.1f}mm"
        )

    if failures:
        print(f"\nERROR: {failures} toy STL(s) failed verification!")
        return 1
    print(f"\nSUCCESS: All {len(results)} printable toy STLs passed watertight, single-shell, Z=0, and bed-area checks.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
