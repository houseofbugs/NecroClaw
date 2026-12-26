# NecroClaw — by TH3D Studio

> **Six Dead Enders. One Undead Arcade.**  
> An open-source, Wi-Fi-controlled livestream claw machine resurrected from retired Ender 3 / Ender 3 Pro printers — powered by a **TH3D EZBoard V2**, custom **STM32F405 OpenBLT arcade firmware**, a **salvaged Ender 3 `12864` LCD**, a **hardened ESP32 / ESP32-S3 USB-OTG flight-stick appliance** built for Streamlabs OBS, and a **native Windows `NecroClaw.exe` RTX 3D digital twin** backed by a **compiled Rust `240 Hz` physics DLL**.

![NecroClaw Native Windows RTX 3D Digital Twin — Rounded STLs, +15% 75-Toy Pit & 111–240 FPS RTX](images/hero.png)

> **Status: Hardware-Ready Design, Dual-MCU Firmwares (incl. ESP32-S3 T.16000M USB Host) & Native Windows `NecroClaw.exe` App.**  
> All **34 machine STLs** are B-Rep rounded (Voron/Prusa radial fillets + `0.4 mm × 45°` bed chamfers, `87.5%` sharp outer edges eliminated), watertight, and oriented flat on `Z = 0.0` (`53` instances synced to `cad/claw-machine.step`), plus **10 printable +15% larger toy STLs** in [`stl/toys/`](stl/toys/). All **3 PlatformIO firmwares** (`ezboard_v2`, `esp32dev`, `esp32s3_n16r8`), the **Rust `240 Hz` physics DLL** (`0.923 ms/step` with 75 larger toys), and the **`.NET 9` WebView2 `NecroClaw.exe`** desktop app compile cleanly with **0 warnings**. Passes **11/11 automated verification suites**.

---

## Visual Showcase (Captured Live on RTX 4090)

| Gantry Gates GT2 Belts, Spool Grooves & `0.20 mm` FDM | Unobstructed Claw Plunged in 75-Toy Pile |
| :---: | :---: |
| ![Aligned Gates GT2 Copper Teeth, Rounded Outrigger/Carriage & 2K Pegboard](images/gantry-gt2-fdm.png)<br/>*`cam=6` (`240 FPS`) — B-Rep rounded carriage/outrigger, anti-chafe spool flanges, `GATES GT2 • 6MM` markings, recessed drum sleeves & 2K pegboard* | ![Rounded Claw Gripping +15% Larger Plush Octopus, Loot Boxes & T8x2 Screw](images/claw-t8x2-drivetrain.png)<br/>*`cam=2` (`240 FPS`) — Rounded 3-finger scoop, live `GRIP..` LCD, greased `T8x2` screw, unblown NEMA-17 caps & batched +15% toys* |

| Glare-Free Stock Ender 3 `12864` Steel LCD Bracket | Earlier Workshop Attract View |
| :---: | :---: |
| ![Glare-Free Stock Ender 3 Brake-Bent Steel 12864 LCD Bracket & Rotary Knob](images/ender3-12864-lcd.png)<br/>*`cam=3` — Glare-free brake-bent black steel mount, live `128×64` ST7920 `CanvasTexture`, silver bezel, `EXP1` ribbon & 2K ESD mat* | ![NecroClaw Real Workbench Workshop Environment](images/workbench-attract.png)<br/>*`cam=1` — Grounded maple butcher-block workbench, ESD soldering mat, pegboard tools, wound filament spools, calipers & PMMA acrylic* |

| BVH GPU Path-Traced Mode (`40–96 SPP`, 3 Bounces) |
| :---: |
| ![NecroClaw WebGL2 BVH GPU Path Tracer 40 SPP](images/rtx-pathtraced-48spp.png)<br/>*`PATH TRACE (T)` — `three-gpu-pathtracer` + `three-mesh-bvh` progressive ray-tracing (`workshopPanoHdr` `FloatType` IBL, refractive acrylic & gachapon domes)* |

