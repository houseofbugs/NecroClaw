#!/usr/bin/env python3
"""Production B-Rep edge rounding, STEP synchronization & STL tessellation for NecroClaw.

Run via:
  uv run --python 3.11 --with build123d --with trimesh --with scipy --with numpy python tools/round_printed_parts.py

Pipeline:
  1. Reads `cad/claw-machine.step` via `OCP.STEPCAFControl.STEPCAFControl_Reader` into an
     XDE document (`XCAFDoc_DocumentTool.ShapeTool_s`), preserving 100% of product names
     and occurrence `TopLoc_Location` transforms.
  2. Applies deterministic NecroClaw B-Rep repairs before filleting:
       - `PRINT claw cage`: boolean-fuses the 3 wedges with the continuous top flange bridge
         ring (`r_in=23.5 mm`, `r_out=29.6 mm`, `Z=[401.0, 408.0]` around exact symmetry axis `(215.0, 185.0)`).
       - `PRINT prize chute`: keeps only the outer `TopoDS_Shell` (drops internal 5-face void).
       - `PRINT carriage`: splits its 2 `TopoDS_Solid` bodies into `carriage.stl` and
         `carriage-belt-clamp.stl`, rounds each independently, and re-combines into a 2-solid
         `TopoDS_Compound` for the STEP prototype.
       - `PRINT deck pillars`: rounds both `TopoDS_Solid` pillars independently and re-combines.
  3. Maps each STEP solid onto the exact print-bed frame (`minZ=0.0`, XY centered at `(0,0)`)
     of its existing `stl/<name>.stl` via 24 proper `SO(3)` 90-deg rotations + bbox translation,
     classifies edges using true outward-normal dihedral convexity, hard-protects bores,
     GT2 teeth, and concave mating channels, applies Voron/Prusa Pro Mix fillets + 45-deg
     elephant-foot bed chamfers with resilient batch/bisect/per-edge fallback + `BRepCheck_Analyzer`,
     exports `stl/<name>.stl` via `BRepMesh_IncrementalMesh(shape, 0.025, False, 0.10, True)`,
     and transforms back into XDE STEP prototype space.
  4. Builds `stl/esp32-holder.stl` and `stl/lcd-12864-mount.stl` directly in B-Rep with
     smooth outer corner fillets, top edge fillets, and 0.40 mm x 45-deg bottom chamfers.
  5. Exports updated XDE STEP to a staging file with ISO-10303-21 AP214
     `SHAPE_REPRESENTATION_RELATIONSHIP` normalization, validates with
     `tools/extract_step_truth.py` across all 32 STEP-backed STLs & 20 hardware groups,
     validates all 34 STLs, and atomically replaces `cad/claw-machine.step`.
"""
from __future__ import annotations

import itertools
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import numpy as np
import trimesh
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parent.parent
STEP_PATH = ROOT / "cad" / "claw-machine.step"
STL_DIR = ROOT / "stl"

# 32 STEP-backed STL -> STEP product label mapping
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

LARGE_PARTS = {
    "board-tray.stl",
    "prize-chute.stl",
    "front-fascia-left.stl",
    "front-fascia-right.stl",
    "trolley-left.stl",
    "trolley-right.stl",
    "rear-corner-motor-left.stl",
    "rear-corner-motor-right.stl",
    "front-corner-idler-left.stl",
    "front-corner-idler-right.stl",
    "carriage.stl",
    "deck-front-left.stl",
    "deck-front-right.stl",
    "deck-rear-left.stl",
    "deck-rear-right.stl",
    "deck-pillars.stl",
}

MEDIUM_PARTS = {
    "base-bracket.stl",
    "foot.stl",
    "claw-yoke.stl",
    "claw-cage.stl",
    "claw-nut-carrier.stl",
    "hoist-outrigger.stl",
    "window-clip-lower.stl",
    "window-clip-upper.stl",
    "front-window-clip.stl",
}

THIN_COMPACT_PARTS = {
    "claw-finger.stl",
    "claw-link.stl",
    "carriage-belt-clamp.stl",
    "prize-paddle.stl",
    "paddle-cam.stl",
}

THIN_TOP_PARTS = {
    "claw-link.stl",
    "carriage-belt-clamp.stl",
    "window-clip-lower.stl",
    "window-clip-upper.stl",
}

DECK_PARTS = {
    "deck-front-left.stl",
    "deck-front-right.stl",
    "deck-rear-left.stl",
    "deck-rear-right.stl",
}

GT2_TOOTH_PARTS = {
    "gt2-20t-pulley.stl",
    "carriage.stl",
    "carriage-belt-clamp.stl",
    "claw-yoke.stl",
}


# ---------------------------------------------------------------------------
# SO(3) 24-rotation rigid transform helper
# ---------------------------------------------------------------------------
def _all_so3_90() -> list[np.ndarray]:
    rots: list[np.ndarray] = []
    for perm in itertools.permutations((0, 1, 2)):
        for signs in itertools.product((-1.0, 1.0), repeat=3):
            R = np.zeros((3, 3), dtype=np.float64)
            for i in range(3):
                R[i, perm[i]] = signs[i]
            if round(np.linalg.det(R)) == 1:
                rots.append(R)
    return rots


_SO3_24 = _all_so3_90()


# ---------------------------------------------------------------------------
# OCP B-Rep helpers (imported inside functions so workers initialize cleanly)
# ---------------------------------------------------------------------------
def _shape_bbox(shape) -> tuple[np.ndarray, np.ndarray]:
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    b = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, b, True, False)
    mn, mx = b.CornerMin(), b.CornerMax()
    return (
        np.array([mn.X(), mn.Y(), mn.Z()], dtype=np.float64),
        np.array([mx.X(), mx.Y(), mx.Z()], dtype=np.float64),
    )


def _shape_to_brep_file(shape, path: Path) -> None:
    from OCP.BRepTools import BRepTools

    BRepTools.Write_s(shape, str(path))


def _brep_file_to_shape(path: Path):
    from OCP.BRep import BRep_Builder
    from OCP.BRepTools import BRepTools
    from OCP.TopoDS import TopoDS_Shape

    shp = TopoDS_Shape()
    builder = BRep_Builder()
    ok = BRepTools.Read_s(shp, str(path), builder)
    if not ok or shp.IsNull():
        raise RuntimeError(f"Failed reading BREP from {path}")
    return shp


def _apply_trsf(shape, T4: np.ndarray):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Trsf

    tr = gp_Trsf()
    tr.SetValues(
        float(T4[0, 0]), float(T4[0, 1]), float(T4[0, 2]), float(T4[0, 3]),
        float(T4[1, 0]), float(T4[1, 1]), float(T4[1, 2]), float(T4[1, 3]),
        float(T4[2, 0]), float(T4[2, 1]), float(T4[2, 2]), float(T4[2, 3]),
    )
    return BRepBuilderAPI_Transform(shape, tr, True).Shape()


