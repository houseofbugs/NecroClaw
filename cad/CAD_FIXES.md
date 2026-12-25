# NecroClaw CAD & STL Repair Notes

All **34 printable STLs** in [`../stl/`](../stl) have been repaired, cleaned, and oriented flat on `Z = 0.0` using [`../tools/repair_stls.py`](../tools/repair_stls.py).

## What Was Fixed in `stl/`

| File | Original Defect | NecroClaw Fix |
|---|---|---|
| `claw-cage.stl` | Severed into **3 disconnected wedges** with `8.800 mm` air gaps between every pair | Boolean-unioned a continuous top flange bridge ring (`r_in = 23.5 mm`, `r_out = 29.6 mm`, `7 mm` thick) into all 3 wedges → **1 solid watertight mesh**, flipped flat onto `Z = 0` for support-free printing |
| `carriage.stl` | Exported 2 bodies in one file, leaving a `20 × 8 × 2.4 mm` belt-clamp cap floating `2.0 mm` in mid-air | Split cleanly into `carriage.stl` (main body) and `carriage-belt-clamp.stl` (separate flat-printed clamp cap), both resting flat on `Z = 0` |
| `prize-chute.stl` | Contained a sealed 6-vertex internal hollow cavity offset `3.0 mm` inside the ramp | Removed internal void shell → **1 watertight solid** flat on `Z = 0` |
| `claw-finger.stl` | Standing upright (`81 mm` tall) on a `3.7 mm²` tip (guaranteed layer delamination) | Rotated flat onto its side face so FDM perimeter loops follow the curved hook load path |
| `claw-link.stl` | Angled on `2.8 mm²` of bed contact | Rotated flat onto its `6.6 × 26.6 mm` side face so perimeters wrap both M3 pivot holes |
| 26 world-space STLs | Exported at assembly coordinates (`minZ` up to `559.5 mm`) | Oriented onto largest flat outer axis face, centered at `X = 0, Y = 0, minZ = 0.0` |
| `esp32-holder.stl` *(new)* | Missing | Parametric CSG bracket for a standard 30/38-pin ESP32-WROOM-32 DevKit mounting directly to the `2040` frame via M5 T-nuts |
| `lcd-12864-mount.stl` *(new)* | Missing | `55°` tilted arcade mount for the salvaged stock Ender 3 `12864` ST7920 graphic LCD + rotary encoder |

## Syncing Back to `claw-machine.f3d`

Open `cad/claw-machine.f3d` in Autodesk Fusion 360 and run [`fusion_fixes.py`](fusion_fixes.py) via **Utilities → Scripts and Add-Ins → Scripts → `+` → Run**.

### Remaining Donor-Dependent Holes (Measure Physical Hardware First)
- **EZBoard V2 PCB mounting holes** in `board-tray.stl`
- **Ender 3 Pro 24 V PSU holes** with factory cover/AC inlet fitted
- **4× endstop switch holes** (X, Y, Z, and optional chute backup switch on `PC0`)
- **`hoist-spool.stl` D-flat** matching your donor Z-motor shaft
- **Rear enclosure panel** (optional 4th `406 × 406 × 3 mm` acrylic sheet to close off the open back)