| B-Rep Rounded Machine STLs (`34` Parts, `-87.5%` Sharp Edges) | Printable `+15%` Arcade Toy STLs (All `10` Meshes) |
| :---: | :---: |
| ![B-Rep Rounded Machine STLs — 8 Representative Parts](images/stl-rounded-parts.png)<br/>*Voron/Prusa radial fillets (`0.9–2.4 mm`), `0.40 mm × 45°` support-free bed chamfers, `23/34` at `0` sharp edges, synced to `cad/claw-machine.step`* | ![Printable +15% Arcade Toy STLs — Complete 10-Part Set](images/stl-printable-toys.png)<br/>*`10/10` watertight single-shell STLs (`R = 16.1–23.6 mm`), `minZ = 0.00 mm`, hollow snap-fit Gachapon shells & `GET /api/v1/toy_stl/<name>`* |

---

## Why NecroClaw?

Born from the salvage-frame spirit of `ClaudeMachine` and engineered end-to-end as a **TH3D Studio** open-source arcade showcase, NecroClaw turns retired 3D printers into a legit livestream claw cabinet:

- **Zero Marlin printer bloat:** Custom timer-driven `STM32F405` firmware running directly on the **TH3D EZBoard V2** via OpenBLT MicroSD flashing (`firmware.bin`). Permanent hoist holding torque so the claw **never** free-falls mid-stream.
- **Zombie-arcade `12864` HUD (`$0` salvaged!):** Plug your dead Ender 3's stock `12864` ST7920 graphic LCD straight into `EXP1` for animated swinging-claw attract mode, live player radar + countdown bar, pixel-art win/miss alerts, piezo chiptunes, and a rotary-knob service menu (including live **`GRIP: ARCADE` / `GRIP: HONEST`** toggle).
- **Wi-Fi Stream Appliance on ESP32:** Powered over a single 4-wire cable from the EZBoard V2's **Header `N` serial port** (`5V / GND / TX / RX`). Includes NVS captive-AP setup (`NecroClaw-Setup`), `http://necroclaw.local`, constant-time `X-API-Key` auth, WebSocket + REST JSON API for your **Streamlabs OBS plugin**, and a ready-to-drop transparent Browser Source at **`/overlay`**.
- **Zero-blind-window win detection:** Prize chute microswitch wires straight to **ESP32 `GPIO27`** (`IRAM_ATTR` hardware interrupt with atomic debounce) and arms *before* the claw opens — catching sub-second drops reliably.
- **Real 240 Hz Arcade Physics (Zero Teleporting):**
  - `220 mm` hoist payout (`216 mm` default drop) with **decoupled `claw_y` and flexible hoist-belt slack** (`belt_slack = max(0, y - claw_y)`), bare-deck touchdown at `Z = 64.0 mm` with zero clipping, and `±18°` asymmetric pile tilt.
  - **5 slender STL-accurate capsules per finger** matched to `claw-finger.stl` + **compound multi-sphere 3D colliders** across all 6 hero prize shapes (`gachapon`, `chrome_skull`, `silk_spool`, `zombie_duck`, `mystery_cube`, `trophy`) in a pre-settled 16-prize heap.
  - **Classic Arcade Two-Stage Current Drop:** Stage 1 **`PEAK`** (`1.18× grip_ma`) pinches until StallGuard stalls; Stage 2 **`HOLD`** steps down to `0.58× grip_ma` in `ARCADE` mode (or stays `1.0×` in `HONEST` mode) once lifted `> 18 mm`, with deterministic `T8x2` micro-backdrive slip on sloppy 2-finger grabs while centered 3-finger scoops carry and win.
