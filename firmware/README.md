# NecroClaw Firmware

This directory contains **both** custom PlatformIO firmware projects replacing the original raw Marlin config snippet:

- **[`ezboard-stm32/`](ezboard-stm32)** — Custom **TH3D EZBoard V2 (`STM32F405RGT6`)** arcade motion & display firmware:
  - Builds `.pio/build/ezboard_v2/SDCARD/firmware.bin` (OpenBLT S-Record at offset `0x0800C000`).
  - `12 MHz` HSE clock override (`src/clock_12mhz.c`, `PLLM = 6`).
  - Permanent hoist holding torque (eliminates the 120s Marlin claw drop).
  - TMC2209 single-wire UART (`PC10`/`PC11`) + StallGuard claw grip (`PB10`).
  - Stock Ender 3 `12864` ST7920 graphic LCD + rotary knob service menu + piezo chiptunes (`EXP1`).
  - Optional TH3D EZNeo 15-LED RGB bar (`PA8`).
- **[`esp32-wifi/`](esp32-wifi)** — Hardened **ESP32-WROOM-32** Wi-Fi controller appliance:
  - Connects via 4-wire cable to EZBoard V2 **Header `N`** (`5V / GND / TX->GPIO16 / RX->GPIO17`).
  - Direct **`GPIO27` hardware interrupt** prize chute win latch (zero `M400` blind window!).
  - NVS Wi-Fi setup portal (`NecroClaw-Setup`), `necroclaw.local`, constant-time `X-API-Key` auth, REST + WebSocket v1 API, Operator Web Deck (`/`), and Streamlabs OBS Browser Source (`/overlay`).

See [`../docs/BUILD.md`](../docs/BUILD.md) for wiring and flashing instructions.