def _sample_shape_vertices(shape) -> np.ndarray:
    """Fast coarse tessellation vertices for SO(3) print-bed alignment."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS

    BRepMesh_IncrementalMesh(shape, 0.25, False, 0.35, True)
    pts: list[list[float]] = []
    exp = TopExp_Explorer(shape, TopAbs_FACE)
    while exp.More():
        f = TopoDS.Face(exp.Current())
        loc = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(f, loc)
        if tri is not None:
            trsf = loc.Transformation()
            for i in range(1, tri.NbNodes() + 1):
                p = tri.Node(i).Transformed(trsf)
                pts.append([p.X(), p.Y(), p.Z()])
        exp.Next()
    if not pts:
        return np.zeros((0, 3), dtype=np.float64)
    return np.unique(np.round(np.asarray(pts, dtype=np.float64), 3), axis=0)


def _compute_step_to_bed_transform(step_shape, ref_stl_path: Path) -> np.ndarray:
    """Compute exact 4x4 rigid transform T_step_to_bed (R in SO(3) + exact bed centering)."""
    ref_mesh = trimesh.load(ref_stl_path, force="mesh")
    stl_pts = np.unique(np.round(np.asarray(ref_mesh.vertices, dtype=np.float64), 3), axis=0)
    stl_min = stl_pts.min(axis=0)
    stl_max = stl_pts.max(axis=0)
    stl_ctr = 0.5 * (stl_min + stl_max)
    stl_ext = stl_max - stl_min
    stl_c = stl_pts - stl_ctr

    step_pts = _sample_shape_vertices(step_shape)
    step_min, step_max = _shape_bbox(step_shape)
    step_ctr = 0.5 * (step_min + step_max)
    step_ext = step_max - step_min
    step_c = step_pts - step_ctr

    if len(step_c) > 2500:
        idx = np.linspace(0, len(step_c) - 1, 2500, dtype=int)
        step_eval = step_c[idx]
    else:
        step_eval = step_c

    tree = cKDTree(stl_c)
    best_score = 1e18
    best_R = np.eye(3, dtype=np.float64)
    for R in _SO3_24:
        rot_ext = np.abs(R) @ step_ext
        ext_err = float(np.linalg.norm(rot_ext - stl_ext))
        dists, _ = tree.query(step_eval @ R.T)
        rms = float(np.sqrt(np.mean(dists ** 2)))
        score = rms + 0.6 * ext_err
        if score < best_score:
            best_score = score
            best_R = R

    # Exact translation mapping rotated B-Rep bbox to XY-centered (0,0) and minZ = 0.0
    T_rot = np.eye(4, dtype=np.float64)
    T_rot[:3, :3] = best_R
    rot_shp = _apply_trsf(step_shape, T_rot)
    r_min, r_max = _shape_bbox(rot_shp)
    t = np.array(
        [
            -0.5 * (r_min[0] + r_max[0]),
            -0.5 * (r_min[1] + r_max[1]),
            -r_min[2],
        ],
        dtype=np.float64,
    )
    T = np.eye(4, dtype=np.float64)
    T[:3, :3] = best_R
    T[:3, 3] = t
    return T


def _count_solids(shape) -> int:
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer

    exp = TopExp_Explorer(shape, TopAbs_SOLID)
    n = 0
    while exp.More():
        n += 1
        exp.Next()
    return n


def _is_valid_solid(shape, expected_solids: int, orig_ext: np.ndarray, tol_ext: float = 0.25) -> bool:
    from OCP.BRepCheck import BRepCheck_Analyzer

    if shape is None or shape.IsNull():
        return False
    if _count_solids(shape) != expected_solids:
        return False
    if not BRepCheck_Analyzer(shape, True).IsValid():
        return False
    mn, mx = _shape_bbox(shape)
    ext = mx - mn
    if float(np.max(np.abs(ext - orig_ext))) > tol_ext:
        return False
    if abs(float(mn[2])) > 0.02:
        return False
    return True


def _extract_solids(shape) -> list[Any]:
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    solids = []
    exp = TopExp_Explorer(shape, TopAbs_SOLID)
    while exp.More():
        solids.append(TopoDS.Solid(exp.Current()))
        exp.Next()
    return solids


def _make_compound(shapes: list[Any]):
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Compound

    comp = TopoDS_Compound()
    builder = BRep_Builder()
    builder.MakeCompound(comp)
    for s in shapes:
        builder.Add(comp, s)
    return comp


# ---------------------------------------------------------------------------
# Edge Analysis: Outward Dihedral Convexity + Hard Protection Rules
# ---------------------------------------------------------------------------
def _face_outward_normal_and_inward_tangent(edge, face, t_mid: float, need_area: bool = False):
    """Return (outward_normal, inward_face_tangent, surface_type, is_concave_bore, face_area)."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
    from OCP.BRepGProp import BRepGProp, BRepGProp_Face
    from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_Cylinder
    from OCP.GProp import GProp_GProps
    from OCP.gp import gp_Pnt, gp_Pnt2d, gp_Vec, gp_Vec2d
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_REVERSED
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    area = 100.0
    if need_area:
        gp_area = GProp_GProps()
        BRepGProp.SurfaceProperties_s(face, gp_area)
        area = float(gp_area.Mass())

    # 2D PCurve of edge on face
    pcurve_res = BRep_Tool.CurveOnSurface_s(edge, face, 0.0, 0.0)
    if isinstance(pcurve_res, tuple):
        c2d, u0, u1 = pcurve_res[0], float(pcurve_res[1]), float(pcurve_res[2])
    else:
        c2d = pcurve_res
        ac = BRepAdaptor_Curve(edge, face)
        u0, u1 = ac.FirstParameter(), ac.LastParameter()
    if c2d is None:
        return None

    tm = 0.5 * (u0 + u1)
    uv = gp_Pnt2d()
    duv = gp_Vec2d()
    c2d.D1(tm, uv, duv)

    # Outward surface normal (BRepGProp_Face.Normal accounts for TopAbs_REVERSED!)
    bf = BRepGProp_Face(face)
    p3 = gp_Pnt()
    n3 = gp_Vec()
    bf.Normal(uv.X(), uv.Y(), p3, n3)
    if n3.Magnitude() < 1e-12:
        return None
    n3.Normalize()
    normal = np.array([n3.X(), n3.Y(), n3.Z()], dtype=np.float64)

    # Determine edge orientation inside this face to compute inward face tangent
    # In OCCT: outer wire is CCW around outward normal N, inner hole wire is CW around N,
    # so `N x T_oriented` ALWAYS points into the material of the face!
    edge_orient_sign = 1.0
    exp = TopExp_Explorer(face, TopAbs_EDGE)
    while exp.More():
        fe = TopoDS.Edge(exp.Current())
        if fe.IsSame(edge):
            if fe.Orientation() == TopAbs_REVERSED:
                edge_orient_sign = -1.0
            break
        exp.Next()

    ac3 = BRepAdaptor_Curve(edge)
    t3_mid = 0.5 * (ac3.FirstParameter() + ac3.LastParameter())
    pe = gp_Pnt()
    te = gp_Vec()
    ac3.D1(t3_mid, pe, te)
    if te.Magnitude() < 1e-12:
        return None
    te.Normalize()
    t_oriented = np.array([te.X(), te.Y(), te.Z()], dtype=np.float64) * edge_orient_sign
    b_inward = np.cross(normal, t_oriented)
    bn = np.linalg.norm(b_inward)
    if bn < 1e-12:
        return None
    b_inward /= bn

    # Concave cylindrical / conical bore detection
    surf = BRepAdaptor_Surface(face)
    stype = surf.GetType()
    is_concave_bore = False
    if stype == GeomAbs_Cylinder:
        cyl = surf.Cylinder()
        ax_loc = cyl.Axis().Location()
        ax_dir = cyl.Axis().Direction()
        loc_np = np.array([ax_loc.X(), ax_loc.Y(), ax_loc.Z()], dtype=np.float64)
        dir_np = np.array([ax_dir.X(), ax_dir.Y(), ax_dir.Z()], dtype=np.float64)
        p_np = np.array([p3.X(), p3.Y(), p3.Z()], dtype=np.float64)
        v_rel = p_np - loc_np
        v_rad = v_rel - np.dot(v_rel, dir_np) * dir_np
        if np.linalg.norm(v_rad) > 1e-6:
            # Outward normal pointing toward cylinder axis => internal concave bore!
            if np.dot(normal, v_rad) < -0.1:
                is_concave_bore = True
    elif stype == GeomAbs_Cone:
        cone = surf.Cone()
        ax_loc = cone.Axis().Location()
        ax_dir = cone.Axis().Direction()
        loc_np = np.array([ax_loc.X(), ax_loc.Y(), ax_loc.Z()], dtype=np.float64)
        dir_np = np.array([ax_dir.X(), ax_dir.Y(), ax_dir.Z()], dtype=np.float64)
        p_np = np.array([p3.X(), p3.Y(), p3.Z()], dtype=np.float64)
        v_rel = p_np - loc_np
        v_rad = v_rel - np.dot(v_rel, dir_np) * dir_np
        if np.linalg.norm(v_rad) > 1e-6:
            if np.dot(normal, v_rad) < -0.1:
                is_concave_bore = True

    return normal, b_inward, stype, is_concave_bore, area


