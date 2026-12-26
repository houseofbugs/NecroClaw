# NecroClaw CAD & STL Repair + Production B-Rep Edge Rounding Notes

All **34 printable STLs** in [`../stl/`](../stl) and the master assembly [`claw-machine.step`](claw-machine.step) have been repaired, B-Rep edge-rounded (Voron/Prusa Pro Mix profile), tessellated at high conformal accuracy (`0.025 mm` linear / `0.10 rad` angular), and verified flat on `Z = 0.000` using [`../tools/round_printed_parts.py`](../tools/round_printed_parts.py) (with standalone `manifold3d` fallback preserved in [`../tools/repair_stls.py`](../tools/repair_stls.py)).

## Production B-Rep Edge Rounding & STEP Sync (`tools/round_printed_parts.py`)

Run reproducibly via:
```bash
uv run --python 3.11 --with build123d --with trimesh --with scipy --with numpy python tools/round_printed_parts.py
```

- **XDE STEP Round-Trip:** Loaded `cad/claw-machine.step` via `OCP.STEPCAFControl.STEPCAFControl_Reader` (`XCAFDoc_DocumentTool.ShapeTool_s`), applied deterministic B-Rep repairs and Voron/Prusa Pro Mix fillets/chamfers across all **31 primary + 17 duplicated `PRINT *`** prototypes (preserving 100% of product names, colors, and occurrence `TopLoc_Location` transforms), normalized AP214 `SHAPE_REPRESENTATION_RELATIONSHIP` links (`73` pairs), and verified **0 missing STLs (32/32)** and **0 missing hardware groups (20/20)** via `tools/extract_step_truth.py` (`372,509` entities, `133` solid occurrences).
- **Sharp >=70° Convex Outer Edge Reduction:** **`1,349 -> 168`** (**87.5% rounded** across all 34 parts; 23 parts reduced to `0` sharp outer edges, with remaining edges concentrated in protected micro-serrations/standoff junctions).
- **Hard-Protected Mechanical Features (NEVER rounded):**
  - All concave cylindrical/conical bores & bolt holes (M2.5/M3/M4/M5, M3 4-bar linkage bores, 5 mm motor/bearing shafts, 8 mm T8 nut bore, 22 mm NEMA-17 pilot bore) and circular hole rims (`R <= 13.5 mm`).
  - All GT2 2 mm-pitch tooth profiles on `gt2-20t-pulley.stl`, `carriage.stl`, `carriage-belt-clamp.stl`, and `claw-yoke.stl`.
  - All concave internal 90° mating channels (2040/2020 extrusion slots, V-slot tongues, NEMA-17 mounting faces, 3 mm acrylic window channels) via signed outward-normal dihedral convexity filtering (`turn > 25°`).