- **4-Mode High-FPS Graphics Pipeline & Hyper-Realistic Procedural PBR:**
  - **`RTX: BALANCED (R)` (`"realtime"`, Default)**: `111–121 FPS` Hero / **`240 FPS`** macros on RTX 4090 — refractive `IOR 1.49` PMMA cabinet acrylic (`transmissionResolutionScale = 0.5`), 4K Nano Banana workshop reflections, light 4-sample `GTAOPass`, GLSL3 NaN sanitizer, tuned `UnrealBloomPass` (`1.48` threshold so chrome motor caps stay sharp), `SMAAPass`, on-demand `2048×2048` shadows, `42°` creased normals on rounded STLs, and batched hero toy meshes (`2–5` meshes/toy).
  - **`RTX: LITE (R)` (`?mode=lite`)**: Skips `GTAOPass` & `transmissionRenderTarget` via fast clearcoat glass translucency (**`240 FPS`**).
  - **`RTX: OFF • TURBO (R)` (`?mode=fast`)**: Direct single-pass hardware MSAA (**`240 FPS`**).
  - **`PATH TRACE (T)` (`?mode=pathtrace` / `AUTO-PT`)**: Toned-down `three-gpu-pathtracer` + `three-mesh-bvh` 3-bounce GPU path tracer (`renderScale = 0.65`, `dynamicLowRes`, `96 SPP` auto-sleep convergence, `FloatType` `workshopPanoHdr` IBL).
  - **5-Voice Salvaged Ender 3 Stepper & GT2 Belt WebAudio Synthesizer (`StepperMotionAudio`):** Real-time zero-allocation X / dual-D chorus / hoist Y / `T8x2` leadscrew E stepper singing + filtered GT2/V-wheel rolling texture (fades cleanly on mute/idle).
- **Ultra-Responsive VSync + Native Flight Stick Control:** `120 Hz` backend with `1 ms` Windows timer precision, **`1.5 ms` `TCP_NODELAY` HTTP/1.1 keep-alive API**, sub-frame dead-reckoned interpolation, zero-allocation coiled motor cable, and native **`winmm` VKB flight stick** (`VID 0x231D`) HOSAS support alongside continuous held-key `WASD`/Arrows.

---

## At a Glance

