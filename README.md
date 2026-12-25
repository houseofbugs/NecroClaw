# NecroClaw — by TH3D Studio

> **Six Dead Enders. One Undead Arcade.**  
> An open-source, Wi-Fi-controlled livestream claw machine resurrected from retired Ender 3 / Ender 3 Pro printers — powered by a **TH3D EZBoard V2**, custom **STM32F405 OpenBLT arcade firmware**, a **salvaged Ender 3 `12864` LCD**, and a **hardened ESP32 Wi-Fi appliance** built for Streamlabs OBS.

![NecroClaw](images/hero.png)

> **Status: Hardware-Ready Design & Verified Firmware/Simulator Suite.**  
> All **34 STLs** are repaired, watertight, and oriented flat on `Z = 0.0`. Both **STM32F405 (`EZBoard V2`)** and **ESP32-WROOM-32** PlatformIO firmwares build cleanly. The **desktop hardware + `12864` LCD simulator** and automated test suite pass offline before you spend a dollar on parts.

---

## Why NecroClaw?

Born from the salvage-frame spirit of `ClaudeMachine` and engineered end-to-end as a **TH3D Studio** open-source arcade showcase, NecroClaw turns retired 3D printers into a legit livestream claw cabinet:

- **Zero Marlin printer bloat:** Custom timer-driven `STM32F405` firmware running directly on the **TH3D EZBoard V2** via OpenBLT MicroSD flashing (`firmware.bin`). Permanent hoist holding torque so the claw **never** free-falls mid-stream.
- **Zombie-arcade `12864` HUD (`$0` salvaged!):** Plug your dead Ender 3's stock `12864` ST7920 graphic LCD straight into `EXP1` for animated swinging-claw attract mode, live player radar + countdown bar, pixel-art win/miss alerts, piezo chiptunes, and a rotary-knob service menu.
- **Wi-Fi Stream Appliance on ESP32:** Powered over a single 4-wire cable from the EZBoard V2's **Header `N` serial port** (`5V / GND / TX / RX`). Includes NVS captive-AP setup (`NecroClaw-Setup`), `http://necroclaw.local`, constant-time `X-API-Key` auth, WebSocket + REST JSON API for your **Streamlabs OBS plugin**, and a ready-to-drop transparent Browser Source at **`/overlay`**.
- **Zero-blind-window win detection:** Prize chute microswitch wires straight to **ESP32 `GPIO27`** (`IRAM_ATTR` hardware interrupt with atomic debounce) and arms *before* the claw opens — catching sub-second drops reliably.
- **Full 3D WebGL2 / Three.js Desktop Simulator:** Boot the entire resurrected cabinet on any PC with zero hardware — rendering all **34 real binary STLs**, 15 dynamic EZNeo RGB LEDs, damped 2D pendulum claw sway, spinning hoist spool & T8 leadscrew, 3D free-falling prizes + chute paddle physics, WebAudio square-wave piezo chiptunes, and a live `128×64` ST7920 `CanvasTexture` mapped directly onto the 3D LCD bezel!

---

## At a Glance

