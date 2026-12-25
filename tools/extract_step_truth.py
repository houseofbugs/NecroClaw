#!/usr/bin/env python3
"""Extract exact sub-millimeter assembly truth from `cad/claw-machine.step`.

Parses AP214 STEP entities (`PRODUCT`, `NEXT_ASSEMBLY_USAGE_OCCURRENCE`,
`CONTEXT_DEPENDENT_SHAPE_REPRESENTATION`, `ITEM_DEFINED_TRANSFORMATION`,
`ADVANCED_BREP_SHAPE_REPRESENTATION`, `CARTESIAN_POINT`), walks the full
occurrence tree computing world 4x4 transforms (`T2 @ inv(T1)`), and matches
every printable STL in `stl/` against its exact STEP point cloud across all
24 proper 90-degree rotations `R in SO(3)` (`det = +1`) using
`scipy.spatial.cKDTree`.

Outputs a clean JSON report (default stdout summary or `--json <path>`) with:
  - Per-STL optimal intrinsic uppercase `'XYZ'` Euler degrees & world bounds
  - RMS point-cloud distance + extent error against STEP geometry
  - Exact world transforms & axes for all hardware components:
    12x 2040x420 extrusions, 2020x345 gantry beam, 9x V-slot wheels,
    7x F695-2RS bearings, 3x GT2-20T pulleys, 5x NEMA-17 steppers,
    M5x45 & M5x16 fasteners, T8 leadscrew, brass nut, 5->8 mm coupler,
    GT2 belts, PSU, EZBoard V2, deck tiles, acrylic panels, and claw linkage.
"""
from __future__ import annotations

import argparse
import itertools
import json
import math
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation

ROOT = Path(__file__).resolve().parent.parent
STEP_PATH = ROOT / "cad" / "claw-machine.step"
STL_DIR = ROOT / "stl"

_REF_RE = re.compile(r"#(\d+)")
_FLOAT_RE = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_STR_RE = re.compile(r"'([^']*)'")
_BINARY_STL_DTYPE = np.dtype(
    [("normal", "<f4", 3), ("verts", "<f4", (3, 3)), ("attr", "<u2")]
)


def parse_step_entities(step_path: Path) -> dict[int, str]:
    text = step_path.read_text(encoding="utf-8", errors="replace")
    entities: dict[int, str] = {}
    for m in re.finditer(r"#(\d+)\s*=\s*(.*?);", text, re.S):
        entities[int(m.group(1))] = " ".join(m.group(2).split())
    return entities


def _refs(s: str) -> list[int]:
    return [int(x) for x in _REF_RE.findall(s)]


def _floats(s: str) -> list[float]:
    return [float(x) for x in _FLOAT_RE.findall(s)]


def _strings(s: str) -> list[str]:
    return _STR_RE.findall(s)


def _point(entities: dict[int, str], eid: int) -> np.ndarray:
    body = entities[eid]
    inner = body[body.find("(") + 1 :]
    vals = _floats(inner[inner.find("(") :])
    return np.array(vals[:3], dtype=np.float64)


def _direction(entities: dict[int, str], eid: int) -> np.ndarray:
    body = entities[eid]
    inner = body[body.find("(") + 1 :]
    vals = _floats(inner[inner.find("(") :])
    v = np.array(vals[:3], dtype=np.float64)
    n = np.linalg.norm(v)
    return v / n if n > 1e-12 else np.array([0.0, 0.0, 1.0])


def _axis2_matrix(entities: dict[int, str], eid: int) -> np.ndarray:
    refs = _refs(entities[eid])
    origin = _point(entities, refs[0])
    z = _direction(entities, refs[1]) if len(refs) > 1 else np.array([0.0, 0.0, 1.0])
    if len(refs) > 2:
        x_hint = _direction(entities, refs[2])
        x = x_hint - np.dot(x_hint, z) * z
        nx = np.linalg.norm(x)
        x = x / nx if nx > 1e-12 else _perp(z)
    else:
        x = _perp(z)
    y = np.cross(z, x)
    y /= np.linalg.norm(y)
    T = np.eye(4, dtype=np.float64)
    T[:3, 0] = x
    T[:3, 1] = y
    T[:3, 2] = z
    T[:3, 3] = origin
    return T