def _analyze_edges(shape, part_name: str) -> list[dict[str, Any]]:
    """Classify every manifold edge of `shape` in print-bed space."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepBndLib import BRepBndLib
    from OCP.GCPnts import GCPnts_AbscissaPoint
    from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Line
    from OCP.gp import gp_Pnt, gp_Vec
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
    from OCP.TopExp import TopExp
    from OCP.TopoDS import TopoDS
    from OCP.collections import IndexedDataMap_TopoDS_Shape_List_TopoDS_Shape_TopTools_ShapeMapHasher

    ef_map = IndexedDataMap_TopoDS_Shape_List_TopoDS_Shape_TopTools_ShapeMapHasher()
    TopExp.MapShapesAndAncestors_s(shape, TopAbs_EDGE, TopAbs_FACE, ef_map)

    mn_s, mx_s = _shape_bbox(shape)
    part_h = float(mx_s[2] - mn_s[2])

    edges_info: list[dict[str, Any]] = []
    # First pass: collect basic metrics for all manifold edges
    for i in range(1, ef_map.Extent() + 1):
        edge = TopoDS.Edge(ef_map.FindKey(i))
        if BRep_Tool.Degenerated_s(edge):
            continue
        flist = ef_map.FindFromIndex(i)
        # Collect unique faces
        faces = []
        for item in flist:
            f = TopoDS.Face(item)
            if not any(f.IsSame(existing) for existing in faces):
                faces.append(f)
        if len(faces) != 2:
            continue

        ac = BRepAdaptor_Curve(edge)
        t0, t1 = ac.FirstParameter(), ac.LastParameter()
        t_mid = 0.5 * (t0 + t1)
        try:
            length = float(GCPnts_AbscissaPoint.Length_s(ac))
        except Exception:
            length = 0.0
        if length < 0.35:
            continue

        pm = gp_Pnt()
        tm = gp_Vec()
        ac.D1(t_mid, pm, tm)
        if tm.Magnitude() < 1e-12:
            continue
        tm.Normalize()
        mid_np = np.array([pm.X(), pm.Y(), pm.Z()], dtype=np.float64)
        tan_np = np.array([tm.X(), tm.Y(), tm.Z()], dtype=np.float64)

        eb = Bnd_Box()
        BRepBndLib.AddOptimal_s(edge, eb, True, False)
        emn, emx = eb.CornerMin(), eb.CornerMax()
        min_z, max_z = float(emn.Z()), float(emx.Z())

        need_area = part_name in ("carriage.stl", "carriage-belt-clamp.stl", "claw-yoke.stl")
        r1 = _face_outward_normal_and_inward_tangent(edge, faces[0], t_mid, need_area=need_area)
        r2 = _face_outward_normal_and_inward_tangent(edge, faces[1], t_mid, need_area=need_area)
        if r1 is None or r2 is None:
            continue
        n1, b1, st1, bore1, area1 = r1
        n2, b2, st2, bore2, area2 = r2

        dot_n = float(np.clip(np.dot(n1, n2), -1.0, 1.0))
        turn_deg = math.degrees(math.acos(dot_n))
        d12 = float(np.dot(n1, b2))
        d21 = float(np.dot(n2, b1))
        is_convex = (d12 < -0.12) and (d21 < -0.12) and (turn_deg > 25.0)
        is_sharp_90 = is_convex and (turn_deg >= 70.0)

        ctype = ac.GetType()
        circ_r = float(ac.Circle().Radius()) if ctype == GeomAbs_Circle else None
        circ_ctr = None
        if ctype == GeomAbs_Circle:
            cc = ac.Circle().Location()
            circ_ctr = np.array([cc.X(), cc.Y(), cc.Z()], dtype=np.float64)

        protected = False
        protect_reason = ""

        # Hard-protect 1: concave cylindrical or conical hole/bore
        if bore1 or bore2:
            protected = True
            protect_reason = "concave_bore"

        # Hard-protect 2: small circular hole edges (R <= 13.5 mm) UNLESS explicit outer flange rim
        if not protected and circ_r is not None and circ_r <= 13.5:
            # Allow outer flange rims on gt2-20t-pulley (r ~ 8.0) and convex outer pins only if explicitly enabled
            if part_name == "gt2-20t-pulley.stl":
                # Only outer flange rim circles at r ~ 7.5..8.5 mm are allowed!
                if not (7.2 <= circ_r <= 8.6 and is_convex):
                    protected = True
                    protect_reason = "pulley_non_flange"
            else:
                protected = True
                protect_reason = "small_circle"

        # Hard-protect 3: gt2-20t-pulley teeth & everything except outer flange rims
        if not protected and part_name == "gt2-20t-pulley.stl":
            if ctype != GeomAbs_Circle or circ_r is None or not (7.2 <= circ_r <= 8.6):
                protected = True
                protect_reason = "pulley_tooth_or_body"

        # Hard-protect 4: hoist-spool groove core (r <= 13.5 already protected, also protect inner groove floor)
        if not protected and part_name == "hoist-spool.stl":
            rad_xy = float(math.hypot(mid_np[0], mid_np[1]))
            if rad_xy < 13.8:
                protected = True
                protect_reason = "spool_core"

        edges_info.append(
            {
                "edge": edge,
                "index": i,
                "mid": mid_np,
                "tan": tan_np,
                "min_z": min_z,
                "max_z": max_z,
                "length": length,
                "turn_deg": turn_deg,
                "is_convex": is_convex,
                "is_sharp_90": is_sharp_90,
                "ctype": ctype,
                "circ_r": circ_r,
                "circ_ctr": circ_ctr,
                "area_min": min(area1, area2),
                "protected": protected,
                "protect_reason": protect_reason,
                "part_h": part_h,
            }
        )

    # Hard-protect 5: GT2 2mm-pitch tooth combs on carriage, carriage-belt-clamp, claw-yoke
    if part_name in ("carriage.stl", "carriage-belt-clamp.stl", "claw-yoke.stl"):
        # Detect periodic short tooth edges spaced at ~1.0-2.5 mm pitch with small face area
        short_idxs = [
            k
            for k, e in enumerate(edges_info)
            if not e["protected"] and e["area_min"] < 14.0 and e["length"] <= 14.0
        ]
        if len(short_idxs) >= 4:
            pts = np.array([edges_info[k]["mid"] for k in short_idxs], dtype=np.float64)
            tree = cKDTree(pts)
            for idx_local, k in enumerate(short_idxs):
                # Count neighbors within 2.8 mm (a 2mm pitch GT2 tooth comb has dense parallel edges!)
                nbrs = tree.query_ball_point(pts[idx_local], r=2.8)
                if len(nbrs) >= 3:
                    edges_info[k]["protected"] = True
                    edges_info[k]["protect_reason"] = "gt2_tooth_comb"

    # Protect claw-finger M3 holes & thin clevis faces near holes (already caught by bore1/bore2 + small_circle)
    return edges_info


def _count_sharp_90_convex_edges(shape, part_name: str) -> int:
    """Count un-protected sharp (>=70 deg) convex outer edges for before/after reporting."""
    infos = _analyze_edges(shape, part_name)
    return sum(1 for e in infos if e["is_sharp_90"] and not e["protected"])


# ---------------------------------------------------------------------------
# Resilient Batch -> Bisect -> Per-Edge Fillet / Chamfer Engine
# ---------------------------------------------------------------------------
def _is_watertight_fast(shape, lin_defl: float = 0.025, ang_defl: float = 0.10) -> bool:
    """Topological watertightness check via conformal B-Rep triangulation (fine enough for 0.2-0.4mm chamfers)."""
    try:
        m = _tessellate_to_trimesh(shape, lin_defl=lin_defl, ang_defl=ang_defl, retry_on_fail=False)
        return bool(m.is_watertight)
    except Exception:
        return False


def _try_op(
    shape,
    edges: list[Any],
    radius: float,
    is_chamfer: bool,
    expected_solids: int,
    orig_ext: np.ndarray,
    check_wt: bool = False,
):
    from OCP.BRepFilletAPI import BRepFilletAPI_MakeChamfer, BRepFilletAPI_MakeFillet

    if not edges or radius <= 0.0:
        return None
    try:
        if is_chamfer:
            op = BRepFilletAPI_MakeChamfer(shape)
            for e in edges:
                op.Add(float(radius), e)
        else:
            op = BRepFilletAPI_MakeFillet(shape)
            for e in edges:
                op.Add(float(radius), e)
        op.Build()
        if not op.IsDone():
            return None
        res = op.Shape()
        if not _is_valid_solid(res, expected_solids, orig_ext):
            return None
        if check_wt and not _is_watertight_fast(res):
            return None
        return res
    except Exception:
        return None
    return None


def _rebind_edges(current_shape, target_mids: list[np.ndarray], part_name: str, tol: float = 0.25) -> list[Any]:
    """Re-locate surviving edges on `current_shape` by midpoint proximity after a prior B-Rep op."""
    if not target_mids:
        return []
    infos = _analyze_edges(current_shape, part_name)
    avail = [e for e in infos if e["is_convex"] and not e["protected"]]
    if not avail:
        return []
    pts = np.array([e["mid"] for e in avail], dtype=np.float64)
    tree = cKDTree(pts)
    found: list[Any] = []
    used: set[int] = set()
    for m in target_mids:
        dist, idx = tree.query(m)
        if dist <= tol and int(idx) not in used:
            used.add(int(idx))
            found.append(avail[int(idx)]["edge"])
    return found


def _apply_cascade(
    shape,
    target_mids: list[np.ndarray],
    radii: list[float],
    is_chamfer: bool,
    part_name: str,
    expected_solids: int,
    orig_ext: np.ndarray,
    time_budget_s: float = 20.0,
    check_wt: bool = False,
) -> tuple[Any, int, float]:
    """Apply fillet/chamfer to edges matching `target_mids` with cached-tree batch -> bisect -> per-edge fallback."""
    if not target_mids or not radii:
        return shape, 0, 0.0

    t_start = time.perf_counter()
    current = shape
    applied_count = 0
    max_r_used = 0.0
    cache_state: dict[str, Any] = {"shape_id": None, "avail": [], "tree": None}

    def _rebind_cached(mids: list[np.ndarray], tol: float = 0.25) -> list[Any]:
        if cache_state["shape_id"] != id(current):
            infos = _analyze_edges(current, part_name)
            avail = [e for e in infos if e["is_convex"] and not e["protected"]]
            cache_state["shape_id"] = id(current)
            cache_state["avail"] = avail
            cache_state["tree"] = cKDTree(np.array([e["mid"] for e in avail], dtype=np.float64)) if avail else None
        tree = cache_state["tree"]
        avail = cache_state["avail"]
        if tree is None:
            return []
        found: list[Any] = []
        used: set[int] = set()
        for m in mids:
            dist, idx = tree.query(m)
            if dist <= tol and int(idx) not in used:
                used.add(int(idx))
                found.append(avail[int(idx)]["edge"])
        return found

    # 1. Fast path: try full batch at primary radius, then step down cascade on full batch before bisecting!
    edges_now = _rebind_cached(target_mids)
    if not edges_now:
        return shape, 0, 0.0

    for r_try in radii:
        res = _try_op(shape, edges_now, r_try, is_chamfer, expected_solids, orig_ext, check_wt=check_wt)
        if res is not None:
            return res, len(edges_now), r_try

    # 2. Resilient recursive bisection using cached edge tree (only re-analyzes when `current` changes!)
    sorted_mids = sorted(target_mids, key=lambda m: (round(float(m[2]), 1), round(float(m[0]), 1), round(float(m[1]), 1)))

    def _process_subset(mids_sub: list[np.ndarray], r_idx: int) -> None:
        nonlocal current, applied_count, max_r_used
        if not mids_sub or r_idx >= len(radii):
            return
        if time.perf_counter() - t_start > time_budget_s:
            return
        ed = _rebind_cached(mids_sub)
        if not ed:
            return
        r = radii[r_idx]
        out = _try_op(current, ed, r, is_chamfer, expected_solids, orig_ext, check_wt=check_wt)
        if out is not None:
            current = out
            applied_count += len(ed)
            max_r_used = max(max_r_used, r)
            return
        if len(mids_sub) <= 6 and r_idx + 1 < len(radii):
            for rk in range(r_idx + 1, len(radii)):
                out2 = _try_op(current, ed, radii[rk], is_chamfer, expected_solids, orig_ext, check_wt=check_wt)
                if out2 is not None:
                    current = out2
                    applied_count += len(ed)
                    max_r_used = max(max_r_used, radii[rk])
                    return
        if len(mids_sub) > 1:
            mid = len(mids_sub) // 2
            _process_subset(mids_sub[:mid], r_idx)
            _process_subset(mids_sub[mid:], r_idx)
        else:
            _process_subset(mids_sub, r_idx + 1)

    _process_subset(sorted_mids, 0)
    return current, applied_count, max_r_used


def _apply_stage_safe(
    shape,
    target_mids: list[np.ndarray],
    radii: list[float],
    is_chamfer: bool,
    part_name: str,
    expected_solids: int,
    orig_ext: np.ndarray,
    time_budget_s: float = 20.0,
) -> tuple[Any, int, float]:
    """Run `_apply_cascade`, and if coarse tessellation loses watertightness, replay with per-op watertight guard."""
    res, n_ok, r_ok = _apply_cascade(
        shape, target_mids, radii, is_chamfer, part_name, expected_solids, orig_ext,
        time_budget_s=time_budget_s, check_wt=False,
    )
    if n_ok > 0 and not _is_watertight_fast(res):
        res, n_ok, r_ok = _apply_cascade(
            shape, target_mids, radii, is_chamfer, part_name, expected_solids, orig_ext,
            time_budget_s=max(25.0, time_budget_s), check_wt=True,
        )
    return res, n_ok, r_ok


# ---------------------------------------------------------------------------
# Per-Part Edge Rounding Strategy (Voron/Prusa Pro Mix + Functional Rules)
# ---------------------------------------------------------------------------
def _round_single_solid_in_bed(solid, part_name: str) -> tuple[Any, dict[str, Any]]:
    mn, mx = _shape_bbox(solid)
    orig_ext = mx - mn
    thickness = float(orig_ext[2])
    expected_solids = _count_solids(solid)

    sharp_before = _count_sharp_90_convex_edges(solid, part_name)
    current = solid
    stats = {
        "sharp_before": sharp_before,
        "vert_applied": 0,
        "special_applied": 0,
        "bot_applied": 0,
        "top_applied": 0,
        "sharp_after": sharp_before,
    }

    # --- Special Case 1: gt2-20t-pulley.stl (ONLY outer flange rims, 0.40 mm) ---
    if part_name == "gt2-20t-pulley.stl":
        infos = _analyze_edges(current, part_name)
        rim_mids = [
            e["mid"]
            for e in infos
            if e["is_convex"] and not e["protected"] and e["circ_r"] is not None and 7.2 <= e["circ_r"] <= 8.6
        ]
        # Bottom outer flange rim gets 0.35 mm chamfer (flat bed), top gets 0.40 mm fillet
        bot_mids = [m for m in rim_mids if m[2] <= 0.15]
        top_mids = [m for m in rim_mids if m[2] > 0.15]
        current, nb, _ = _apply_cascade(current, bot_mids, [0.40, 0.30, 0.25], True, part_name, expected_solids, orig_ext)
        current, nt, _ = _apply_cascade(current, top_mids, [0.40, 0.30, 0.25], False, part_name, expected_solids, orig_ext)
        stats["bot_applied"] = nb
        stats["top_applied"] = nt
        stats["sharp_after"] = _count_sharp_90_convex_edges(current, part_name)
        return current, stats

    # --- Special Case 2: hoist-spool.stl (0.75 mm anti-chafe flange & groove-entry rims) ---
    if part_name == "hoist-spool.stl":
        infos = _analyze_edges(current, part_name)
        bot_mids = [e["mid"] for e in infos if e["is_convex"] and not e["protected"] and e["max_z"] <= 0.08]
        rim_mids = [e["mid"] for e in infos if e["is_convex"] and not e["protected"] and e["min_z"] > 0.15]
        current, nb, _ = _apply_cascade(current, bot_mids, [0.40, 0.25], True, part_name, expected_solids, orig_ext)
        current, nt, _ = _apply_cascade(current, rim_mids, [0.75, 0.55, 0.40], False, part_name, expected_solids, orig_ext)
        stats["bot_applied"] = nb
        stats["top_applied"] = nt
        stats["sharp_after"] = _count_sharp_90_convex_edges(current, part_name)
        return current, stats

    # --- Special Case 3: claw-finger.stl (outer curved spine & scoop blade chains; protect grip serrations & M3 holes) ---
    if part_name == "claw-finger.stl":
        infos = _analyze_edges(current, part_name)
        vert_mids = [e["mid"] for e in infos if e["is_convex"] and not e["protected"] and abs(float(e["tan"][2])) >= 0.78]
        current, nv, _ = _apply_stage_safe(current, vert_mids, [0.9, 0.6, 0.4], False, part_name, expected_solids, orig_ext)
        stats["vert_applied"] = nv

        # Narrow side-print contact pad (~27 mm2 raw): tiny 0.08 mm relief preserves bed >= 25.5 mm2
        infos = _analyze_edges(current, part_name)
        bot_mids = [e["mid"] for e in infos if e["is_convex"] and not e["protected"] and e["max_z"] <= 0.05]
        current, nb, _ = _apply_stage_safe(current, bot_mids, [0.08], True, part_name, expected_solids, orig_ext)
        stats["bot_applied"] = nb

        # Curved outer spine & scoop blade chains grouped cleanly by Z plane (Z~5.8, 6.6, 9.8, 12.6, 13.4, 19.3)
        infos = _analyze_edges(current, part_name)
        groups_cf = [
            ("spine_lo", [e["mid"] for e in infos if e["is_convex"] and not e["protected"] and abs(e["mid"][2] - 5.84) < 0.3 and e["mid"][1] > 0.0], [0.95, 0.65, 0.45, 0.35]),
            ("spine_hi", [e["mid"] for e in infos if e["is_convex"] and not e["protected"] and abs(e["mid"][2] - 13.44) < 0.3 and e["mid"][1] > 0.0], [0.95, 0.65, 0.45, 0.35]),
            ("clevis_shoulders", [e["mid"] for e in infos if e["is_convex"] and not e["protected"] and abs(float(e["tan"][2])) < 0.78 and (abs(e["mid"][2] - 6.64) < 0.3 or abs(e["mid"][2] - 9.84) < 0.3 or abs(e["mid"][2] - 12.64) < 0.3 or e["mid"][2] > 19.0)], [0.95, 0.65, 0.45, 0.35]),
        ]
        nt_total = 0
        for _, g_mids, g_rads in groups_cf:
            if g_mids:
                current, n_g, _ = _apply_stage_safe(current, g_mids, g_rads, False, part_name, expected_solids, orig_ext, time_budget_s=10.0)
                nt_total += n_g
        stats["top_applied"] = nt_total
        stats["sharp_after"] = _count_sharp_90_convex_edges(current, part_name)
        return current, stats

    # --- Standard Voron/Prusa Pro Mix 3-Stage Cascade ---
    # Radius profiles by size class
    if part_name in LARGE_PARTS:
        vert_radii = [2.4, 1.8, 1.2, 0.8, 0.5]
    elif part_name in MEDIUM_PARTS:
        vert_radii = [1.6, 1.2, 0.8, 0.5]
    else:
        vert_radii = [0.9, 0.6, 0.4]

    if part_name == "claw-finger.stl":
        # Narrow side-print face needs light chamfer so bed contact stays >= 25 mm2
        bot_radii = [0.22, 0.15]
    elif thickness < 3.5:
        bot_radii = [0.30, 0.20]
    else:
        bot_radii = [0.40, 0.25]

    if part_name in DECK_PARTS:
        top_radii = [0.9, 0.6, 0.4]
    elif part_name in THIN_TOP_PARTS or thickness < 3.5:
        top_radii = [0.55, 0.40, 0.25]
    elif part_name == "claw-cage.stl":
        top_radii = [0.85, 0.55, 0.35]
    elif part_name == "claw-finger.stl":
        top_radii = [0.95, 0.70, 0.50, 0.35]
    else:
        top_radii = [1.2, 0.85, 0.55, 0.35]

    # Cap top radii so R_top + C_bot < thickness - 0.6 mm (preserving outer XY datum planes!)
    max_top = max(0.25, thickness - bot_radii[0] - 0.6)
    top_radii = [r for r in top_radii if r <= max_top + 1e-6] or [round(max(0.20, max_top), 2)]

    # STAGE A: Vertical convex outer corners (|tangent_z| >= 0.78) FIRST
    infos = _analyze_edges(current, part_name)
    vert_mids = [
        e["mid"]
        for e in infos
        if e["is_convex"] and not e["protected"] and abs(float(e["tan"][2])) >= 0.78
    ]
    current, nv, _ = _apply_stage_safe(current, vert_mids, vert_radii, False, part_name, expected_solids, orig_ext)
    stats["vert_applied"] = nv

    # STAGE A.5: Functional accent lips before general top/sloped pass
    if part_name == "prize-chute.stl":
        # Generous 2.2 mm anti-snag fillets on top drop-in rim (Z > 118) & front exit lip (Y < -55 or near exit)
        infos = _analyze_edges(current, part_name)
        rim_mids = [
            e["mid"]
            for e in infos
            if e["is_convex"]
            and not e["protected"]
            and abs(float(e["tan"][2])) < 0.78
            and (e["min_z"] >= thickness - 6.0 or e["mid"][1] < -50.0)
        ]
        current, ns, _ = _apply_stage_safe(current, rim_mids, [2.2, 1.6, 1.2, 0.8], False, part_name, expected_solids, orig_ext)
        stats["special_applied"] = ns
    elif part_name == "claw-yoke.stl":
        # Flared 0.85-1.1 mm anti-chafe entry lips on top twin hoist-belt slot mouths
        infos = _analyze_edges(current, part_name)
        slot_mids = [
            e["mid"]
            for e in infos
            if e["is_convex"]
            and not e["protected"]
            and abs(float(e["tan"][2])) < 0.78
            and e["min_z"] >= thickness - 8.0
        ]
        current, ns, _ = _apply_stage_safe(current, slot_mids, [1.05, 0.85, 0.60], False, part_name, expected_solids, orig_ext)
        stats["special_applied"] = ns

    # STAGE B: Bottom print-bed convex outer perimeter (max_z <= 0.05 mm) -> 45 deg elephant-foot chamfer
    infos = _analyze_edges(current, part_name)
    bot_mids = [
        e["mid"]
        for e in infos
        if e["is_convex"] and not e["protected"] and e["max_z"] <= 0.05
    ]
    current, nb, _ = _apply_stage_safe(current, bot_mids, bot_radii, True, part_name, expected_solids, orig_ext)
    stats["bot_applied"] = nb

    # STAGE C: Top & sloped exposed convex outer edges (min_z > 0.20 mm, |tangent_z| < 0.78)
    infos = _analyze_edges(current, part_name)
    top_mids = [
        e["mid"]
        for e in infos
        if e["is_convex"]
        and not e["protected"]
        and e["min_z"] > 0.20
        and abs(float(e["tan"][2])) < 0.78
    ]
    current, nt, _ = _apply_stage_safe(current, top_mids, top_radii, False, part_name, expected_solids, orig_ext)
    stats["top_applied"] = nt

    stats["sharp_after"] = _count_sharp_90_convex_edges(current, part_name)
    return current, stats


# ---------------------------------------------------------------------------
# High-Resolution Tessellation -> Clean Binary STL
# ---------------------------------------------------------------------------
def _tessellate_to_trimesh(shape, lin_defl: float = 0.025, ang_defl: float = 0.10, retry_on_fail: bool = True) -> trimesh.Trimesh:
    from OCP.BRep import BRep_Tool
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.BRepTools import BRepTools
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS

    def _build_mesh(ld: float, ad: float) -> trimesh.Trimesh:
        BRepTools.Clean_s(shape)
        BRepMesh_IncrementalMesh(shape, ld, False, ad, True)
        all_verts: list[np.ndarray] = []
        all_faces: list[np.ndarray] = []
        v_offset = 0

        exp = TopExp_Explorer(shape, TopAbs_FACE)
        while exp.More():
            f = TopoDS.Face(exp.Current())
            loc = TopLoc_Location()
            tri = BRep_Tool.Triangulation_s(f, loc)
            if tri is not None and tri.NbTriangles() > 0:
                trsf = loc.Transformation()
                n_nodes = tri.NbNodes()
                n_tris = tri.NbTriangles()
                vs = np.empty((n_nodes, 3), dtype=np.float64)
                for i in range(1, n_nodes + 1):
                    p = tri.Node(i).Transformed(trsf)
                    vs[i - 1, 0] = p.X()
                    vs[i - 1, 1] = p.Y()
                    vs[i - 1, 2] = p.Z()
                fs = np.empty((n_tris, 3), dtype=np.int64)
                rev = f.Orientation() == TopAbs_REVERSED
                for j in range(1, n_tris + 1):
                    t = tri.Triangle(j)
                    a, b, c = t.Get()
                    if rev:
                        fs[j - 1] = (a - 1 + v_offset, c - 1 + v_offset, b - 1 + v_offset)
                    else:
                        fs[j - 1] = (a - 1 + v_offset, b - 1 + v_offset, c - 1 + v_offset)
                all_verts.append(vs)
                all_faces.append(fs)
                v_offset += n_nodes
            exp.Next()

        if not all_verts:
            raise RuntimeError("Empty tessellation!")
        verts = np.vstack(all_verts)
        faces = np.vstack(all_faces)
        # Preserve conformal OCCT triangulation (do NOT drop sliver triangles that break watertightness!)
        mesh = trimesh.Trimesh(vertices=verts, faces=faces, process=False)
        mesh.merge_vertices(digits_vertex=5, merge_tex=False, merge_norm=False)
        # Drop only zero-index collapsed faces (a==b or b==c or a==c) created by vertex merge
        f_arr = mesh.faces
        valid = (f_arr[:, 0] != f_arr[:, 1]) & (f_arr[:, 1] != f_arr[:, 2]) & (f_arr[:, 0] != f_arr[:, 2])
        if not np.all(valid):
            mesh.update_faces(valid)
        mesh.fix_normals()
        bounds = mesh.bounds
        mesh.apply_translation(
            [
                -0.5 * (bounds[0, 0] + bounds[1, 0]),
                -0.5 * (bounds[0, 1] + bounds[1, 1]),
                -bounds[0, 2],
            ]
        )
        return mesh

    mesh = _build_mesh(lin_defl, ang_defl)
    if retry_on_fail and not mesh.is_watertight:
        # Retry with slightly tighter angular/linear deflection
        for ld, ad in [(0.020, 0.08), (0.015, 0.06), (0.035, 0.12)]:
            m2 = _build_mesh(ld, ad)
            if m2.is_watertight:
                return m2
    return mesh


# ---------------------------------------------------------------------------
# Worker Entry Point (runs in ProcessPoolExecutor)
# ---------------------------------------------------------------------------
def _worker_round_part(job: dict[str, Any]) -> dict[str, Any]:
    part_name = job["part_name"]
    in_brep = Path(job["in_brep"])
    out_brep = Path(job["out_brep"])
    stl_path = Path(job["stl_path"])
    t0 = time.perf_counter()

    step_shape = _brep_file_to_shape(in_brep)
    T_step_to_bed = _compute_step_to_bed_transform(step_shape, stl_path)
    T_bed_to_step = np.linalg.inv(T_step_to_bed)

    bed_shape = _apply_trsf(step_shape, T_step_to_bed)
    solids = _extract_solids(bed_shape)

    rounded_solids = []
    agg = {"sharp_before": 0, "sharp_after": 0, "vert_applied": 0, "special_applied": 0, "bot_applied": 0, "top_applied": 0}
    for s in solids:
        rs, st = _round_single_solid_in_bed(s, part_name)
        rounded_solids.append(rs)
        for k in agg:
            agg[k] += st[k]

    final_bed = rounded_solids[0] if len(rounded_solids) == 1 else _make_compound(rounded_solids)

    # Tessellate to binary STL in exact print-bed frame
    mesh = _tessellate_to_trimesh(final_bed, lin_defl=0.025, ang_defl=0.10)
    mesh.export(stl_path)

    # Transform filleted B-Rep back to STEP prototype coordinates
    final_step = _apply_trsf(final_bed, T_bed_to_step)
    _shape_to_brep_file(final_step, out_brep)

    dt = time.perf_counter() - t0
    return {
        "part_name": part_name,
        "out_brep": str(out_brep),
        "T_step_to_bed": T_step_to_bed.tolist(),
        "stats": agg,
        "tris": int(len(mesh.faces)),
        "watertight": bool(mesh.is_watertight),
        "extents": [round(float(x), 3) for x in mesh.extents],
        "elapsed_s": round(dt, 2),
    }


# ---------------------------------------------------------------------------
# Parametric B-Rep Mounts: esp32-holder.stl & lcd-12864-mount.stl
# ---------------------------------------------------------------------------
def build_esp32_holder_brep(out_stl: Path) -> dict[str, Any]:
    """Build smooth B-Rep esp32-holder.stl (dual ESP32-S3 + WROOM-32, 24mm dual-USB-C cutout)."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    def box(sx, sy, sz, cx=0.0, cy=0.0, z0=0.0):
        return BRepPrimAPI_MakeBox(gp_Pnt(cx - sx * 0.5, cy - sy * 0.5, z0), sx, sy, sz).Shape()

    def cyl(r, h, cx=0.0, cy=0.0, z0=0.0):
        return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(cx, cy, z0), gp_Dir(0, 0, 1)), r, h).Shape()

    def fuse(a, b):
        return BRepAlgoAPI_Fuse(a, b).Shape()

    def cut(a, b):
        return BRepAlgoAPI_Cut(a, b).Shape()

    # Main base (78 x 44 x 4 mm) + 2040 rail mounting ears on +-Y (total 78 x 68 x 12 mm)
    solid = box(78.0, 44.0, 4.0, 0.0, 0.0, 0.0)
    solid = fuse(solid, box(48.0, 12.0, 4.0, 0.0, -28.0, 0.0))
    solid = fuse(solid, box(48.0, 12.0, 4.0, 0.0, 28.0, 0.0))

    # Raised retention walls (72 mm inner X, 32 mm clear cradle Y)
    solid = fuse(solid, box(3.0, 38.0, 8.0, -37.5, 0.0, 4.0))
    solid = fuse(solid, box(3.0, 38.0, 8.0, 37.5, 0.0, 4.0))
    solid = fuse(solid, box(78.0, 3.0, 4.0, 0.0, -17.5, 4.0))
    solid = fuse(solid, box(78.0, 3.0, 4.0, 0.0, 17.5, 4.0))

    # Wide 24 mm dual-USB-C cutout on -X wall + 22 mm antenna relief on +X wall
    solid = cut(solid, box(10.0, 24.0, 12.0, -37.5, 0.0, 5.5))
    solid = cut(solid, box(10.0, 22.0, 8.0, 37.5, 0.0, 6.5))

    # Dual-pattern PCB standoffs (6 mm tall, 2.8 mm outer R, 1.25 mm pilot bore)
    for px, py in [(25.5, 11.5), (31.75, 10.25)]:
        for sx in (-px, px):
            for sy in (-py, py):
                solid = fuse(solid, cyl(2.8, 6.0, sx, sy, 4.0))
    for px, py in [(25.5, 11.5), (31.75, 10.25)]:
        for sx in (-px, px):
            for sy in (-py, py):
                solid = cut(solid, cyl(1.25, 12.0, sx, sy, -1.0))

    # Center airflow / wire-tie slot
    solid = cut(solid, box(38.0, 10.0, 6.0, 0.0, 0.0, -1.0))

    # 4x M5 mounting holes on ears (20 mm pitch)
    for sx in (-10.0, 10.0):
        for sy in (-28.0, 28.0):
            solid = cut(solid, cyl(2.75, 6.0, sx, sy, -1.0))

    mn, mx = _shape_bbox(solid)
    orig_ext = mx - mn
    sharp_before = _count_sharp_90_convex_edges(solid, "esp32-holder.stl")

    # Apply generous R=3.0 mm vertical outer ear/wall fillets, 0.40 mm bottom chamfer, 0.85 mm top fillets
    infos = _analyze_edges(solid, "esp32-holder.stl")
    vert_mids = [e["mid"] for e in infos if e["is_convex"] and not e["protected"] and abs(float(e["tan"][2])) >= 0.78]
    solid, nv, _ = _apply_cascade(solid, vert_mids, [3.0, 2.5, 1.8, 1.2, 0.8], False, "esp32-holder.stl", 1, orig_ext)

    infos = _analyze_edges(solid, "esp32-holder.stl")
    bot_mids = [e["mid"] for e in infos if e["is_convex"] and not e["protected"] and e["max_z"] <= 0.05]
    solid, nb, _ = _apply_cascade(solid, bot_mids, [0.40, 0.25], True, "esp32-holder.stl", 1, orig_ext)

    infos = _analyze_edges(solid, "esp32-holder.stl")
    top_mids = [e["mid"] for e in infos if e["is_convex"] and not e["protected"] and e["min_z"] > 0.20 and abs(float(e["tan"][2])) < 0.78]
    solid, nt, _ = _apply_cascade(solid, top_mids, [0.85, 0.60, 0.40], False, "esp32-holder.stl", 1, orig_ext)

    sharp_after = _count_sharp_90_convex_edges(solid, "esp32-holder.stl")
    mesh = _tessellate_to_trimesh(solid, lin_defl=0.025, ang_defl=0.10)
    mesh.export(out_stl)
    return {
        "part_name": "esp32-holder.stl",
        "stats": {"sharp_before": sharp_before, "sharp_after": sharp_after, "vert_applied": nv, "special_applied": 0, "bot_applied": nb, "top_applied": nt},
        "tris": int(len(mesh.faces)),
        "watertight": bool(mesh.is_watertight),
        "extents": [round(float(x), 3) for x in mesh.extents],
    }