| Spec | Value |
|---|---|
| Footprint | `420 × 460 mm` (`~450 mm` wide including motors) |
| Height | `595 mm` |
| Claw Travel | `246 mm` X · `255 mm` Depth · `195 mm` Hoist drop |
| Safe Keepouts | Chute `X < 160 mm & D < 140 mm` · Front window `D >= 10 mm` |
| Claw Mechanism | 3 linked fingers, T8x8 lead screw, TMC2209 StallGuard grip (`PB10`) |
| Motion System | 5 Ender 3 `42-34` steppers on 4 onboard TMC2209 drivers |
| Mainboard | [**TH3D EZBoard V2**](https://th3dstudio.com/product/ezboard-v2/) (`STM32F405RGT6`, custom OpenBLT firmware) |
| Wi-Fi Controller | Standard `ESP32-WROOM-32` DevKit (powered via Header `N`) |
| Display & Audio | Salvaged stock Ender 3 `12864` ST7920 LCD + rotary knob + piezo (`EXP1`) |
| Cabinet Lighting | Optional [**TH3D EZNeo 220 RGB Kit**](https://th3dstudio.com/shop/) on `PA8` |
| New Parts Total | **~`\$235–\$270`** (before tax/shipping, depending on acrylic/filament) |

---

## Architecture

```mermaid
flowchart LR
  SL["Streamlabs OBS Plugin<br/>(or Operator Web Deck)"] -->|"HTTP REST + X-API-Key<br/>WebSocket :81"| ESP["ESP32-WROOM-32<br/>necroclaw.local"]
  OBS["Streamlabs OBS<br/>Browser Source"] -->|"GET /overlay"| ESP
  SW["Prize Chute Switch"] -->|"GPIO27 IRAM_ATTR ISR<br/>(Zero Blind Window)"| ESP
  ESP <-->|"Header N UART 115200<br/>5V / GND / TX / RX"| STM["TH3D EZBoard V2<br/>STM32F405 Custom FW"]
  STM -->|"TMC2209 UART<br/>40 kHz Step Engine"| MOT["X, Dual-Z, Single Hoist Y,<br/>StallGuard Claw E"]
  STM <-->|"EXP1 Single Ribbon"| LCD["Salvaged Ender 3<br/>12864 LCD + Knob + Piezo"]
  STM -->|"PA8 WS2812B"| LED["Optional EZNeo<br/>15-LED Arcade Bar"]
```

---

## Quick Start (Try It Right Now — No Hardware Needed!)

Boot the GPU-accelerated **full 3D WebGL2 / Three.js desktop simulator** — rendering all **34 repaired CAD STLs**, 15 glowing EZNeo RGB LEDs, 60 Hz pendulum claw & 3D prize-drop physics, WebAudio piezo chiptunes, and the emulated **stock Ender 3 `12864` ST7920 LCD** (both mapped live onto the 3D bezel and zoomed in the collapsible left HUD dock), alongside the embedded REST API on `http://127.0.0.1:8088`:

```bash
python -m pip install trimesh manifold3d numpy
python software/necroclaw_sim.py                  # Full 3D WebGL2 app window + 60 Hz API (:8088)
python software/necroclaw_sim.py --port 8088      # Custom HTTP port (auto-falls back if busy)
python software/necroclaw_sim.py --headless       # Headless 60 Hz physics + REST API server only
python software/necroclaw_sim.py --self-test      # Smoke-test 3D manifest, STLs, sim_state & v1 API
python software/necroclaw_sim.py --tk             # Legacy 2D Tkinter simulator fallback
```

> Or open **`http://127.0.0.1:8088/sim3d`** in any WebGL2 browser while the server is running.

Keyboard, mouse & camera controls inside the 3D simulator:
- **`Arrow keys` / `WASD`** — Steer active player's claw (`X` / `Depth`)
- **`Space`** — Drop claw
- **`Q` / `E`** *(or drag / scroll the HUD rotary knob)* — Turn `12864` rotary encoder CCW / CW
- **`Enter`** *(or click knob)* — Click knob (open/navigate NecroClaw Service Menu)
- **`P`** — Manually trigger prize chute microswitch (`ESP32 GPIO27` + 3D chute paddle swing)
- **`1`–`5` / `0`** — Camera presets: **`1`** Hero 3/4 · **`2`** Claw Close-up · **`3`** Front `12864` LCD · **`4`** Top-Down Pit · **`5`** Under-Deck Electronics Bay · **`0`** Reset Hero
- **Mouse drag / scroll wheel** — Smooth OrbitControls tumble, pan & zoom

Run the CLI against the simulator (or your real `http://necroclaw.local`):

```bash
python software/necroclaw_cli.py --url http://127.0.0.1:8088 status
python software/necroclaw_cli.py --url http://127.0.0.1:8088 join viewer_one
python software/necroclaw_cli.py --url http://127.0.0.1:8088 move right --user viewer_one
python software/necroclaw_cli.py --url http://127.0.0.1:8088 drop --user viewer_one
```

Run the full automated verification suite (checks all 34 STLs, keepouts, sub-second win latching, queue security, `128×64` LCD modes, HTTP auth, 3D manifest/STL streaming, 60 Hz physics state, and path-traversal guards):

```bash
python software/test_necroclaw.py
```

---

## Hardware & Bill of Materials

### Salvaged from Retired Ender 3 / Ender 3 Pro Printers

| Part | Qty | Notes |
|---|---:|---|
| `2040 × 420 mm` V-slot extrusions | 12 | Uprights (2 per printer × 6 printers) |
| `2020 × 345 mm` V-slot extrusion | 1 | X-gantry beam |
| `42-34` stepper motors | 5 | X, dual-Z depth, single hoist Y, claw E |
| Stock `12864` ST7920 LCD + knob + ribbon | 1 | Plugs straight into EZBoard V2 `EXP1` (`\$0`!) |
| V-slot wheels (with `625RS` bearings) | 9 | Reuse or grab fresh [TH3D Delrin wheels](https://th3dstudio.com/shop/) |
| GT2 20T pulleys | 3 | Printable spare included (`gt2-20t-pulley.stl`) |
| T8x8 lead screw, brass nut, 5→8 mm coupler | 1 set | Cut lead screw to `54 mm` and deburr |
| Endstop microswitches | 4 | X, Y, Z, plus chute paddle switch (wires to ESP32 `GPIO27`) |
| Ender 3 **Pro** 24 V slim PSU | 1 | Keep factory cover, AC inlet & switch fitted |
| `M5x45` frame screws | 16 | Upright bolts |

### From [**TH3D Studio**](https://th3dstudio.com/shop/)

| Part | Qty | Approx. Cost |
|---|---:|---:|
| [**TH3D EZBoard V2**](https://th3dstudio.com/product/ezboard-v2/) | 1 | `\$109.99` |
| [**F695-2RS Bearings** (`5×13×4 mm`)](https://th3dstudio.com/product/f695-2rs-bearings-5x13x4mm-ball-bearing-f695-double-rubber-sealed-shielded/) | 7 | `\$20.93` |
| [**M3/M4/M5 T-Nut Assortment**](https://th3dstudio.com/product/3d-printer-m3-m4-m5-t-nut-300-piece-assortment/) | 1 | `\$10.99` |
| [**6 mm Tough Belt GT2** (per meter)](https://th3dstudio.com/product/tough-belt-rubber-fiber-reinforced-2gt-belt/) | 4 | `\$9.96` |
| **Filament (PETG recommended for structural parts)** | 3 kg | `~\$60.00` |
| *Optional:* **EZNeo 220 RGB LED Kit** (`PA8` plug-in!) | 1 | *optional* |

### Additional Hardware (Fixes Original BOM Gaps!)

- **3× `406 × 406 × 3 mm` plain cast acrylic/polycarbonate sheets** *(+ optional 4th rear panel!)* — Do **not** use K1 Max replacement lids, which have pre-drilled handle holes and chamfered corners.
- **`ESP32-WROOM-32` DevKit** (30- or 38-pin) + 4-wire Dupont/JST cable for Header `N`.
- **`M5x25` screws + precision bearing spacers/shims + nyloc nuts** (9 sets) — *replaces `M5x16`, which is `0.5 mm` too short to reach the nut pocket!*
- **Stepper & endstop extension harness (~`1.5 m` per run)** + zip ties/braided sleeve (stock Ender 3 cables are too short for the gantry-to-bay path).
- **M3 hardware assortment** (`3× M3x25`, `6× M3x16`, `1× M3x20` prize-paddle pivot, `~40× M3x8–M3x12`).
- **Inline AC switch / reachable power strip** mounted *outside* the electronics bay for true E-stop reach.

---

## Flashing Firmware

### 1. TH3D EZBoard V2 (`STM32F405RGT6` OpenBLT)

```bash
cd firmware/ezboard-stm32
pio run
```

Copy `.pio/build/ezboard_v2/SDCARD/firmware.bin` onto a FAT32 MicroSD card, insert into the EZBoard V2, and power cycle. TH3D's OpenBLT bootloader flashes at offset `0x0800C000` automatically and renames the file to `FIRMWARE.CUR`.

> Includes a dedicated `12 MHz` HSE clock override (`PLLM = 6`) for accurate `168 MHz` SYSCLK, USB CDC, and `115200` baud Header `N` UART timing.

### 2. ESP32-WROOM-32 Wi-Fi Controller

```bash
cd firmware/esp32-wifi
pio run -t upload
```

On first boot (or if your Wi-Fi is unreachable), connect to **`NecroClaw-Setup`** (password: `th3dstudio`), browse to `http://192.168.4.1`, enter your Wi-Fi credentials, and check USB Serial for your auto-generated **`X-API-Key`**. Once connected, visit:
- **`http://necroclaw.local/`** — Operator Control Deck
- **`http://necroclaw.local/overlay`** — Transparent Streamlabs OBS Browser Source

---

## Documentation & Folder Map

| Path | Contents |
|---|---|
| [`docs/BUILD.md`](docs/BUILD.md) | Step-by-step mechanical, electrical, `EXP1`, Header `N`, and print list guide |
| [`docs/STREAMLABS_API.md`](docs/STREAMLABS_API.md) | REST + WebSocket v1 JSON spec & `/overlay` guide for Streamlabs OBS |
| [`firmware/ezboard-stm32/`](firmware/ezboard-stm32) | Custom STM32F405 firmware (TMC2209, `12864` HUD, chiptunes, EZNeo RGB) |
| [`firmware/esp32-wifi/`](firmware/esp32-wifi) | Hardened ESP32 Wi-Fi appliance (`GPIO27` ISR, AP portal, Web UI, API) |
| [`software/`](software) | Full 3D WebGL2/Three.js + `12864` LCD desktop simulator, STL manifest pipeline, CLI client, and test suite |
| [`stl/`](stl) | **34 repaired, watertight, flat-oriented STLs** (ready to slice!) |
| [`cad/`](cad) | Fusion 360 `.f3d` + `.step`, [`fusion_fixes.py`](cad/fusion_fixes.py), and [`CAD_FIXES.md`](cad/CAD_FIXES.md) |
| [`tools/repair_stls.py`](tools/repair_stls.py) | Deterministic Python STL repair & accessory generator |

---

## Safety

- **AC Mains Voltage:** Keep the Ender 3 Pro PSU cover, AC inlet, and selector (`115/230V`) properly fitted. Bond the aluminum frame to earth ground.
- **Claw Drop Hazard:** Permanent hoist torque keeps the claw suspended while powered — **support the claw by hand** before flipping power off or sending `DISARM`.
- **Keep Hands Clear & Reachable E-Stop:** Mount a reachable AC kill switch outside the enclosure.

---

*Built for **TH3D Studio** — bringing dead 3D printers back from the grave for livestream chaos.*  
*Attribution: Frame concept and initial STEP assembly derived from `JFullerFPV/ClaudeMachine`.*
