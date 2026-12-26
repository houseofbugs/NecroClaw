# NecroClaw Printable Arcade Toys (`stl/toys/`)

All **10 printable prize STLs** in this folder correspond 1:1 with the **8 hero toys** inside the NecroClaw 3D simulator — sized at physical arcade prize scale (`~41–45 mm`, `R ≈ 21 mm`) so every toy fits cleanly inside the `128.8 mm` open 3-finger claw and drops effortlessly down the `110 × 120 mm` prize chute.

Every STL is generated deterministically by [`../../tools/build_toy_stls.py`](../../tools/build_toy_stls.py) using `manifold3d` + `trimesh` and verified **100% watertight, single-shell, flat on `Z = 0.00 mm`**, with a built-in **`0.4 mm` bottom elephant-foot chamfer** and **`>= 138 mm²` flat bed contact** for **zero-support printing** on any Ender 3 / FDM printer.

> **Note:** Machine frame and mechanical hardware STLs (`34` parts) remain strictly in the parent [`../`](..) directory.

---

## Printable Toy Catalog

| File | Simulator Kind | Dimensions (X × Y × Z) | Bed Contact | Solid Vol. | Target Print Weight | Notes |
|---|---|---:|---:|---:|---:|---|
| [`toy-gachapon-capsule.stl`](toy-gachapon-capsule.stl) | `gachapon` | `43.7 × 43.7 × 38.2 mm` | `425.6 mm²` | `38.09 cm³` | `~18–26 g` | 1-piece display `Ø42 mm` capsule w/ equatorial snap band & flat base |
| [`toy-gachapon-bottom.stl`](toy-gachapon-bottom.stl) | `gachapon` | `43.1 × 43.1 × 22.0 mm` | `425.6 mm²` | `6.06 cm³` | `~7 g` *(+ payload)* | Playable hollow snap-fit bottom cup (`2.0 mm` wall, internal detent collar, `0.25 mm` radial clearance) |
| [`toy-gachapon-top.stl`](toy-gachapon-top.stl) | `gachapon` | `43.1 × 43.1 × 22.6 mm` | `138.4 mm²` | `5.27 cm³` | `~6 g` *(pair ~13–25 g filled)* | Matching hollow snap-fit top dome (`2.0 mm` wall, mating snap groove); oriented **rim-down on `Z = 0`** |
| [`toy-chrome-skull.stl`](toy-chrome-skull.stl) | `chrome_skull` | `32.3 × 40.2 × 41.8 mm` | `427.0 mm²` | `29.69 cm³` | `~15–22 g` | Sculpted NecroClaw Cyber-Skull w/ recessed eye sockets, optic bosses, nasal cavity & teeth ridges |
| [`toy-silk-spool.stl`](toy-silk-spool.stl) | `silk_spool` | `41.0 × 41.0 × 27.6 mm` | `1100.0 mm²` | `24.00 cm³` | `~15–20 g` | Mini TH3D filament spool w/ 7 wound-filament ribs, `Ø13 mm` bore, 4 tie holes & `45°` support-free upper flare |
| [`toy-zombie-duck.stl`](toy-zombie-duck.stl) | `zombie_duck` | `36.0 × 45.2 × 36.6 mm` | `391.1 mm²` | `18.70 cm³` | `~15–19 g` | Undead rubber duck w/ upturned tail, folded wings, round left eye, stitched `X` button eye & forehead staples |
| [`toy-mystery-cube.stl`](toy-mystery-cube.stl) | `mystery_cube` | `30.5 × 30.5 × 30.5 mm` | `864.3 mm²` | `26.70 cm³` | `~16–22 g` | Rounded arcane cube (`~43 mm` diagonal) w/ recessed rune frames, bars & diamond emblems on all 5 visible faces |
| [`toy-trophy.stl`](toy-trophy.stl) | `trophy` | `40.6 × 28.6 × 44.0 mm` | `559.5 mm²` | `12.36 cm³` | `~15–18 g` | Champion chalice w/ chamfered plinth, hollow cup & self-supporting `>48°` swept handles |
| [`toy-plush-octopus.stl`](toy-plush-octopus.stl) | `plush_octopus` | `42.3 × 42.3 × 34.8 mm` | `758.0 mm²` | `26.11 cm³` | `~15–21 g` | Cute chubby 8-tentacle desk octopus w/ cross-stitched button eyes, cheek pads & curved smile |
| [`toy-maker-loot-box.stl`](toy-maker-loot-box.stl) | `maker_loot_box` | `32.8 × 30.3 × 32.5 mm` | `845.2 mm²` | `24.19 cm³` | `~15–21 g` | TH3D Studio gift parcel w/ lid seam groove, waist band, crossed straps, self-supporting dual bow & shipping label |

