# ClaudeMachine

A desktop claw machine that a livestream audience controls from chat. Viewers steer the claw, the machine detects wins, and you mail out the prizes. The aluminum frame, motors, wheels and power supply come from retired Ender 3 and Ender 3 Pro printers.

![ClaudeMachine](images/hero.png)

> **Status: designed, not yet built.** The CAD has been checked for collisions through its full travel, and the chat controller passes its simulated tests. Nothing has run on real hardware yet. Build and test the claw first.

## At a glance

| | |
|---|---|
| Footprint | 420 x 460 mm (about 450 mm wide with the motors) |
| Height | 595 mm |
| Claw travel | 246 mm left/right, 255 mm front/back, 195 mm down |
| Claw | 3 linked fingers, motor and lead screw drive |
| Prizes | Soft, light, up to about 45 mm thick. Start under 100 g |
| Motion | 5 Ender 3 stepper motors on 4 drivers |
| Controller | TH3D EZBoard V2 over USB, driven by a Python script |
| Chat | Twitch, no login or token needed |
| New parts | About $290, before tax and shipping |

## How it works

```mermaid
flowchart LR
  V[Viewers in Twitch chat] -->|"!left !right !drop"| P[claw_controller.py on the streaming PC]
  P -->|G-code over USB| B[EZBoard V2]
  B --> M[Gantry, hoist and claw motors]
  S[Prize paddle switch] --> B
  B -->|win detected| P
  P --> W[winners.csv]
  C[Webcam] --> O[OBS] --> V
```

1. A viewer types `!play` and joins the line.
2. On their turn they get 45 seconds to steer with `!left`, `!right`, `!forward` and `!back`.
3. `!drop` (or running out of time) lowers the claw, closes it, lifts, carries to the chute and lets go.
4. A falling prize swings a paddle in the chute. That presses a switch, and the winner is added to `winners.csv`.

Collect mailing addresses by private message or a form. Never ask for them in chat.

## The claw

![Claw detail](images/claw-detail.png)

- **Driven both ways.** An Ender 3 motor turns a short piece of Ender 3 lead screw. The brass nut rides up to close the fingers and down to open them, so nothing depends on gravity or springs.
- **Even grip.** One nut carrier moves all three fingers through matching links. Three posts keep it straight.
- **Grip you can set.** The motor current is the grip strength: `GRIP_MA` in the controller. The motor stalls gently on the prize.
- **Scooped fingertips** 20 mm wide get under a prize. Wrap them in grippy tape or heat-shrink.
- **Steady hang.** It hangs on two belts, and the motor's weight keeps them tight. That limits twisting and swinging.

![Claw in play](images/claw-in-play.png)

## The frame

![Reused extrusions](images/frame-extrusions.png)

All 13 pieces are used at their original length. Four of them need drilled holes.

| Piece | Qty | Comes from | Used for |
|---|---|---|---|
| 2040 x 420 mm | 12 | Uprights, 2 per printer | Posts, rails, beams and base |
| 2020 x 345 mm | 1 | X beam, 1 per printer | Claw gantry |

