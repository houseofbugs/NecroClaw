# NecroClaw Build Guide

Build and test in stages. Every stage verifies cleanly before moving to the next.

## 1. Strip the Donor Printers
- Salvage from 6 Ender 3 / Ender 3 Pro frames: `12× 2040 × 420 mm` uprights, `1× 2020 × 345 mm` X-beam, `5× 42-34` steppers, `9×` V-slot wheels, `1×` T8x8 lead screw + brass nut + `5→8 mm` coupler, `4×` endstop switches, `1×` Ender 3 Pro slim 24 V PSU (keep cover intact!), **`1×` stock `12864` ST7920 LCD + ribbon cable**, and all `M5x45` screws.
- Pick the straightest extrusions for the two top side rails and gantry beam.

## 2. Print All 34 Repaired STLs (`stl/`)
All STLs in `stl/` are already repaired, watertight, and oriented flat on `Z = 0.0`.
- **PETG (4–5 walls, 40% infill):** `claw-*`, `carriage`, `carriage-belt-clamp`, `trolley-*`, `hoist-spool`, `hoist-outrigger`, corner brackets, `base-bracket`, `esp32-holder`, `lcd-12864-mount`.
- **PLA fine:** `deck-*`, `front-fascia-*`, `prize-chute`, `prize-paddle`, `paddle-cam`, `foot`, window clips.
- **`claw-finger.stl` note:** Already rotated flat onto its side for maximum bending strength along the curved arm — add a brim + tree support under the narrower upper arm.
- **`front-fascia-left.stl`:** `225 mm` long — place diagonally on a `220 × 220 mm` bed.

### Print Quantities
| File | Qty | Notes |
|---|---:|---|
| `claw-yoke`, `claw-cage`, `claw-nut-carrier` | 1 ea | `claw-cage` is now a single monolithic piece! |
| `claw-finger`, `claw-link` | 3 ea | Flat-oriented for layer strength |
| `carriage`, `carriage-belt-clamp` | 1 ea | Clamp cap split out into its own flat STL |
| `trolley-left`, `trolley-right` | 1 ea | |
| `hoist-spool`, `hoist-outrigger` | 1 ea | Single-motor synchronized hoist |
| `gt2-20t-pulley` | up to 3 | Only if donor pulleys are press-fit/unusable |
| `front-corner-idler-left`, `-right` | 1 ea | |
| `rear-corner-motor-left`, `-right` | 1 ea | |
| `base-bracket`, `foot` | 4 ea | |
| `window-clip-lower`, `window-clip-upper` | 4 ea | |
| `front-window-clip` | 2 | |
| `front-fascia-left`, `-right` | 1 ea | |
| `deck-front-left`, `-right`, `deck-rear-left`, `-right` | 1 ea | |
| `deck-pillars`, `board-tray` | 1 ea | |
| `prize-chute`, `prize-paddle`, `paddle-cam` | 1 ea | Internal void removed from chute |
| `esp32-holder`, `lcd-12864-mount` | 1 ea | New NecroClaw hardware mounts! |

## 3. Build & Bench-Test the Claw First
1. Cut the T8x8 lead screw to `54 mm` and deburr both ends.
2. Bolt the brass nut onto `claw-nut-carrier`. Pin `claw-link` to each clevis (`M3x16`) and each `claw-finger` (`M3x25` pivot). Pivots must swing effortlessly without binding.
3. Slide the carrier between the cage posts, bolt the monolithic `claw-cage` to `claw-yoke`, fit the `42-34` motor + coupler, and thread the screw in.
4. Confirm fingers travel smoothly from open to closed in ~1.05 turns (`8.4 mm` nut travel).

## 4. Frame & Motion Stack-Up
1. Drill the 4 side rails (`2040 × 420 mm`): four `5.5 mm` holes through the `40 mm` depth at **`10, 30, 390, and 410 mm`** from one end.
2. Assemble uprights with `M5x45` screws (tap M5 if unthreaded), add top beams + base beams + feet, and square diagonals before final tightening.
3. **V-slot wheels — USE `M5x25` (NOT `M5x16`!)**: Add a thin M5 inner-race shim/washer between the bearing and printed PETG boss so tightening never pinches the seals or creeps loose.
4. Fit GT2 belts, `carriage-belt-clamp`, `hoist-spool` (with M5 nut in slot + `F695-2RS` bearing in `hoist-outrigger` secured with `M5x16`), and double-check that opposing dual-Z front/back motors drive in the **same** direction (swap one coil pair on one motor if reversed).
5. Add **1.5 m stepper/endstop extensions** with zip ties and leave a clean coiled loop to the claw motor.

## 5. Electrical Wiring (TH3D EZBoard V2 + ESP32 + 12864 LCD)

### EZBoard V2 Power Jumper
- Set Jumper **`E`** to **`REG`** when running from the 24 V PSU (never leave on `USB` under motor load!).

### Header `N` (Serial) → ESP32-WROOM-32 DevKit (`4-wire cable`)
| EZBoard V2 Header `N` | ESP32-WROOM-32 Pin | Purpose |
|---|---|---|
| `5V` | `VIN` / `5V` | Powers ESP32 directly from EZBoard |
| `GND` | `GND` | Common ground reference |
| `TX` (`PA9`) | `GPIO16` (`RX2`) | Telemetry, phase events & HUD replies |
| `RX` (`PA10`) | `GPIO17` (`TX2`) | Motion, config & HUD commands |
| `NC` | *(leave open)* | Not connected |

### Prize Chute Win Microswitch → ESP32 `GPIO27` (Primary)
- Wire the chute paddle microswitch (`COM` and `NO`) directly to **ESP32 `GND`** and **`GPIO27`**.
- The ESP32 arms `GPIO27` via an `IRAM_ATTR` hardware interrupt *before* the claw begins releasing — eliminating the classic `M400` serial blind window completely!
- *(Optional backup:)* A second switch or splitter can connect to EZBoard V2 `FIL. SENSOR` (`PC0`).

### Salvaged Stock Ender 3 `12864` LCD → EZBoard V2 `EXP1`
- Plug the single 10-pin ribbon cable directly from the stock Ender 3 LCD into `EXP1` (`U`). Mount the LCD on the front/side rail using `lcd-12864-mount.stl`.
- *(Optional:)* Plug a **TH3D EZNeo 220 RGB** strip into the `NEOPIXEL` header (`PA8`).

### Prize Paddle Pivot Fix
- Secure the left side of `prize-paddle.stl` through `prize-chute.stl` (`3.4 mm` clearance hole) into the paddle's `2.8 mm` pilot hole using an **`M3x20` self-tapping screw** (leave slight play so the paddle swings freely).

## 6. Flash & First Calibration Run
1. Flash `firmware/ezboard-stm32/.pio/build/ezboard_v2/SDCARD/firmware.bin` via MicroSD card. Confirm `NECROCLAW by TH3D STUDIO` boots on the `12864` LCD with chime!
2. Flash `firmware/esp32-wifi` via PlatformIO USB. Connect to `NecroClaw-Setup` (`th3dstudio`) to configure Wi-Fi.
3. Click the `12864` knob → **NECRO SERVICE MENU** → test **Home All Axes** first with your hand on the **external AC power switch**.
4. Verify claw starts raised (`Y = 0`), moves cleanly to `X = 180, D = 165`, refuses drops inside `X < 160, D < 140`, and triggers **WINNER!** instantly when you tap the chute paddle during jaw release.
5. Start `Drop Depth` at `50 mm` and step upward `20 mm` at a time to `180 mm` max.