---

## Recommended Slicer Profile (Tuned for EZBoard V2 `450 mA` Claw Grip)

The NecroClaw `TMC2209` StallGuard grip (`450 mA` default) lifts prizes most reliably when finished toys weigh **`15–28 g`**.

- **Layer height:** `0.20 mm` (drop to `0.16 mm` for extra-smooth `toy-chrome-skull.stl` or `toy-gachapon-top.stl` dome curves)
- **Walls / Perimeters:** `2` walls (`0.84 mm` line width total) — use `3` walls on `toy-gachapon-bottom.stl` and `toy-gachapon-top.stl` for crisp snap-fit spring retention
- **Infill:** `12–18%` **Gyroid** (bump `toy-trophy.stl` or `toy-zombie-duck.stl` to `25–35%` infill if you want them closer to `18–20 g` for heavier arcade feel!)
- **Supports:** **OFF** — every toy is engineered with `<= 45°` overhangs, `0.4 mm` bottom chamfer, and generous bed contact
- **Brim:** None required (optional `4 mm` outer brim on `toy-gachapon-top.stl` if your bed adhesion is marginal)
- **Playable Gachapon Capsules:** Print `toy-gachapon-bottom.stl` + `toy-gachapon-top.stl`, drop in candy, stickers, keycaps, QR giveaway vouchers, or `1–2` M8 steel nuts (`~5–10 g` ballast), and snap together!

---

## Filament Pairing Tips (Match the 3D Simulator!)

| Toy | Suggested Filament & Finish |
|---|---|
| **Gachapon Bottom / Top** | Bright neon magenta, cyan, or lime **PLA / PETG** bottom + **Clear Natural PETG** top dome (`0.16 mm`, `100%` cooling off on inner dome for maximum clarity) |
| **Cyber-Skull** | **Silk Chrome Silver** or **Silk 24K Gold PLA** (pop the recessed eye sockets with a dab of neon-green or crimson acrylic paint pen!) |
| **Mini TH3D Spool** | **Matte Black PLA** for lower/upper flanges with a mid-print color swap (around `Z = 3.4 mm` and `Z = 21.0 mm`) to **TH3D Orange / Silk Purple / Neon Green** for the 7 wound coils |
| **Zombie Duck** | **Toxic Green / Glow-in-the-Dark PLA** (optional orange paint marker on bill, silver marker on `X`-stitch eye & forehead staples) |
| **Mystery Cube** | **Matte Charcoal / Carbon Black PLA** with neon-green or cyan paint wash wiped into the recessed rune channels |
| **Champion Trophy** | **Silk Gold / Brass PLA** (optional color swap at `Z = 11.4 mm` for a matte black plinth + gold chalice!) |
| **Chubby Desk Octopus** | **Pastel Pink / Mint / Lavender Matte PLA** (or **Fuzzy Skin** `0.15 mm / 0.4 mm` in your slicer for a real plush-fabric texture!) |
| **Maker Loot Box** | **Kraft Cardboard Brown** or **Matte Black PLA** (pause/swap at `Z = 26.2 mm` for a crimson or neon-green ribbon bow!) |

---

## Regenerating STLs

```bash
python tools/build_toy_stls.py
```