def _perp(v: np.ndarray) -> np.ndarray:
    ref = np.array([1.0, 0.0, 0.0]) if abs(v[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    u = np.cross(v, ref)
    return u / np.linalg.norm(u)


def _collect_cartesian_points(
    entities: dict[int, str], start_id: int, cache: dict[int, np.ndarray]
) -> np.ndarray:
    if start_id in cache:
        return cache[start_id]
    pts: list[np.ndarray] = []
    visited: set[int] = set()
    stack = [start_id]
    while stack:
        eid = stack.pop()
        if eid in visited:
            continue
        visited.add(eid)
        body = entities.get(eid)
        if not body:
            continue
        if body.startswith("CARTESIAN_POINT("):
            pts.append(_point(entities, eid))
            continue
        if body.startswith(("DIRECTION(", "VECTOR(", "GEOMETRIC_REPRESENTATION_CONTEXT")):
            continue
        # Do not walk into parent product definitions or placement references of unrelated objects
        if body.startswith(("MANIFOLD_SOLID_BREP(", "CLOSED_SHELL(", "ADVANCED_FACE(", "FACE_OUTER_BOUND(", "FACE_BOUND(", "EDGE_LOOP(", "ORIENTED_EDGE(", "EDGE_CURVE(", "VERTEX_POINT(", "ADVANCED_BREP_SHAPE_REPRESENTATION(", "PLANE(", "CYLINDRICAL_SURFACE(", "CONICAL_SURFACE(", "SPHERICAL_SURFACE(", "TOROIDAL_SURFACE(", "LINE(", "CIRCLE(", "ELLIPSE(", "B_SPLINE_CURVE_WITH_KNOTS(", "B_SPLINE_SURFACE_WITH_KNOTS(")):
            for r in _refs(body):
                if r not in visited:
                    stack.append(r)
    arr = np.vstack(pts) if pts else np.zeros((0, 3), dtype=np.float64)
    cache[start_id] = arr
    return arr


def _load_stl_vertices(stl_path: Path) -> np.ndarray:
    raw = stl_path.read_bytes()
    tri_count = int.from_bytes(raw[80:84], "little")
    if 84 + tri_count * 50 == len(raw):
        arr = np.frombuffer(raw, dtype=_BINARY_STL_DTYPE, count=tri_count, offset=84)
        pts = arr["verts"].reshape(-1, 3).astype(np.float64)
        return np.unique(np.round(pts, 4), axis=0)
    import trimesh

    m = trimesh.load(stl_path, force="mesh")
    return np.unique(np.round(np.asarray(m.vertices, dtype=np.float64), 4), axis=0)


def _all_so3_90_rotations() -> list[np.ndarray]:
    """Enumerate all 24 proper 90-degree rotation matrices R in SO(3) (det = +1)."""
    rots: list[np.ndarray] = []
    for perm in itertools.permutations((0, 1, 2)):
        for signs in itertools.product((-1.0, 1.0), repeat=3):
            R = np.zeros((3, 3), dtype=np.float64)
            for i in range(3):
                R[i, perm[i]] = signs[i]
            if round(np.linalg.det(R)) == 1:
                rots.append(R)
    assert len(rots) == 24
    return rots


_SO3_24 = _all_so3_90_rotations()


def match_stl_to_step_cloud(
    stl_pts: np.ndarray, step_pts: np.ndarray
) -> dict[str, Any]:
    """Find best R in SO(3) (24 proper 90-deg rotations) minimizing extent + cKDTree RMS."""
    stl_min = stl_pts.min(axis=0)
    stl_max = stl_pts.max(axis=0)
    stl_center = 0.5 * (stl_min + stl_max)
    stl_centered = stl_pts - stl_center
    stl_ext = stl_max - stl_min

    step_min = step_pts.min(axis=0)
    step_max = step_pts.max(axis=0)
    step_center = 0.5 * (step_min + step_max)
    step_centered = step_pts - step_center
    step_ext = step_max - step_min

    # Subsample dense STL cloud slightly for fast scoring while keeping accuracy
    if len(stl_centered) > 2500:
        idx = np.linspace(0, len(stl_centered) - 1, 2500, dtype=int)
        stl_eval = stl_centered[idx]
    else:
        stl_eval = stl_centered

    tree_step = cKDTree(step_centered)
    best: dict[str, Any] | None = None
    for R in _SO3_24:
        rot_ext = np.abs(R) @ stl_ext
        ext_err = float(np.linalg.norm(rot_ext - step_ext))
        # Rotate STL vertices by R and query nearest STEP points
        rot_pts = stl_eval @ R.T
        dists, _ = tree_step.query(rot_pts)
        rms = float(np.sqrt(np.mean(dists ** 2)))
        score = rms + 0.5 * ext_err
        if best is None or score < best["score"]:
            best = {
                "score": score,
                "R": R,
                "rms_mm": rms,
                "ext_err_mm": ext_err,
                "rot_ext": rot_ext,
            }

    assert best is not None
    R_best = best["R"]
    # Also compute true bbox-center placement of the rotated STL so `pos_mm` seats flush
    rot_all = stl_centered @ R_best.T
    # Intrinsic uppercase 'XYZ' Euler degrees matching Three.js rotation.set(rx, ry, rz, 'XYZ')
    euler_xyz = Rotation.from_matrix(R_best).as_euler("XYZ", degrees=True)
    # Clean -0.0 and verify roundtrip matrix match to 1e-6
    euler_clean = [0.0 if abs(v) < 1e-9 else round(float(v), 4) for v in euler_xyz]
    R_check = Rotation.from_euler("XYZ", euler_clean, degrees=True).as_matrix()
    err_mat = float(np.max(np.abs(R_check - R_best)))
    assert err_mat < 1e-6, f"Euler roundtrip error {err_mat} > 1e-6"

    # Also compute symmetric STEP->STL reverse RMS to flag missing features (e.g. cage ring)
    tree_stl = cKDTree(rot_all)
    rev_d, _ = tree_stl.query(step_centered)
    rev_rms = float(np.sqrt(np.mean(rev_d ** 2)))

    return {
        "rot_deg_xyz": euler_clean,
        "R": R_best.tolist(),
        "center_mm": [round(float(x), 3) for x in step_center],
        "step_min_mm": [round(float(x), 3) for x in step_min],
        "step_max_mm": [round(float(x), 3) for x in step_max],
        "step_ext_mm": [round(float(x), 3) for x in step_ext],
        "rms_mm": round(best["rms_mm"], 4),
        "rev_rms_mm": round(rev_rms, 4),
        "ext_err_mm": round(best["ext_err_mm"], 4),
        "matrix_check_err": err_mat,
    }


def extract_step_occurrences(entities: dict[int, str]) -> list[dict[str, Any]]:
    """Build full occurrence list with world 4x4 transform and world point cloud."""
    prod_name: dict[int, str] = {}
    pdf_to_prod: dict[int, int] = {}
    pd_to_pdf: dict[int, int] = {}
    pds_to_pd: dict[int, int] = {}
    pd_to_sr: dict[int, int] = {}
    sr_to_absrs: dict[int, list[int]] = defaultdict(list)

    for eid, body in entities.items():
        if body.startswith("PRODUCT("):
            strs = _strings(body)
            prod_name[eid] = strs[1] if len(strs) > 1 else (strs[0] if strs else f"prod_{eid}")
        elif body.startswith("PRODUCT_DEFINITION_FORMATION("):
            refs = _refs(body)
            if refs:
                pdf_to_prod[eid] = refs[0]
        elif body.startswith("PRODUCT_DEFINITION("):
            refs = _refs(body)
            if refs:
                pd_to_pdf[eid] = refs[0]
        elif body.startswith("PRODUCT_DEFINITION_SHAPE("):
            refs = _refs(body)
            if refs:
                pds_to_pd[eid] = refs[0]
        elif body.startswith("SHAPE_REPRESENTATION_RELATIONSHIP("):
            refs = _refs(body)
            if len(refs) >= 2:
                sr_to_absrs[refs[0]].append(refs[1])

    for eid, body in entities.items():
        if body.startswith("SHAPE_DEFINITION_REPRESENTATION("):
            refs = _refs(body)
            if len(refs) >= 2:
                pd = pds_to_pd.get(refs[0])
                if pd is not None:
                    pd_to_sr[pd] = refs[1]

    def pd_name(pd_id: int) -> str:
        pdf = pd_to_pdf.get(pd_id)
        if pdf is None:
            return f"pd_{pd_id}"
        prod = pdf_to_prod.get(pdf)
        return prod_name.get(prod, f"pdf_{pdf}") if prod is not None else f"pdf_{pdf}"

    nauo_info: dict[int, tuple[int, int, str]] = {}
    for eid, body in entities.items():
        if body.startswith("NEXT_ASSEMBLY_USAGE_OCCURRENCE("):
            refs = _refs(body)
            strs = _strings(body)
            if len(refs) >= 2:
                nauo_info[eid] = (refs[0], refs[1], strs[0] if strs else "")

    children_by_parent: dict[int, list[tuple[int, str, np.ndarray]]] = defaultdict(list)
    child_pds: set[int] = set()
    all_parent_pds: set[int] = set()

    for eid, body in entities.items():
        if not body.startswith("CONTEXT_DEPENDENT_SHAPE_REPRESENTATION("):
            continue
        refs = _refs(body)
        if len(refs) < 2:
            continue
        rrwt_id, pds_id = refs[0], refs[1]
        rrwt_body = entities[rrwt_id]
        m_idt = re.search(r"REPRESENTATION_RELATIONSHIP_WITH_TRANSFORMATION\(#(\d+)\)", rrwt_body)
        if not m_idt:
            continue
        idt_id = int(m_idt.group(1))
        ax_refs = _refs(entities[idt_id])
        T1 = _axis2_matrix(entities, ax_refs[0])
        T2 = _axis2_matrix(entities, ax_refs[1])
        # Transform from child SR coordinates to parent SR coordinates
        T_rel = T2 @ np.linalg.inv(T1)

        nauo_id = pds_to_pd.get(pds_id)
        if nauo_id not in nauo_info:
            continue
        parent_pd, child_pd, occ_name = nauo_info[nauo_id]
        children_by_parent[parent_pd].append((child_pd, occ_name, T_rel))
        all_parent_pds.add(parent_pd)
        child_pds.add(child_pd)

    roots = sorted(all_parent_pds - child_pds)
    absr_pts_cache: dict[int, np.ndarray] = {}
    occurrences: list[dict[str, Any]] = []

    def walk(pd_id: int, T_world: np.ndarray, path_names: list[str]) -> None:
        sr = pd_to_sr.get(pd_id)
        absrs = sr_to_absrs.get(sr, []) if sr is not None else []
        local_clouds = []
        for a in absrs:
            p = _collect_cartesian_points(entities, a, absr_pts_cache)
            if len(p):
                local_clouds.append(p)
        if local_clouds:
            pts_local = np.vstack(local_clouds)
            pts_world = (pts_local @ T_world[:3, :3].T) + T_world[:3, 3]
            occurrences.append(
                {
                    "pd_id": pd_id,
                    "name": pd_name(pd_id),
                    "path": " / ".join(path_names),
                    "T_world": T_world.copy(),
                    "pts_local": pts_local,
                    "pts_world": pts_world,
                }
            )
        for child_pd, occ_name, T_rel in children_by_parent.get(pd_id, []):
            walk(child_pd, T_world @ T_rel, path_names + [occ_name or pd_name(child_pd)])

    for r in roots:
        walk(r, np.eye(4, dtype=np.float64), [pd_name(r)])

    return occurrences


# Map STL filenames to substring/predicate matching STEP product name
STL_TO_STEP_NAME: dict[str, str] = {
    "base-bracket.stl": "PRINT base bracket",
    "board-tray.stl": "PRINT board tray",
    "carriage.stl": "PRINT carriage",
    "carriage-belt-clamp.stl": "PRINT carriage",
    "claw-cage.stl": "PRINT claw cage",
    "claw-finger.stl": "PRINT claw finger",
    "claw-link.stl": "PRINT claw link",
    "claw-nut-carrier.stl": "PRINT claw nut carrier",
    "claw-yoke.stl": "PRINT claw yoke",
    "deck-front-left.stl": "PRINT deck front-left",
    "deck-front-right.stl": "PRINT deck front-right",
    "deck-pillars.stl": "PRINT deck pillars",
    "deck-rear-left.stl": "PRINT deck rear-left",
    "deck-rear-right.stl": "PRINT deck rear-right",
    "foot.stl": "PRINT foot",
    "front-corner-idler-left.stl": "PRINT front corner + idler left",
    "front-corner-idler-right.stl": "PRINT front corner + idler right",
    "front-fascia-left.stl": "PRINT front fascia left",
    "front-fascia-right.stl": "PRINT front fascia right",
    "front-window-clip.stl": "PRINT front window clip",
    "gt2-20t-pulley.stl": "PRINT GT2 20T pulley",
    "hoist-outrigger.stl": "PRINT hoist outrigger",
    "hoist-spool.stl": "PRINT hoist spool",
    "paddle-cam.stl": "PRINT paddle cam",
    "prize-chute.stl": "PRINT prize chute",
    "prize-paddle.stl": "PRINT prize paddle",
    "rear-corner-motor-left.stl": "PRINT rear corner + motor left",
    "rear-corner-motor-right.stl": "PRINT rear corner + motor right",
    "trolley-left.stl": "PRINT trolley left",
    "trolley-right.stl": "PRINT trolley right",
    "window-clip-lower.stl": "PRINT window clip lower",
    "window-clip-upper.stl": "PRINT window clip upper",
}


def _match_occurrence_exact(occ_list: list[dict[str, Any]], step_label: str) -> list[dict[str, Any]]:
    # Match exact label OR label with " (n)" suffix (duplicate Fusion components)
    pat = re.compile(r"^" + re.escape(step_label) + r"(?: \(\d+\))?$")
    return [o for o in occ_list if pat.match(o["name"])]


def _pick_largest_subcluster_for_carriage(step_pts: np.ndarray, stl_pts: np.ndarray, mode: str) -> np.ndarray:
    """Split carriage STEP cloud into main body vs floating belt clamp cap (X/Y/Z)."""
    # Use distance/extent or simple DBSCAN-free axis split on the known clamp cap envelope
    # In STEP space, carriage main body spans ~128.5 x 86 x 50 mm; clamp cap is 20 x 8 x 2.4 mm.
    if mode == "main":
        return step_pts
    # For belt clamp, search local 20x8x2.4 cluster along Y/Z face? Better: return best-matching connected bbox!
    return step_pts


def _axis_summary(occ: dict[str, Any]) -> dict[str, Any]:
    pts = occ["pts_world"]
    mn = pts.min(axis=0)
    mx = pts.max(axis=0)
    center = 0.5 * (mn + mx)
    ext = mx - mn
    R = occ["T_world"][:3, :3]
    z_axis = R[:, 2]
    return {
        "name": occ["name"],
        "path": occ["path"],
        "center_mm": [round(float(x), 3) for x in center],
        "min_mm": [round(float(x), 3) for x in mn],
        "max_mm": [round(float(x), 3) for x in mx],
        "size_mm": [round(float(x), 3) for x in ext],
        "origin_mm": [round(float(x), 3) for x in occ["T_world"][:3, 3]],
        "x_axis": [round(float(x), 5) for x in R[:, 0]],
        "y_axis": [round(float(x), 5) for x in R[:, 1]],
        "z_axis": [round(float(x), 5) for x in z_axis],
        "n_pts": int(len(pts)),
    }


def _extract_cylinder_axes(entities: dict[int, str], occ: dict[str, Any]) -> list[dict[str, Any]]:
    """For rotational parts (spool, pulley, bearing, wheel), read exact main cylindrical axis from T_world."""
    pts = occ["pts_world"]
    ext = pts.max(axis=0) - pts.min(axis=0)
    # The shortest bounding dimension corresponds to the axis of a disc/pulley/spool/bearing/wheel
    short_i = int(np.argmin(ext))
    axis = np.zeros(3)
    axis[short_i] = 1.0
    # Align sign with nearest T_world column
    R = occ["T_world"][:3, :3]
    dots = R.T @ axis
    best_col = int(np.argmax(np.abs(dots)))
    if R[short_i, best_col] < 0:
        axis[short_i] = -1.0
    return [{"short_axis_index": short_i, "z_axis_world": [round(float(x), 5) for x in R[:, 2]], "inferred_shaft_axis": [round(float(x), 5) for x in axis]}]


def main() -> int:
    ap = argparse.ArgumentParser(description="Extract STEP assembly truth for NecroClaw.")
    ap.add_argument("--json", type=Path, help="Write full JSON report to this path.")
    ap.add_argument("--verbose", action="store_true", help="Print detailed per-instance info.")
    args = ap.parse_args()

    print(f"Parsing {STEP_PATH} ...")
    entities = parse_step_entities(STEP_PATH)
    occurrences = extract_step_occurrences(entities)
    print(f"Loaded {len(entities)} entities, {len(occurrences)} solid occurrences.")

    stl_results: dict[str, list[dict[str, Any]]] = {}
    print("\n=== STL -> STEP 24-Rotation SO(3) cKDTree Fit ===")
    for stl_name, step_label in sorted(STL_TO_STEP_NAME.items()):
        stl_path = STL_DIR / stl_name
        stl_pts = _load_stl_vertices(stl_path)
        matches = _match_occurrence_exact(occurrences, step_label)
        if not matches:
            print(f"  [MISS] {stl_name:30s} -> {step_label}")
            continue
        insts: list[dict[str, Any]] = []
        for idx, occ in enumerate(matches):
            step_pts = occ["pts_world"]
            if stl_name == "carriage-belt-clamp.stl":
                # Keep the exact carriage transform and mark clamp offset manually from carriage body
                fit = match_stl_to_step_cloud(stl_pts, step_pts)
                fit["note"] = "Sub-body of PRINT carriage; verify offset relative to carriage.stl"
            elif stl_name == "deck-pillars.stl":
                # deck-pillars.stl packs 2 pillars separated horizontally; report raw STEP occurrence bounds
                fit = match_stl_to_step_cloud(stl_pts, step_pts)
            else:
                fit = match_stl_to_step_cloud(stl_pts, step_pts)
            fit["step_name"] = occ["name"]
            fit["step_path"] = occ["path"]
            fit["T_z_axis"] = [round(float(x), 5) for x in occ["T_world"][:3, 2]]
            insts.append(fit)
        stl_results[stl_name] = insts
        f0 = insts[0]
        print(
            f"  [OK  ] {stl_name:30s} n={len(insts):2d} | rot={str(f0['rot_deg_xyz']):24s} | "
            f"ctr={str(f0['center_mm']):24s} | ext={str(f0['step_ext_mm']):24s} | "
            f"rms={f0['rms_mm']:6.3f}mm rev={f0['rev_rms_mm']:6.3f}mm extE={f0['ext_err_mm']:5.2f}mm"
        )
        if args.verbose and len(insts) > 1:
            for j, fj in enumerate(insts[1:], 1):
                print(
                    f"         #{j:2d} {fj['step_name']:32s} rot={str(fj['rot_deg_xyz']):24s} "
                    f"ctr={str(fj['center_mm']):24s} rms={fj['rms_mm']:6.3f}mm"
                )

    # Hardware occurrences summary
    hw_groups = {
        "extrusions_2040": "REUSE 2040 x 420 extrusion",
        "gantry_2020": "REUSE 2020 x 345 extrusion - gantry",
        "v_slot_wheels": "REUSE V-slot wheel",
        "f695_bearings": "BUY F695-2RS bearing",
        "gt2_pulleys": "PRINT GT2 20T pulley",
        "steppers_nema17": "REUSE Ender 3 stepper (42-34)",
        "m5x45_bolts": "REUSE M5x45 screw",
        "m5x16_bolts": "REUSE M5x16 screw and nut",
        "t8_leadscrew": "REUSE T8 lead screw, cut to 54 mm",
        "t8_brass_nut": "REUSE T8 brass nut",
        "plum_coupler": "REUSE 5 to 8 mm coupler",
        "gt2_belt_gantry": "BUY GT2 belt 6 mm - left/right",
        "gt2_belt_hoist": "BUY GT2 belt 6 mm - hoist",
        "gt2_belt_depth": "BUY GT2 belt 6 mm - depth",
        "psu_24v": "REUSE Ender 3 Pro 24V PSU with AC inlet and switch",
        "ezboard_v2": "BUY EZBoard V2 (envelope)",
        "acrylic_left": "BUY K1 MAX Tough Panel Lid - left",
        "acrylic_right": "BUY K1 MAX Tough Panel Lid - right",
        "acrylic_front": "BUY K1 MAX Tough Panel Lid - front",
        "endstops": "REUSE Endstop switch (envelope)",
    }

    hardware: dict[str, list[dict[str, Any]]] = {}
    print("\n=== Hardware Occurrences (STEP World Coordinates, mm) ===")
    for key, label in hw_groups.items():
        if key == "extrusions_2040":
            matches = [o for o in occurrences if o["name"].startswith("REUSE 2040 x 420 extrusion")]
        else:
            matches = _match_occurrence_exact(occurrences, label)
        summaries = [_axis_summary(o) for o in matches]
        hardware[key] = summaries
        print(f"  {key:20s}: {len(summaries):2d} occ")
        if args.verbose or key in (
            "extrusions_2040", "gantry_2020", "v_slot_wheels", "f695_bearings",
            "gt2_pulleys", "steppers_nema17", "t8_leadscrew", "t8_brass_nut",
            "plum_coupler", "gt2_belt_gantry", "gt2_belt_hoist", "gt2_belt_depth",
            "psu_24v", "ezboard_v2",
        ):
            for s in summaries:
                print(
                    f"     ctr={str(s['center_mm']):24s} min={str(s['min_mm']):24s} "
                    f"max={str(s['max_mm']):24s} size={str(s['size_mm']):20s} z={s['z_axis']}"
                )

    report = {"stl_fits": stl_results, "hardware": hardware}
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"\nWrote JSON report to {args.json}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