- **Voron/Prusa Pro Mix Edge Profile (Print-Bed `Z >= 0` Space):**
  - **Bottom print-bed convex outer perimeter (`Z <= 0.05 mm`):** `0.40 mm × 45°` elephant-foot chamfer (`0.30 mm` on thin `< 3.5 mm` parts; `0.08 mm` relief on `claw-finger.stl`'s narrow side-print contact pad to maintain `25.3 mm² >= 25 mm²`), preserving flat `minZ = 0.000 mm`.
  - **Vertical convex outer corners (`|tz| >= 0.78`):** `2.4 mm` large / `1.6 mm` medium / `0.9 mm` thin-compact radius cascade, applied before horizontal passes for seamless corner flow.
  - **Top & sloped exposed convex outer edges:** `1.2 mm` large/medium (`0.9 mm` on `4.0 mm` deck tiles, `0.55 mm` on thin parts keeping `R_top + C_bot < thickness - 0.6 mm`).
- **Functional Print Refinements:**
  - `hoist-spool.stl`: `0.75 mm` anti-chafe fillets on outer circular flange rims (`r ≈ 18 mm`) and groove-entry shoulders (`5 mm` bore and `r = 12 mm` groove cores untouched).
  - `gt2-20t-pulley.stl`: `0.40 mm` edge-break on outer flange rims (`r ≈ 8 mm`) only; all 20 GT2 teeth untouched.
  - `claw-yoke.stl`: `0.85–1.05 mm` flared anti-chafe lips on top twin hoist-belt slot mouths + exterior arm fillets (`80 -> 0` sharp edges).
  - `claw-finger.stl`: smooth outer curved spine & scoop blade fillets (`125 -> 42` sharp edges; M3 pivot/ear bores & grip serrations preserved; `bed = 25.3 mm²`).
  - `prize-chute.stl`: `2.2 mm` anti-snag fillets on top drop-in rim and front exit lip (`53 -> 0` sharp edges).
  - `esp32-holder.stl` & `lcd-12864-mount.stl`: rebuilt natively in OCP B-Rep with `2.8–3.0 mm` outer ear/corner fillets, `0.65–0.85 mm` top fillets, and `0.40 mm × 45°` bed chamfers while preserving identical dual ESP32-S3/WROOM standoffs (`63.5×20.5` & `51×23 mm`), `24 mm` dual-USB-C cutout, `55°` LCD bezel, and M5/M3 holes.

## Original Structural Defects Repaired (Now Synced in Both `stl/` & `cad/claw-machine.step`)

| File | Original Defect | NecroClaw B-Rep Fix |
|---|---|---|
| `claw-cage.stl` | Severed into **3 disconnected wedges** with `8.800 mm` air gaps between every pair | B-Rep boolean-fused a continuous top flange bridge ring (`r_in = 23.5 mm`, `r_out = 29.6 mm`, `Z = [401.0, 408.0]` around exact symmetry axis `(215.0, 185.0)`) into all 3 wedges → **1 solid watertight B-Rep** in both STEP and STL |
| `carriage.stl` | Exported 2 bodies in one file, leaving a `20 × 8 × 2.4 mm` belt-clamp cap floating `2.0 mm` in mid-air | Split cleanly into `carriage.stl` (`128.5 × 86.0 × 50.0 mm`) and `carriage-belt-clamp.stl` (`20.0 × 8.0 × 2.4 mm`), rounded independently, and recombined into a 2-solid `TopoDS_Compound` in `cad/claw-machine.step` |
| `prize-chute.stl` | Contained a sealed 5-face internal hollow cavity inside the ramp | Rebuilt outer `TopoDS_Shell` as a 1-shell `MANIFOLD_SOLID_BREP` → **1 watertight solid** in both STEP and STL |
| `claw-finger.stl` | Standing upright (`81 mm` tall) on a `3.7 mm²` tip (guaranteed layer delamination) | Oriented flat on its side face (`bed = 25.3 mm²`) so FDM perimeter loops follow the curved hook load path |
| `claw-link.stl` | Angled on `2.8 mm²` of bed contact | Oriented flat on its `6.6 × 26.6 mm` side face (`bed = 132.2 mm²`) so perimeters wrap both M3 pivot holes |
| 26 world-space STLs | Exported at assembly coordinates (`minZ` up to `559.5 mm`) | Mapped via exact `SO(3)` 90° print-bed transforms (`minZ = 0.000`, XY centered at `(0, 0)`, outer extents within `<= 0.24 mm`) |
| `esp32-holder.stl` *(new)* | Missing | Native B-Rep dual-pattern bracket for **ESP32-S3-DevKitC-1 N16R8** (`63.5×20.5 mm`, `24 mm` dual-USB-C cutout) & **ESP32-WROOM-32** (`51×23 mm`) mounting to `2040` frame via M5 T-nuts (`78.0 × 68.0 × 12.0 mm`) |
| `lcd-12864-mount.stl` *(new)* | Missing | Native B-Rep `55°` tilted arcade mount for the salvaged stock Ender 3 `12864` ST7920 graphic LCD + rotary encoder (`96.1 × 46.3 × 65.4 mm`) |

## Syncing Back to `claw-machine.f3d`

Open `cad/claw-machine.f3d` in Autodesk Fusion 360 and run [`fusion_fixes.py`](fusion_fixes.py) via **Utilities → Scripts and Add-Ins → Scripts → `+` → Run**, or import the updated [`claw-machine.step`](claw-machine.step) directly (all product names, colors, and assembly transforms preserved).

### Remaining Donor-Dependent Holes (Measure Physical Hardware First)
- **EZBoard V2 PCB mounting holes** in `board-tray.stl`
- **Ender 3 Pro 24 V PSU holes** with factory cover/AC inlet fitted
- **4× endstop switch holes** (X, Y, Z, and optional chute backup switch on `PC0`)
- **`hoist-spool.stl` D-flat** matching your donor Z-motor shaft
- **Rear enclosure panel** (optional 4th `406 × 406 × 3 mm` acrylic sheet to close off the open back)
