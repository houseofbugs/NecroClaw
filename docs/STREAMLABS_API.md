# NecroClaw Streamlabs OBS Integration API (`v1`)

The ESP32 appliance (`ESP32-WROOM-32` or `ESP32-S3-DevKitC-1 N16R8` at `http://necroclaw.local` or `http://<device-ip>`) and the desktop simulator (`http://127.0.0.1:8080`) share the **exact same REST JSON API**, letting you build and test your Streamlabs OBS plugin before powering up real hardware.

## Authentication
- `GET /api/v1/status`, `GET /api/v1/winners`, `GET /`, and `GET /overlay` are read-only / public.
- All `POST` control routes require the device API key (printed on ESP32 USB Serial on first boot) sent via either header:
  - `X-API-Key: <your-key>`
  - `Authorization: Bearer <your-key>`

## Streamlabs OBS Browser-Source Overlay
Add a **Browser Source** pointing to:
```
http://necroclaw.local/overlay
```
Recommended canvas size: `1920 × 1080` (background is fully transparent). Automatically renders the live active player banner, countdown bar, queue count, machine mode, and animated **`WINNER!`** popup.

## REST Endpoints

### `GET /api/v1/status`
```json
{
  "ok": true,
  "name": "NecroClaw",
  "brand": "TH3D Studio",
  "mode": "PLAY",
  "player": "viewer_one",
  "time_left": 38,
  "turn_seconds": 45,
  "queue": ["bob", "charlie"],
  "wins": 4,
  "plays": 19,
  "stm32_online": true,
  "x": 180.0,
  "d": 165.0,
  "y": 0.0,
  "e": 0.0,
  "homed": true,
  "busy": false,
  "can_drop": true,
  "phase": "IDLE",
  "grip_ma": 450,
  "drop_mm": 216.0,
  "step_mm": 20.0,
  "muted": false,
  "arcade_hold": false,
  "stick_policy": "queue_respect",
  "usb_stick": {
    "connected": true,
    "name": "Thrustmaster T.16000M",
    "x": 0.00,
    "y": 0.00,
    "speed_pct": 100,
    "trigger": false,
    "policy": "queue_respect"
  }
}
```

#### `usb_stick` Telemetry Fields
| Field | Type | Description |
|---|---|---|
| `connected` | `bool` | `true` when a USB HID joystick (e.g. Thrustmaster T.16000M `044F:B10A`) is enumerated on ESP32-S3 USB-OTG |
| `name` | `string` | USB Product string (`"Thrustmaster T.16000M"`, generic HID label, or `"None"`) |
| `x`, `y` | `float` | Shaped axis values in `[-1.0, +1.0]` (6% deadzone, 1.25 expo; `y` inverted so forward = `+D`; POV hat micro-nudge) |
| `speed_pct` | `int` | Live speed trim `40..100` mapped from T.16000M throttle slider (Byte 8) of `180 mm/s` max |
| `trigger` | `bool` | `true` while Trigger (Btn 1) is held |
| `policy` | `string` | Walk-up arbitration policy: `"queue_respect"` (default, queues `"arcade_stick"` next in line during viewer turns) or `"operator_override"` (preempts viewer immediately) |

### Queue Management
| Method & Path | Body | Response |
|---|---|---|
| `POST /api/v1/queue/join` | `{"user": "viewer_one"}` | `{"ok": true, "position": 1}` (`409` if duplicate/full) |
| `POST /api/v1/queue/leave` | `{"user": "viewer_one"}` | `{"ok": true}` |
| `POST /api/v1/queue/clear` | `{}` | `{"ok": true}` |

### Gameplay Control
| Method & Path | Body | Notes |
|---|---|---|
| `POST /api/v1/move` | `{"user": "viewer_one", "dir": "left\|right\|forward\|back"}` | Enforces active player + turn deadline! |
| `POST /api/v1/drop` | `{"user": "viewer_one"}` | Enforces chute keepout (`X<160 & D<140`) & front guard (`D>=10`) |
| `POST /api/v1/home` | `{}` | Homes `Y` (up) first, then `X`, then `Z` |
| `POST /api/v1/estop` | `{}` | Freezes all axes immediately while keeping hoist `Y` energized! |

### Tuning & Wi-Fi
| Method & Path | Body | Notes |
|---|---|---|
| `POST /api/v1/config` | `{"drop_mm":216,"grip_ma":450,"step_mm":20,"turn_seconds":45,"muted":false,"arcade_hold":false,"stick_policy":"queue_respect"}` | Persists to NVS & syncs live to EZBoard V2 (`CFG ... ARCADE=<0\|1>`) |
| `POST /api/v1/wifi` | `{"ssid":"...","password":"..."}` | Saves Wi-Fi credentials to NVS and reboots |
| `GET /api/v1/winners` | — | Downloads formula-safe `winners.csv` |

## WebSocket Events (`ws://necroclaw.local:81`)
Real-time JSON broadcasts emitted by the ESP32 on every state change (every event includes the live `usb_stick` telemetry object):
```json
{"event":"win","mode":"WIN","player":"viewer_one","queue":2,"time_left":0,"wins":5,"plays":20,"usb_stick":{"connected":true,"name":"Thrustmaster T.16000M","x":0.00,"y":0.00,"speed_pct":100,"trigger":false,"policy":"queue_respect"}}
```
Event names: `queue_join`, `queue_leave`, `queue_clear`, `turn_start`, `move`, `drop`, `release`, `win`, `miss`, `home`, `estop`, `usb_stick`, `usb_stick_connect`, `usb_stick_disconnect`, `config`, `mute_toggle`.

## EZBoard V2 STM32 Serial Protocol Additions (Header N / USB CDC)
- `VEL <vx_mm_s> <vd_mm_s>`: Continuous joystick velocity streaming (`±180 mm/s` clamped, `320 mm/s²` trapezoidal accel ramp, soft-clamped inside `[0..246] × [0..255] mm`, blocked if `!homed`, `Y > 2.0 mm`, or `drop_phase != IDLE`). Protected by a **350 ms hardware deadman watchdog** that smoothly brakes X and D to `0 mm/s` if 50 Hz UART frames stop.
- `CFG ARCADE=<0|1>`: Enables (`1`) or disables (`0`) two-stage arcade hold drop (full `grip_ma` grab, stepped down to lighter arcade hold current during hoist lift/carry).