| Spec | Value |
|---|---|
| Footprint | `420 × 460 mm` (`~450 mm` wide including motors) |
| Height | `595 mm` |
| Claw Travel | `246 mm` X · `255 mm` Depth · **`220 mm` Hoist drop** (`216 mm` default, flexible belt slack) |
| Safe Keepouts | Chute `X < 160 mm & D < 140 mm` · Front window `D >= 10 mm` |
| Claw Mechanism | 3 linked fingers (`8.8 mm` grip stroke), `T8x2` single-start screw in 3D twin (`2.0 mm` lead, `~4.4` revs) / `T8x8` hardware configurable, TMC2209 StallGuard (`PB10`), `ARCADE` two-stage hold drop |
| Motion System | 5 Ender 3 `42-34` steppers on 4 onboard TMC2209 drivers (`68 mm/s` lower · `58 mm/s` lift in sim) |
| Mainboard | [**TH3D EZBoard V2**](https://th3dstudio.com/product/ezboard-v2/) (`STM32F405RGT6`, custom OpenBLT firmware) |
| Wi-Fi Controller | Standard `ESP32-WROOM-32` DevKit (powered via Header `N`; *`ESP32-S3` USB-OTG T.16000M support planned*) |
| Display & Audio | Salvaged stock Ender 3 `12864` ST7920 LCD + rotary knob + piezo (`EXP1`) |
| Cabinet Lighting | Optional [**TH3D EZNeo 220 RGB Kit**](https://th3dstudio.com/shop/) on `PA8` |
| New Parts Total | **~`$235–$270`** (before tax/shipping, depending on acrylic/filament) |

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

## Quick Start — Native Windows App (`NecroClaw.exe`)

Double-click **`NecroClaw.bat`** (or run `app\NecroClawDesktop\bin\Release\net9.0-windows\NecroClaw.exe`) — launches a standalone dark-themed `.NET 9` + WebView2 D3D11 window (`1600×960`, **`F11` / `Alt+Enter`** borderless fullscreen, zero browser UI) with a Win32 Job Object that auto-starts and cleanly exits the `120 Hz` Rust-accelerated backend!

```bash
NecroClaw.bat                                     # Launch native NecroClaw.exe (builds if missing)
python software/necroclaw_sim.py                  # Also launches NecroClaw.exe by default
python software/necroclaw_sim.py --browser        # Optional Edge/Chrome --app= fallback
python software/necroclaw_sim.py --headless       # Headless 120 Hz physics + REST API server only
python software/necroclaw_sim.py --self-test      # Smoke-test STEP manifest, STLs, sim_state & v1 API
```

> Desktop graphics quality tuned for locked high FPS: **native HiDPI (`DPR ≤ 1.5`)**, **on-demand `2048×2048` soft shadows**, **`16×` anisotropic filtering**, **19 seamless `2048×2048` 2K Nano Banana PBR textures + `4096×2048` `4800K` workshop HDRI**, **75-toy `+15%` 3-layer wall-to-wall arcade pit** (`0.923 ms/step` Rust `240 Hz` DLL), and **3-bounce BVH GPU Path-Tracing (`renderScale = 0.65`, `96 SPP` cap)**.

### Simulator Controls
- **VKB (`VID 0x231D`) & Thrustmaster T.16000M FCS (`VID 0x044F`) Flight Sticks** — Smooth proportional analog gantry motion (`6%` deadzone, `1.25` expo, `180 mm/s`); **Main Trigger (Stage 1)** starts a new game when idle and drops the claw while playing; **T.16000M throttle slider** trims speed `40%–100%`; **Btn 2** holds `50%` sniper precision *(3Dconnexion `0xBEEF` ignored automatically)*
- **Hold `WASD` / `Arrow keys`** *(or hold HUD D-pad buttons)* — Smooth continuous analog velocity jog (`170 mm/s`, auto-starts PLAY)
- **`Space`** — Drop claw (or start game when idle)
- **`Q` / `E`** *(or drag / scroll HUD rotary knob)* — Turn `12864` rotary encoder CCW / CW
- **`Enter`** *(or click knob)* — Click knob (open Service Menu, toggle **`GRIP: ARCADE` / `GRIP: HONEST`**, adjust grip mA / drop mm / mute)
- **`P`** — Manually trigger prize chute microswitch (`ESP32 GPIO27` + 3D paddle swing)
- **`R`** — Cycle 3-tier quality: **`RTX: BALANCED` → `RTX: LITE` → `RTX: OFF • TURBO`** (live **`FPS • ms`** badge)
- **`T` / `AUTO-PT`** — Toggle **WebGL2 BVH GPU Path-Tracer** or automatic idle convergence
- **`G`** — Switch HDRI + physical world (**`GARAGE`** maple workbench ↔ **`STUDIO`** dark carbon cyclorama)
- **`C`** — Toggle refractive PMMA acrylic panels (**`GLASS: ON`** ↔ **`CUTAWAY`**)
- **`📷 SNAP`** — 1-click full-resolution PNG screenshot
- **`1`–`7` / `0`** — Cameras: **`1`** Hero 3/4 · **`2`** Claw / `T8x2` Macro · **`3`** Stock Ender 3 `12864` LCD · **`4`** Top-Down Pit · **`5`** Electronics Bay · **`6`** Gantry / Gates GT2 Macro · **`7`** Claw-Cam POV · **`0`** Reset Hero

### CLI & Automated Test Suite

```bash
python software/necroclaw_cli.py --url http://127.0.0.1:8088 status
python software/necroclaw_cli.py --url http://127.0.0.1:8088 join viewer_one
python software/necroclaw_cli.py --url http://127.0.0.1:8088 move right --user viewer_one
python software/necroclaw_cli.py --url http://127.0.0.1:8088 drop --user viewer_one

python software/test_necroclaw.py   # Runs all 11 automated verification suites!
```

---

## What's in the Repo

### `firmware/ezboard-stm32/` — TH3D EZBoard V2 (`STM32F405RGT6` OpenBLT)
- `platformio.ini`, `ldscript_openblt.ld`, `scripts/openblt_srec.py` — OpenBLT `0x0800C000` SD-card build pipeline producing `SDCARD/firmware.bin`.
- `src/clock_12mhz.c` — `12 MHz` HSE clock override (`PLLM = 6`) for accurate `168 MHz` SYSCLK, USB CDC & `115200` baud UART timing.
- `include/ezboard_pins.h` — Verified pin map for TMC2209 drivers, `Header N` (`PA9`/`PA10`), `EXP1` ST7920 LCD, `PA8` EZNeo RGB, `PC0` backup runout switch & `220 mm` / `8.8 mm` travel bounds.
- `include/tmc2209_uart.h`, `src/tmc2209_uart.cpp` — Single-wire UART driver config, current control & StallGuard tuning.
- `include/motion_engine.h`, `src/motion_engine.cpp` — Real-time timer step engine, permanent hoist hold torque, chute keepout interlocks & drop state machine.
- `include/arcade_ui.h`, `src/arcade_ui.cpp`, `include/necroclaw_bitmaps.h` — Stock Ender 3 `128×64` ST7920 HUD, rotary encoder menu, piezo chiptunes & EZNeo lighting effects.
- `src/main.cpp` — `Header N` + USB CDC command dispatcher (`PING`, `STATUS`, `HOME`, `GOTO`, `STEP`, `DROP`, `HOIST`, `CLAW`, `CFG`, `HUD`, `ESTOP`, `DISARM`).

### `firmware/esp32-wifi/` — Hardened `ESP32-WROOM-32` Wi-Fi Appliance
- `platformio.ini`, `include/config.h`, `include/secrets.example.h` — `espressif32 @ 6.9.0` build config & NVS/compile-time secrets template.
- `src/main.cpp` — `GPIO27` `IRAM_ATTR` falling-edge win ISR (atomic `25 ms` debounce), non-blocking Wi-Fi STA backoff + `NecroClaw-Setup` SoftAP portal, constant-time `X-API-Key` / Bearer auth, REST + WebSocket `:81` server.
- `include/stm32_link.h`, `src/stm32_link.cpp` — Async `115200` baud `Serial2` link (`GPIO16`/`GPIO17`) to EZBoard `Header N`.
- `include/game_engine.h`, `src/game_engine.cpp` — Bounded 32-player FIFO queue, strict turn isolation, CSV formula-injection neutralization & win-latch arming before jaw release.
- `include/web_ui.h` — Static PROGMEM `/` operator control deck & transparent `/overlay` Streamlabs OBS Browser Source.

### `software/` — Desktop Simulator, Physics Engine, STEP Pipeline & Tests
- `necroclaw_sim.py` — `120 Hz` (`timeBeginPeriod(1)`) sim thread, Edge/Chrome `--app=` launcher, `--headless`, `--self-test`, `--tk` legacy fallback.
- `necroclaw_machine.py` — Pure-Python dual-MCU emulator, `TCP_NODELAY` HTTP/1.1 keep-alive server (`~1.5 ms` RTT), cached ST7920 `128×64` framebuffer, native Windows `winmm` VKB poller, `240 Hz` rigid-body 5-capsule/finger claw physics, compound multi-sphere colliders, decoupled `claw_y` belt slack, two-stage `ARCADE`/`HONEST` hold drop & `T8x2` micro-backdrive.
- `sim3d_assets.py` — `v2.0` STEP-verified manifest serving all 34 STLs / 53 instances, 24-rotation `SO(3)` transforms, exact 4-bar linkage pins & `hardware_kinematics` tables.
- `necroclaw_cli.py` — Command-line client for testing the simulator or live `http://necroclaw.local`.
- `test_necroclaw.py` — **11 automated verification suites**: STL manifoldness/Z=0, keepout geometry, sub-second win latch during release, queue security & CSV sanitization, all 7 LCD modes & rotary menu, HTTP auth, `/sim3d` streaming & traversal guards, STEP registration/kinematics + `< 5 ms` keep-alive + `jog_vel`, VKB trigger/analog lifecycle, 240 Hz claw contact/pile/graze miss, and deep plunge (`>= 198 mm`) / belt slack / `T8x2` / compound prizes / arcade mid-air slip + LCD `GRIP MODE`.

### `software/web3d/` — Dual-Mode RTX & Path-Traced 3D Frontend
- `sim3d.html` — Full-viewport importmap (`three@0.165.0`, `three-mesh-bvh@0.7.8`, `three-gpu-pathtracer@0.0.23`), collapsible left HUD dock, live telemetry chips & top-right RTX/VKB controls.
- `scene3d.js` — Scene assembly, print-bed triplanar `0.20 mm` FDM UVs, stock Ender 3 brake-bent steel `12864` LCD bracket + live `CanvasTexture`, closed-form 4-bar linkage solver, decoupled `claw_y` / `belt_slack` VSync dead-reckoned interpolation & camera presets `1–7`/`0`.
- `rtx_pipeline.js` — 4-mode renderer (`fast` single-pass MSAA, `lite` clearcoat translucency, `realtime` `HalfFloat` `EffectComposer` w/ 4-sample `GTAOPass`, GLSL3 NaN sanitizer, tuned `UnrealBloomPass` at `1.48` threshold, `SMAAPass`, `OutputPass`, `SSRPass` removed for zero stutter, and `pathtrace` 3-bounce BVH progressive tracer capped at `96 SPP`).
- `hardware_twin.js` — Grooved `2040`/`2020` V-slot extrusions, 9 rolling POM V-wheels, 7 spinning `F695-2RS` bearings, 5 NEMA-17 steppers, `T8x2` greased single-start helical leadscrew + high-contrast plum coupler + brass nut, `1024×256` Gates-spec scrolling GT2 belt loops, zero-allocation slack-bowed hoist ribbons & shrinking spool drum sleeves, zero-allocation coiled motor cable & 6 hero showcase prizes.
- `materials_env.js` — Procedural PBR micro-textures (`buildFdmTextures`, `buildBrushedAluTextures`, `buildGt2BeltTextures`, `buildEsdMatTextures`, `buildPcbTexture`, wood/cinderblock/pegboard/concrete maps), `IOR 1.49` PMMA acrylic, `RTX OFF` transmissive toggle & dual HDRI worlds (`GARAGE` / `STUDIO`).
- `hud_audio.js` — Non-additive `~60 Hz` polling, `boot_id` auto-reload, ST7920 `128×64` decoder, WebAudio piezo chiptunes, continuous held-key `jog_vel`, Web Gamepad fallback & live `PK`/`HLD`/`+slack` telemetry.

### `stl/` (34 Watertight, Flat-Oriented Printable STLs)
- **Frame & Panels:** `foot.stl` (×4), `base-bracket.stl` (×4), `window-clip-lower.stl` (×4), `window-clip-upper.stl` (×4), `front-window-clip.stl` (×2), `front-fascia-left.stl`, `front-fascia-right.stl`
- **Deck & Chute:** `deck-front-left.stl`, `deck-front-right.stl`, `deck-rear-left.stl`, `deck-rear-right.stl`, `deck-pillars.stl`, `prize-chute.stl`, `prize-paddle.stl`, `paddle-cam.stl`
- **Gantry & Hoist:** `front-corner-idler-left.stl`, `front-corner-idler-right.stl`, `rear-corner-motor-left.stl`, `rear-corner-motor-right.stl`, `trolley-left.stl`, `trolley-right.stl`, `gt2-20t-pulley.stl` (×3), `carriage.stl`, `carriage-belt-clamp.stl`, `hoist-outrigger.stl`, `hoist-spool.stl`
- **3-Finger Claw:** `claw-yoke.stl`, `claw-cage.stl`, `claw-nut-carrier.stl`, `claw-finger.stl` (×3), `claw-link.stl` (×3)
- **Electronics & LCD:** `board-tray.stl`, `esp32-holder.stl`, `lcd-12864-mount.stl`

### `stl/toys/` (10 Printable +15% Larger Arcade Toy STLs — [`stl/toys/README.md`](stl/toys/README.md))
Generated by `tools/build_toy_stls.py` (`manifold3d` + `trimesh`, 100% watertight, single-shell, `minZ = 0.0`, `0.4 mm` bottom elephant-foot chamfer, support-free) matching all 8 simulator toys at **`R = 16.1–23.6 mm` (`~32–47 mm` diameter, `+15%` larger)** and served via `GET /api/v1/toy_stl/<name>`:
- **Gachapon Capsules:** `toy-gachapon-capsule.stl` (1-piece), plus playable hollow snap-fit **`toy-gachapon-bottom.stl`** & **`toy-gachapon-top.stl`** (`2.0 mm` wall, `0.25 mm` radial snap clearance)
- **7 Character & TH3D Prizes:** `toy-chrome-skull.stl`, `toy-silk-spool.stl`, `toy-zombie-duck.stl`, `toy-mystery-cube.stl`, `toy-trophy.stl`, `toy-plush-octopus.stl`, `toy-maker-loot-box.stl`

### `cad/`, `tools/`, `docs/` & `images/`
- `cad/` — `claw-machine.f3d`, rounded `claw-machine.step` (`22.33 MB`, synced across all 32 `PRINT *` solids + 20 hardware groups), `fusion_fixes.py`, `CAD_FIXES.md`
- `tools/` — `round_printed_parts.py` (multi-core OpenCASCADE B-Rep outer-edge fillet/chamfer + XDE STEP sync), `build_toy_stls.py` (10 printable +15% toy STLs), `repair_stls.py`, `extract_step_truth.py`, `generate_2k_pbr.py`
- `docs/` — [`BUILD.md`](docs/BUILD.md) (mechanical/electrical build guide), [`STREAMLABS_API.md`](docs/STREAMLABS_API.md) (REST + WebSocket v1 JSON spec & `/overlay` guide)
- `images/` — Latest RTX 4090 showcase renders (`hero.png`, `gantry-gt2-fdm.png`, `claw-t8x2-drivetrain.png`, `ender3-12864-lcd.png`, `workbench-attract.png`, `rtx-pathtraced-48spp.png`) plus original CAD reference shots

---

## Hardware & Bill of Materials

### Salvaged from Retired Ender 3 / Ender 3 Pro Printers

| Part | Qty | Notes |
|---|---:|---|
| `2040 × 420 mm` V-slot extrusions | 12 | Uprights (2 per printer × 6 printers) |
| `2020 × 345 mm` V-slot extrusion | 1 | X-gantry beam |
| `42-34` stepper motors | 5 | X, dual-Z depth, single hoist Y, claw E |
| Stock `12864` ST7920 LCD + bracket + ribbon | 1 | Plugs straight into EZBoard V2 `EXP1` (`$0`!) |
| V-slot wheels (with `625RS` bearings) | 9 | Reuse or grab fresh [TH3D Delrin wheels](https://th3dstudio.com/shop/) |
| GT2 20T pulleys | 3 | Printable spare included (`gt2-20t-pulley.stl`) |
| T8x8 (or T8x2) lead screw, brass nut, 5→8 mm coupler | 1 set | Cut lead screw to `54 mm` and deburr |
| Endstop microswitches | 4 | X, Y, Z, plus chute paddle switch (wires to ESP32 `GPIO27`) |
| Ender 3 **Pro** 24 V slim PSU | 1 | Keep factory cover, AC inlet & switch fitted |
| `M5x45` frame screws | 16 | Upright bolts |

### From [**TH3D Studio**](https://th3dstudio.com/shop/)

| Part | Qty | Approx. Cost |
|---|---:|---|
| [**TH3D EZBoard V2**](https://th3dstudio.com/product/ezboard-v2/) | 1 | `$109.99` |
| [**F695-2RS Bearings** (`5×13×4 mm`)](https://th3dstudio.com/product/f695-2rs-bearings-5x13x4mm-ball-bearing-f695-double-rubber-sealed-shielded/) | 7 | `$20.93` |
| [**M3/M4/M5 T-Nut Assortment**](https://th3dstudio.com/product/3d-printer-m3-m4-m5-t-nut-300-piece-assortment/) | 1 | `$10.99` |
| [**6 mm Tough Belt GT2** (per meter)](https://th3dstudio.com/product/tough-belt-rubber-fiber-reinforced-2gt-belt/) | 4 | `$9.96` |
| **Filament (PETG recommended for structural parts)** | 3 kg | `~$60.00` |
| *Optional:* **EZNeo 220 RGB LED Kit** (`PA8` plug-in!) | 1 | *optional* |

### Additional Hardware (Fixes Original BOM Gaps!)

- **3× `406 × 406 × 3 mm` plain cast acrylic/polycarbonate sheets** *(+ optional 4th rear panel!)* — Do **not** use K1 Max replacement lids, which have pre-drilled handle holes and chamfered corners.
- **`ESP32-WROOM-32` DevKit** (30- or 38-pin) + 4-wire Dupont/JST cable for Header `N`. *(Optional upgrade for local walk-up flight stick play: dual-USB-C `ESP32-S3-DevKitC-1 N16R8` + USB-C to USB-A OTG adapter.)*
- **`M5x25` screws + precision bearing spacers/shims + nyloc nuts** (9 sets) — *replaces `M5x16`, which is `0.5 mm` too short to reach the nut pocket!*
- **Stepper & endstop extension harness (~`1.5 m` per run)** + zip ties/braided sleeve.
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

### 2. ESP32-WROOM-32 or ESP32-S3-DevKitC-1 `N16R8` (T.16000M USB Host!)

```bash
cd firmware/esp32-wifi
pio run -e esp32dev -t upload         # Classic ESP32-WROOM-32 (Header N + GPIO27 win switch)
pio run -e esp32s3_n16r8 -t upload    # Dual-USB-C ESP32-S3 N16R8 (native USB-OTG T.16000M + GPIO4 win switch)
```

> For `ESP32-S3 N16R8`, bridge the **`IN-OUT` / `USB-OTG`** solder jumper behind the top-left `USB` port, add a `470 µF` cap across `5V`/`GND`, plug the T.16000M via a USB-C → USB-A OTG adapter, and **always flash via the `COM` port** (see [`docs/BUILD.md`](docs/BUILD.md)).

On first boot (or if your Wi-Fi is unreachable), connect to **`NecroClaw-Setup`** (password: `th3dstudio`), browse to `http://192.168.4.1`, enter your Wi-Fi credentials, and check USB Serial for your auto-generated **`X-API-Key`**. Once connected, visit:
- **`http://necroclaw.local/`** — Operator Control Deck
- **`http://necroclaw.local/overlay`** — Transparent Streamlabs OBS Browser Source

---

## Safety

- **AC Mains Voltage:** Keep the Ender 3 Pro PSU cover, AC inlet, and selector (`115/230V`) properly fitted. Bond the aluminum frame to earth ground.
- **Claw Drop Hazard:** Permanent hoist torque keeps the claw suspended while powered — **support the claw by hand** before flipping power off or sending `DISARM`.
- **Keep Hands Clear & Reachable E-Stop:** Mount a reachable AC kill switch outside the enclosure.

---

*Built for **TH3D Studio** — bringing dead 3D printers back from the grave for livestream chaos.*  
*Attribution: Frame concept and initial STEP assembly derived from `JFullerFPV/ClaudeMachine`.*