**One machine uses the uprights from 6 printers.** Twelve printers give enough for two machines. Lengths come from a [published Ender 3 Pro parts list](https://red-dot-geek.com/creality-ender-3-printer-parts-sizes/), so measure yours before drilling.

## Motion

![Motion system](images/motion-system.png)

| Machine axis | Motors | Firmware axis | Home switch |
|---|---|---|---|
| Left/right | 1 | X | Far left |
| Front/back | 2 in parallel | Z | Front |
| Hoist | 1 | Y | Claw fully up |
| Claw | 1 | E | None, it closes and opens against stops |

### The hoist

![Hoist](images/hoist-detail.png)

One motor winds both hoist belts on a single spool, so they can't get out of step. A bearing in the outrigger supports the far end of the spool.

## Parts

### From the printers

| Part | Qty | Notes |
|---|---|---|
| 42-34 stepper motors | 5 | X/Y motors for travel, Z motors for hoist and claw |
| V-slot wheels | 9 | |
| GT2 pulleys | 3 | Already on the X/Y motors. A printable one is included |
| T8 lead screw, nut, 5 to 8 mm coupler | 1 set | Cut the screw to 54 mm |
| Endstop switches | 4 | |
| Ender 3 **Pro** 24V power supply | 1 | Slim type. Keep its cover, AC inlet and switch fitted |
| M5x45 screws | 16 | The ones that held the uprights |
| M5x16 to M5x25 screws and nuts | 13 | Wheels, idlers and spool. The spool needs M5x16 |
| M5x8 or M5x10 screws with T-nuts | about 95 | Brackets. Count what you salvage |

### From [TH3D](https://th3dstudio.com/shop/)

Prices seen on 24 December 2026.

| Part | Qty | Cost |
|---|---|---|
| [EZBoard V2](https://th3dstudio.com/product/ezboard-v2/) | 1 | $109.99 |
| [K1 MAX Tough Panel Lid](https://th3dstudio.com/product/k1-max-tough-panel-lid-glass-panel-replacement-clear-and-durable-acrylic-panel/) (windows) | 3 | $74.97 |
| [F695-2RS bearing](https://th3dstudio.com/product/f695-2rs-bearings-5x13x4mm-ball-bearing-f695-double-rubber-sealed-shielded/) | 7 | $20.93 |
| [M3/M4/M5 T-nut assortment](https://th3dstudio.com/product/3d-printer-m3-m4-m5-t-nut-300-piece-assortment/) | 1 | $10.99 |
| [6 mm GT2 belt](https://th3dstudio.com/product/tough-belt-rubber-fiber-reinforced-2gt-belt/), per meter | 4 | $9.96 |
| Filament, 1 kg | 3 | about $60 |
| **Total** | | **about $287** |

### You supply

- Webcam and streaming PC
- Mini-USB cable for the EZBoard
- M3 screws and nuts: 3 of M3x25 for the finger pivots, 6 of M3x16 for the links, and about 40 of M3x8 to M3x12 for motors and clamps

## Build it

1. Follow the [build guide](docs/BUILD.md). It starts with a claw-only test.
2. Set up the [firmware](firmware/README.md).
3. Try the controller without the machine:

   ```bash
   cd software
   python claw_controller.py --simulate
   ```

   Type `sam: !play`, then `sam: !right`, then `sam: !drop`.
4. Go live:

   ```bash
   pip install pyserial
   python claw_controller.py --channel YOUR_CHANNEL --port COM5
   ```

   On a Mac the port looks like `/dev/tty.usbmodem1234`.

The settings you will tune are at the top of `claw_controller.py`.

| Setting | What it does |
|---|---|
| `DROP` | How far the claw lowers. Start at 50 and work up to 180 |
| `GRIP_MA` | Grip strength, as motor current |
| `STEP` | Distance moved per chat command |
| `TURN_SECONDS` | Length of a turn |
| `CHUTE_KEEPOUT` | Corner where drops are blocked, because the claw would hit the chute |

## Electronics bay

![Electronics bay](images/electronics-bay.png)

The power supply sits on the aluminum base and the control board has its own tray. The view above has the deck removed.

## Safety

- **The power supply uses wall voltage.** Keep the factory cover, inlet and switch in place, and check the 115/230V selector. Have someone qualified do any AC wiring.
- **Ground the aluminum frame** to the power supply's earth terminal.
- **The claw may fall when power is cut.** Support it first.
- Keep hands out while it's powered. The controller has no emergency stop, so keep the power switch in reach.

## Measure before you print

These are placeholders in the CAD, with no mounting holes yet:

- **Windows:** TH3D lists them only as 16 x 16 x 0.1 in
- **EZBoard V2:** size and hole positions
- **Endstop switches:** size and hole positions
- **Power supply:** length with its cover fitted
- **Pulley position** on the donor motor shafts

## What's here

| Folder | Contents |
|---|---|
| [`cad/`](cad) | Fusion file (`.f3d`) with working slider joints, and STEP |
| [`stl/`](stl) | 31 printable parts, in millimeters |
| [`software/`](software) | Chat controller and its tests |
| [`firmware/`](firmware) | Marlin settings |
| [`docs/`](docs) | Build guide and print list |
| [`images/`](images) | Renders |

The colored balls in the renders are stand-ins for prizes and aren't in the CAD.