def build_lcd_12864_mount_brep(out_stl: Path) -> dict[str, Any]:
    """Build smooth B-Rep lcd-12864-mount.stl (55-deg Ender 3 12864 LCD console mount)."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax1, gp_Ax2, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform

    def box(sx, sy, sz, cx=0.0, cy=0.0, z0=0.0):
        return BRepPrimAPI_MakeBox(gp_Pnt(cx - sx * 0.5, cy - sy * 0.5, z0), sx, sy, sz).Shape()

    def cyl(r, h, cx=0.0, cy=0.0, z0=0.0):
        return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(cx, cy, z0), gp_Dir(0, 0, 1)), r, h).Shape()

    def fuse(a, b):
        return BRepAlgoAPI_Fuse(a, b).Shape()

    def cut(a, b):
        return BRepAlgoAPI_Cut(a, b).Shape()

    # Base flange (96 x 34 x 6 mm) + 2x M5 holes (sx=+-30)
    base = box(96.0, 34.0, 6.0, 0.0, 0.0, 0.0)
    for sx in (-30.0, 30.0):
        base = cut(base, cyl(2.75, 8.0, sx, 0.0, -1.0))

    # Side gussets (6 x 30 x 56 mm at +-45)
    gus_l = box(6.0, 30.0, 56.0, -45.0, 2.0, 0.0)
    gus_r = box(6.0, 30.0, 56.0, 45.0, 2.0, 0.0)

    # Front bezel plate (96 x 74 x 5 mm)
    plate = box(96.0, 74.0, 5.0, 0.0, 0.0, 0.0)
    plate = cut(plate, box(74.0, 42.0, 10.0, -2.0, 7.0, -2.0))
    plate = cut(plate, cyl(7.5, 10.0, 0.0, -24.0, -2.0))
    for sx in (-44.0, 44.0):
        for sy in (-32.0, 32.0):
            plate = cut(plate, cyl(1.65, 10.0, sx, sy, -2.0))

    # Transform plate: translate(0, 37, 0) -> rotateX(+55 deg) -> translate(0, -17, 2)
    t1 = gp_Trsf(); t1.SetTranslation(gp_Vec(0.0, 37.0, 0.0))
    t2 = gp_Trsf(); t2.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(1, 0, 0)), math.radians(55.0))
    t3 = gp_Trsf(); t3.SetTranslation(gp_Vec(0.0, -17.0, 2.0))
    t_all = t3 * t2 * t1
    plate_rot = BRepBuilderAPI_Transform(plate, t_all, True).Shape()

    combined = fuse(fuse(base, gus_l), fuse(gus_r, plate_rot))
    # Clip cleanly at Z >= 0 so bottom is dead-flat
    clip = box(220.0, 220.0, 220.0, 0.0, 0.0, 0.0)
    solid = BRepAlgoAPI_Common(combined, clip).Shape()

    # Center on XY=(0,0) and minZ=0
    mn, mx = _shape_bbox(solid)
    T_ctr = np.eye(4, dtype=np.float64)
    T_ctr[:3, 3] = [-0.5 * (mn[0] + mx[0]), -0.5 * (mn[1] + mx[1]), -mn[2]]
    solid = _apply_trsf(solid, T_ctr)

    mn, mx = _shape_bbox(solid)
    orig_ext = mx - mn
    sharp_before = _count_sharp_90_convex_edges(solid, "lcd-12864-mount.stl")

    infos = _analyze_edges(solid, "lcd-12864-mount.stl")
    vert_mids = [e["mid"] for e in infos if e["is_convex"] and not e["protected"] and abs(float(e["tan"][2])) >= 0.78]
    solid, nv, _ = _apply_cascade(solid, vert_mids, [2.8, 2.2, 1.5, 1.0, 0.6], False, "lcd-12864-mount.stl", 1, orig_ext)

    infos = _analyze_edges(solid, "lcd-12864-mount.stl")
    bot_mids = [e["mid"] for e in infos if e["is_convex"] and not e["protected"] and e["max_z"] <= 0.05]
    solid, nb, _ = _apply_cascade(solid, bot_mids, [0.40, 0.25], True, "lcd-12864-mount.stl", 1, orig_ext)

    infos = _analyze_edges(solid, "lcd-12864-mount.stl")
    top_mids = [e["mid"] for e in infos if e["is_convex"] and not e["protected"] and e["min_z"] > 0.20 and abs(float(e["tan"][2])) < 0.78]
    solid, nt, _ = _apply_cascade(solid, top_mids, [0.65, 0.45, 0.30], False, "lcd-12864-mount.stl", 1, orig_ext)

    sharp_after = _count_sharp_90_convex_edges(solid, "lcd-12864-mount.stl")
    mesh = _tessellate_to_trimesh(solid, lin_defl=0.025, ang_defl=0.10)
    mesh.export(out_stl)
    return {
        "part_name": "lcd-12864-mount.stl",
        "stats": {"sharp_before": sharp_before, "sharp_after": sharp_after, "vert_applied": nv, "special_applied": 0, "bot_applied": nb, "top_applied": nt},
        "tris": int(len(mesh.faces)),
        "watertight": bool(mesh.is_watertight),
        "extents": [round(float(x), 3) for x in mesh.extents],
    }


# ---------------------------------------------------------------------------
# STEP Deterministic B-Rep Repairs (Pre-Fillet)
# ---------------------------------------------------------------------------
def _repair_claw_cage_brep(raw_shape):
    """Boolean-fuse the 3 severed claw-cage wedges with the continuous top bridge ring."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
    from OCP.BRepGProp import BRepGProp
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    from OCP.GProp import GProp_GProps

    solids = _extract_solids(raw_shape)
    if len(solids) <= 1:
        return raw_shape

    # Compute exact radial symmetry axis from the 3 wedge centers of mass -> (215.0, 185.0)
    coms = []
    for s in solids:
        gp = GProp_GProps()
        BRepGProp.VolumeProperties_s(s, gp)
        c = gp.CentreOfMass()
        coms.append([c.X(), c.Y(), c.Z()])
    mean_com = np.mean(coms, axis=0)
    cx = round(float(mean_com[0]), 2)
    cy = round(float(mean_com[1]), 2)
    _, mx = _shape_bbox(raw_shape)
    z_top = float(mx[2])  # 408.0

    # Continuous top flange bridge ring: r_in=23.5 mm, r_out=29.6 mm, Z=[z_top-7.0, z_top] = [401.0, 408.0]
    outer = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(cx, cy, z_top - 7.0), gp_Dir(0, 0, 1)), 29.6, 7.0).Shape()
    inner = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(cx, cy, z_top - 8.0), gp_Dir(0, 0, 1)), 23.5, 9.0).Shape()
    ring = BRepAlgoAPI_Cut(outer, inner).Shape()

    fused = ring
    for s in solids:
        fused = BRepAlgoAPI_Fuse(fused, s).Shape()
    if _count_solids(fused) != 1:
        raise RuntimeError(f"claw-cage bridge fusion yielded {_count_solids(fused)} solids (expected 1) at axis=({cx},{cy})")
    return fused


