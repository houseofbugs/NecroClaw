# NecroClaw Streamlabs OBS Integration API (`v1`)

The ESP32-WROOM-32 appliance (`http://necroclaw.local` or `http://<device-ip>`) and the desktop simulator (`http://127.0.0.1:8080`) share the **exact same REST JSON API**, letting you build and test your Streamlabs OBS plugin before powering up real hardware.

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
  "drop_mm": 180.0,
  "step_mm": 20.0,
  "muted": false
}
```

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
| `POST /api/v1/config` | `{"drop_mm":180,"grip_ma":450,"step_mm":20,"turn_seconds":45,"muted":false}` | Persists to NVS & syncs live to EZBoard V2 |
| `POST /api/v1/wifi` | `{"ssid":"...","password":"..."}` | Saves Wi-Fi credentials to NVS and reboots |
| `GET /api/v1/winners` | — | Downloads formula-safe `winners.csv` |

## WebSocket Events (`ws://necroclaw.local:81`)
Real-time JSON broadcasts emitted by the ESP32 on every state change:
```json
{"event":"win","mode":"WIN","player":"viewer_one","queue":2,"time_left":0,"wins":5,"plays":20}
```
Event names: `queue_join`, `queue_leave`, `queue_clear`, `turn_start`, `move`, `drop`, `release`, `win`, `miss`, `home`, `estop`.