def _repair_prize_chute_brep(raw_shape):
    """Drop internal sealed 5-face void shell from PRINT prize chute -> 1-shell solid."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeSolid
    from OCP.TopAbs import TopAbs_FACE, TopAbs_SHELL
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    shells = []
    exp = TopExp_Explorer(raw_shape, TopAbs_SHELL)
    while exp.More():
        sh = TopoDS.Shell(exp.Current())
        nf = 0
        fe = TopExp_Explorer(sh, TopAbs_FACE)
        while fe.More():
            nf += 1
            fe.Next()
        mn, mx = _shape_bbox(sh)
        vol_est = float(np.prod(mx - mn))
        shells.append((vol_est, nf, sh))
        exp.Next()
    if len(shells) <= 1:
        return raw_shape
    shells.sort(key=lambda x: x[0], reverse=True)
    outer_shell = shells[0][2]
    ms = BRepBuilderAPI_MakeSolid(outer_shell)
    if not ms.IsDone():
        raise RuntimeError("Failed to rebuild prize-chute outer solid")
    return ms.Solid()


def _split_carriage_brep(raw_shape) -> tuple[Any, Any]:
    """Split PRINT carriage into (main_solid 86x50x128.5, clamp_solid 20x8x2.4)."""
    solids = _extract_solids(raw_shape)
    if len(solids) != 2:
        raise RuntimeError(f"Expected 2 solids in PRINT carriage, got {len(solids)}")
    sized = []
    for s in solids:
        mn, mx = _shape_bbox(s)
        sized.append((float(np.prod(mx - mn)), s))
    sized.sort(key=lambda x: x[0], reverse=True)
    return sized[0][1], sized[1][1]


# ---------------------------------------------------------------------------
# ISO-10303-21 AP214 SHAPE_REPRESENTATION_RELATIONSHIP Compatibility Pass
# ---------------------------------------------------------------------------
def _normalize_ap214_srr(step_path: Path) -> int:
    """Wrap direct SDR -> ABSR and multi-solid SR links in ISO-10303-21 AP214 SR+SRR pairs.

    OCCT `STEPCAFControl_Writer` links `SHAPE_DEFINITION_REPRESENTATION(#pds, #absr)` directly
    for single-solid parts and embeds `MANIFOLD_SOLID_BREP` directly inside `SHAPE_REPRESENTATION`
    for multi-solid compounds (`carriage`, `deck pillars`, `M5x16`, `PSU`, `EZBoard`, `Endstop`).
    Wrapping both into standard AP214 `SHAPE_REPRESENTATION` -> `SHAPE_REPRESENTATION_RELATIONSHIP`
    -> `ADVANCED_BREP_SHAPE_REPRESENTATION` preserves 100% valid ISO-10303-21 AP214 structure
    readable by Fusion 360, OCCT, FreeCAD, SolidWorks, and `tools/extract_step_truth.py`.
    """
    txt = step_path.read_text(encoding="utf-8", errors="replace")
    ents = {
        int(m.group(1)): " ".join(m.group(2).split())
        for m in re.finditer(r"#(\d+)\s*=\s*(.*?);", txt, re.S)
    }
    max_id = max(ents)
    msb_ids = {
        k
        for k, v in ents.items()
        if v.startswith(("MANIFOLD_SOLID_BREP(", "BREP_WITH_VOIDS(", "SHELL_BASED_SURFACE_MODEL("))
    }

    extra_lines: list[str] = []
    sr_remap: dict[int, int] = {}
    sr_replacements: dict[int, str] = {}

    for eid, body in ents.items():
        if body.startswith("ADVANCED_BREP_SHAPE_REPRESENTATION("):
            m = re.search(r"\(\s*(#\d+)[^)]*\)\s*,\s*(#\d+)\s*\)", body)
            if m:
                ax, ctx = m.group(1), m.group(2)
                max_id += 1
                new_sr = max_id
                max_id += 1
                new_srr = max_id
                sr_remap[eid] = new_sr
                extra_lines.append(f"#{new_sr} = SHAPE_REPRESENTATION('',({ax}),{ctx});")
                extra_lines.append(f"#{new_srr} = SHAPE_REPRESENTATION_RELATIONSHIP('','',#{new_sr},#{eid});")
        elif body.startswith("SHAPE_REPRESENTATION("):
            m = re.search(r"\(([^()]+)\)\s*,\s*(#\d+)\s*\)", body)
            if m:
                items = [int(x) for x in re.findall(r"#(\d+)", m.group(1))]
                solids = [x for x in items if x in msb_ids]
                if solids:
                    ax = f"#{items[0]}"
                    ctx = m.group(2)
                    max_id += 1
                    new_absr = max_id
                    max_id += 1
                    new_srr = max_id
                    item_str = ",".join(f"#{x}" for x in [items[0]] + solids)
                    extra_lines.append(f"#{new_absr} = ADVANCED_BREP_SHAPE_REPRESENTATION('',({item_str}),{ctx});")
                    extra_lines.append(f"#{new_srr} = SHAPE_REPRESENTATION_RELATIONSHIP('','',#{eid},#{new_absr});")
                    sr_replacements[eid] = f"#{eid} = SHAPE_REPRESENTATION('',({ax}),{ctx});"

    def _repl_sdr(m: re.Match) -> str:
        eid, pds, sr = m.group(1), m.group(2), int(m.group(3))
        if sr in sr_remap:
            return f"#{eid} = SHAPE_DEFINITION_REPRESENTATION({pds},#{sr_remap[sr]});"
        return m.group(0)

    txt2 = re.sub(
        r"#(\d+)\s*=\s*SHAPE_DEFINITION_REPRESENTATION\(\s*(#\d+)\s*,\s*#(\d+)\s*\);",
        _repl_sdr,
        txt,
    )
    for eid, rep in sr_replacements.items():
        txt2 = re.sub(rf"#{eid}\s*=\s*SHAPE_REPRESENTATION\(.*?;", rep, txt2, count=1, flags=re.S)

    anchor = "ENDSEC;\nEND-ISO-10303-21;"
    if anchor not in txt2:
        anchor = "ENDSEC;\r\nEND-ISO-10303-21;"
    if anchor not in txt2:
        raise RuntimeError("Could not find STEP ENDSEC terminator")
    txt2 = txt2.replace(anchor, "\n".join(extra_lines) + "\n" + anchor)
    step_path.write_text(txt2, encoding="utf-8")
    return len(sr_remap) + len(sr_replacements)


# ---------------------------------------------------------------------------
# Duplicate XDE Prototype Matcher (e.g. foot (1..3), claw finger (1..2))
# ---------------------------------------------------------------------------
def _align_duplicate_prototype(base_step_shape, dup_orig_shape, label_name: str):
    """Align already-filleted `base_step_shape` onto a duplicate XDE prototype (handles 90° and ±120°)."""
    # For claw finger (1)/(2) and claw link (1)/(2): exact ±120° rotation around Z at (215.0, 185.0)
    if label_name.startswith(("PRINT claw finger", "PRINT claw link")):
        dup_pts = _sample_shape_vertices(dup_orig_shape)
        tree = cKDTree(dup_pts)
        base_pts = _sample_shape_vertices(base_step_shape)
        if len(base_pts) > 1500:
            base_eval = base_pts[np.linspace(0, len(base_pts) - 1, 1500, dtype=int)]
        else:
            base_eval = base_pts

        best_T = np.eye(4, dtype=np.float64)
        best_rms = 1e18
        cx, cy = 215.0, 185.0
        for deg in (0.0, 120.0, 240.0):
            rad = math.radians(deg)
            c, s = math.cos(rad), math.sin(rad)
            T = np.eye(4, dtype=np.float64)
            T[0, 0], T[0, 1] = c, -s
            T[1, 0], T[1, 1] = s, c
            # Pivot around (cx, cy, 0)
            T[0, 3] = cx - (c * cx - s * cy)
            T[1, 3] = cy - (s * cx + c * cy)
            rot_p = (base_eval @ T[:3, :3].T) + T[:3, 3]
            d, _ = tree.query(rot_p)
            rms = float(np.sqrt(np.mean(d ** 2)))
            if rms < best_rms:
                best_rms = rms
                best_T = T
        return _apply_trsf(base_step_shape, best_T), best_rms

    # Axis-aligned duplicate (base bracket (1..3), foot (1..3), window clip (1..3), front window clip (1))
    dup_pts = _sample_shape_vertices(dup_orig_shape)
    d_min, d_max = _shape_bbox(dup_orig_shape)
    d_ctr = 0.5 * (d_min + d_max)
    d_ext = d_max - d_min
    tree = cKDTree(dup_pts - d_ctr)

    b_pts = _sample_shape_vertices(base_step_shape)
    b_min, b_max = _shape_bbox(base_step_shape)
    b_ctr = 0.5 * (b_min + b_max)
    b_ext = b_max - b_min
    b_c = b_pts - b_ctr
    if len(b_c) > 1500:
        b_eval = b_c[np.linspace(0, len(b_c) - 1, 1500, dtype=int)]
    else:
        b_eval = b_c

    best_R = np.eye(3, dtype=np.float64)
    best_score = 1e18
    for R in _SO3_24:
        ext_err = float(np.linalg.norm(np.abs(R) @ b_ext - d_ext))
        dists, _ = tree.query(b_eval @ R.T)
        rms = float(np.sqrt(np.mean(dists ** 2)))
        sc = rms + 0.6 * ext_err
        if sc < best_score:
            best_score = sc
            best_R = R

    T = np.eye(4, dtype=np.float64)
    T[:3, :3] = best_R
    T[:3, 3] = d_ctr - (best_R @ b_ctr)
    return _apply_trsf(base_step_shape, T), best_score


# ---------------------------------------------------------------------------
# STL Verification Gate
# ---------------------------------------------------------------------------
def verify_all_stls(orig_extents: dict[str, np.ndarray]) -> bool:
    print("\n=== FULL 34-STL VERIFICATION GATE ===")
    failures = 0
    for p in sorted(STL_DIR.glob("*.stl")):
        m = trimesh.load(p, force="mesh")
        wt = bool(m.is_watertight)
        parts = m.split(only_watertight=False) if wt else [m]
        n_shells = len(parts)
        min_z = float(m.bounds[0, 2])
        vol = float(m.volume) if wt else 0.0
        tri_zmax = m.vertices[m.faces][:, :, 2].max(axis=1)
        bed_area = float(m.area_faces[(tri_zmax <= 0.05) & (m.face_normals[:, 2] < -0.95)].sum())
        ok_shells = (n_shells == 1) or (p.name == "deck-pillars.stl" and n_shells == 2)
        ok_z = abs(min_z) < 0.005
        min_bed = 25.0 if p.name == "claw-finger.stl" else 40.0
        ext_err = 0.0
        if p.name in orig_extents:
            ext_err = float(np.max(np.abs(m.extents - orig_extents[p.name])))
        ok_ext = ext_err <= 0.25
        ok = wt and vol > 0.0 and ok_shells and ok_z and bed_area >= min_bed and ok_ext
        if not ok:
            failures += 1
        tag = "OK" if ok else "FAIL"
        print(
            f"  [{tag:4s}] {p.name:28s} | sh={n_shells} | wt={str(wt):5s} | "
            f"minZ={min_z:6.3f} | bed={bed_area:7.1f}mm2 | extE={ext_err:5.3f}mm | "
            f"tris={len(m.faces):6d} | size={m.extents[0]:5.1f}x{m.extents[1]:5.1f}x{m.extents[2]:5.1f}"
        )
    if failures:
        print(f"\nERROR: {failures} STL(s) failed verification!")
        return False
    print(f"\nSUCCESS: All {len(list(STL_DIR.glob('*.stl')))} STLs passed watertight, outward-normal, bed-area & extent gates.")
    return True


# ---------------------------------------------------------------------------
# Main Orchestrator
# ---------------------------------------------------------------------------
def main() -> int:
    from OCP.collections import Sequence_TDF_Label
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.Interface import Interface_Static
    from OCP.STEPCAFControl import STEPCAFControl_Reader, STEPCAFControl_Writer
    from OCP.STEPControl import STEPControl_AsIs
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.XCAFDoc import XCAFDoc_DocumentTool

    t_start = time.perf_counter()
    print("=== NecroClaw Production B-Rep Edge Rounding & STEP Sync ===")

    # Record original STL outer extents before overwriting
    orig_extents: dict[str, np.ndarray] = {}
    for p in sorted(STL_DIR.glob("*.stl")):
        m = trimesh.load(p, force="mesh")
        orig_extents[p.name] = m.extents.copy()

    # 1. Read STEP into XDE document
    doc = TDocStd_Document(TCollection_ExtendedString("MDTV-XCAF"))
    reader = STEPCAFControl_Reader()
    reader.SetNameMode(True)
    reader.SetColorMode(True)
    reader.SetLayerMode(True)
    if reader.ReadFile(str(STEP_PATH)) != IFSelect_RetDone:
        raise RuntimeError(f"Failed to read {STEP_PATH}")
    reader.Transfer(doc)
    shape_tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())

    def get_label_name(lbl) -> str:
        att = TDataStd_Name()
        if lbl.FindAttribute(TDataStd_Name.GetID_s(), att):
            return att.Get().ToExtString()
        return ""

    seq = Sequence_TDF_Label()
    shape_tool.GetShapes(seq)
    label_by_name: dict[str, Any] = {}
    dup_labels_by_base: dict[str, list[tuple[str, Any]]] = {}
    for i in range(1, seq.Length() + 1):
        lbl = seq.Value(i)
        nm = get_label_name(lbl)
        if not nm:
            continue
        label_by_name[nm] = lbl
        m_dup = re.match(r"^(PRINT .+) \(\d+\)$", nm)
        if m_dup:
            dup_labels_by_base.setdefault(m_dup.group(1), []).append((nm, lbl))

    print(f"Loaded XDE STEP: {seq.Length()} shapes ({len(dup_labels_by_base)} duplicated PRINT groups)")

    # 2. Extract and pre-repair all 32 STEP-backed prototype shapes into a temp dir for multi-core workers
    work_dir = Path(tempfile.mkdtemp(prefix="nc_round_"))
    try:
        jobs: list[dict[str, Any]] = []
        # Handle PRINT carriage split specially (2 STLs -> 1 STEP label)
        carriage_lbl = label_by_name["PRINT carriage"]
        carriage_main, carriage_clamp = _split_carriage_brep(shape_tool.GetShape_s(carriage_lbl))

        for stl_name, step_label in sorted(STL_TO_STEP_NAME.items()):
            in_brep = work_dir / f"in_{stl_name}.brep"
            out_brep = work_dir / f"out_{stl_name}.brep"

            if stl_name == "carriage.stl":
                shp = carriage_main
            elif stl_name == "carriage-belt-clamp.stl":
                shp = carriage_clamp
            else:
                lbl = label_by_name.get(step_label)
                if lbl is None:
                    raise RuntimeError(f"Missing STEP prototype label: {step_label}")
                shp = shape_tool.GetShape_s(lbl)
                if stl_name == "claw-cage.stl":
                    shp = _repair_claw_cage_brep(shp)
                elif stl_name == "prize-chute.stl":
                    shp = _repair_prize_chute_brep(shp)

            _shape_to_brep_file(shp, in_brep)
            jobs.append(
                {
                    "part_name": stl_name,
                    "step_label": step_label,
                    "in_brep": str(in_brep),
                    "out_brep": str(out_brep),
                    "stl_path": str(STL_DIR / stl_name),
                }
            )

        # 3. Run multi-core ProcessPoolExecutor across all 32 STEP-backed parts!
        max_workers = min(len(jobs), max(1, (os.cpu_count() or 4)))
        print(f"Dispatching {len(jobs)} B-Rep rounding jobs across {max_workers} CPU workers...")
        results: dict[str, dict[str, Any]] = {}
        with ProcessPoolExecutor(max_workers=max_workers) as pool:
            fut_map = {pool.submit(_worker_round_part, j): j["part_name"] for j in jobs}
            for fut in as_completed(fut_map):
                res = fut.result()
                results[res["part_name"]] = res
                st = res["stats"]
                print(
                    f"  [ROUND] {res['part_name']:28s} | sharp90: {st['sharp_before']:3d} -> {st['sharp_after']:3d} | "
                    f"V={st['vert_applied']:2d} S={st['special_applied']:2d} B={st['bot_applied']:2d} T={st['top_applied']:2d} | "
                    f"tris={res['tris']:6d} | {res['elapsed_s']:4.1f}s"
                )

        # 4. Build the 2 parametric B-Rep mounts (esp32-holder.stl & lcd-12864-mount.stl)
        for builder_fn, fname in [
            (build_esp32_holder_brep, "esp32-holder.stl"),
            (build_lcd_12864_mount_brep, "lcd-12864-mount.stl"),
        ]:
            res = builder_fn(STL_DIR / fname)
            results[fname] = res
            st = res["stats"]
            print(
                f"  [BREP ] {fname:28s} | sharp90: {st['sharp_before']:3d} -> {st['sharp_after']:3d} | "
                f"V={st['vert_applied']:2d} B={st['bot_applied']:2d} T={st['top_applied']:2d} | tris={res['tris']:6d}"
            )

        # 5. Update ALL XDE STEP prototypes (primary + recombined carriage + all (1)/(2)/(3) duplicates!)
        print("\nUpdating XDE STEP prototypes...")
        updated_primary_shapes: dict[str, Any] = {}

        # Recombine carriage + carriage-belt-clamp into 2-solid compound
        c_main_shp = _brep_file_to_shape(Path(results["carriage.stl"]["out_brep"]))
        c_clamp_shp = _brep_file_to_shape(Path(results["carriage-belt-clamp.stl"]["out_brep"]))
        c_comp = _make_compound([c_main_shp, c_clamp_shp])
        shape_tool.SetShape(carriage_lbl, c_comp)
        updated_primary_shapes["PRINT carriage"] = c_comp

        for stl_name, step_label in sorted(STL_TO_STEP_NAME.items()):
            if stl_name in ("carriage.stl", "carriage-belt-clamp.stl"):
                continue
            lbl = label_by_name[step_label]
            shp_new = _brep_file_to_shape(Path(results[stl_name]["out_brep"]))
            shape_tool.SetShape(lbl, shp_new)
            updated_primary_shapes[step_label] = shp_new

        # Sync duplicated XDE prototypes (foot (1..3), base bracket (1..3), window clips, claw finger/link (1..2))
        dup_synced = 0
        for base_label, dup_list in sorted(dup_labels_by_base.items()):
            base_shp = updated_primary_shapes.get(base_label)
            if base_shp is None:
                continue
            for dup_name, dup_lbl in dup_list:
                dup_orig = shape_tool.GetShape_s(dup_lbl)
                aligned_shp, rms = _align_duplicate_prototype(base_shp, dup_orig, dup_name)
                shape_tool.SetShape(dup_lbl, aligned_shp)
                dup_synced += 1
        print(f"Updated {len(updated_primary_shapes)} primary + {dup_synced} duplicate PRINT prototypes in XDE.")
        shape_tool.UpdateAssemblies()

        # 6. Export updated XDE STEP to staging file + AP214 SR+SRR normalization
        staging_step = work_dir / "claw-machine-staging.step"
        Interface_Static.SetCVal_s("write.step.schema", "AP214")
        Interface_Static.SetCVal_s("write.step.unit", "MM")
        writer = STEPCAFControl_Writer()
        writer.SetNameMode(True)
        writer.SetColorMode(True)
        writer.SetLayerMode(True)
        writer.Transfer(doc, STEPControl_AsIs)
        if writer.Write(str(staging_step)) != IFSelect_RetDone:
            raise RuntimeError("STEPCAFControl_Writer failed!")

        n_srr = _normalize_ap214_srr(staging_step)
        print(f"Exported staging STEP ({staging_step.stat().st_size / 1e6:.2f} MB, {n_srr} AP214 SR+SRR pairs).")

        # 7. Verify ALL 34 STLs pass strict watertight/Z=0/bed-area/extent gates
        if not verify_all_stls(orig_extents):
            return 1

        # 8. Validate staging STEP directly with tools/extract_step_truth.py parser before atomic replace!
        print("\nValidating staging STEP against tools/extract_step_truth.py...")
        sys.path.insert(0, str(ROOT / "tools"))
        import extract_step_truth as est

        ents = est.parse_step_entities(staging_step)
        occs = est.extract_step_occurrences(ents)
        missing_stls = [
            (k, v)
            for k, v in sorted(est.STL_TO_STEP_NAME.items())
            if not est._match_occurrence_exact(occs, v)
        ]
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
        missing_hw = []
        for k, lbl in hw_groups.items():
            if k == "extrusions_2040":
                ms = [o for o in occs if o["name"].startswith("REUSE 2040 x 420 extrusion")]
            else:
                ms = est._match_occurrence_exact(occs, lbl)
            if not ms:
                missing_hw.append((k, lbl))

        print(f"  Staging STEP: {len(ents)} entities, {len(occs)} occurrences, missing_stls={len(missing_stls)}, missing_hw={len(missing_hw)}")
        if missing_stls or missing_hw:
            print("  MISSING STLs:", missing_stls)
            print("  MISSING HW:", missing_hw)
            raise RuntimeError("Staging STEP failed extract_step_truth validation!")

        # 9. Atomic replace cad/claw-machine.step
        tmp_target = STEP_PATH.with_suffix(".step.tmp")
        shutil.copy2(staging_step, tmp_target)
        os.replace(tmp_target, STEP_PATH)
        print(f"Atomically replaced {STEP_PATH} ({STEP_PATH.stat().st_size / 1e6:.2f} MB).")

        # Summary totals
        tot_before = sum(r["stats"]["sharp_before"] for r in results.values())
        tot_after = sum(r["stats"]["sharp_after"] for r in results.values())
        print(
            f"\n=== SUMMARY ===\n"
            f"  Total unprotected sharp >=70° convex edges: {tot_before} -> {tot_after} "
            f"({100.0 * (tot_before - tot_after) / max(1, tot_before):.1f}% rounded)\n"
            f"  Elapsed: {time.perf_counter() - t_start:.1f}s"
        )
        return 0
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
