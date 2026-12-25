# Build guide

Build in this order. Each stage can be tested before you commit to the next one.

## 1. Strip the printers

One machine needs the uprights from six printers and motors from two (5 motors). Per printer, keep the two uprights, X beam, motors, wheels, endstops, Z lead screw, nut, coupler and all M5 hardware. Keep one Ender 3 Pro power supply whole.

Pick straight extrusions for the two top side rails and the gantry. Wheels run on those.

## 2. Build and test the claw first

It's the hardest part to get right, and it costs almost nothing to try.

1. Print the claw yoke, cage and nut carrier, plus 3 fingers and 3 links.
2. Cut a T8 lead screw to 54 mm and deburr it so the nut runs freely.
3. Bolt the nut to the carrier. Pin a link to each clevis and a finger to each link. Pivots must swing freely.
4. Slide the carrier between the cage posts, pin the fingers to the ring, then screw the cage to the yoke.
5. Fit the motor and coupler, and thread the screw into the nut.
6. Turn the coupler by hand. The fingers should go from fully open to closed in just over one turn (8.4 mm of nut travel).
7. Drive it from the board and pick up real prizes by hand-holding the claw. Adjust `GRIP_MA`, fingertip tape and prize choice here.

## 3. Drill the four side rails

Four of the twelve 2040 x 420 pieces become the side rails, two at the top and two at the bottom. Each needs four 5.5 mm holes through its 40 mm depth, on the centerline of the 20 mm face, at **10, 30, 390 and 410 mm** from one end. A drill press helps.

## 4. Frame

1. Stand a post on each end of a bottom side rail. Run M5x45 screws up through the rail into the post's threaded ends. If your posts aren't threaded, tap them M5.
2. Add the top rail the same way, from above. Repeat for the other side.
3. Join the sides with the front and rear top beams and the printed corner brackets.
4. Fix the two base beams flat under the bottom rails with the base brackets, then add the feet.
5. Measure both diagonals. Square the frame before final tightening.

## 5. Motion

1. Fit wheels to the trolleys and carriage: hub against the printed boss, nut in the pocket behind.
2. The lower wheel sits in a slot. Push it against the rail until there's no wobble but the wheel still turns by hand, then tighten.
3. Slide the trolleys onto the top rails and fit the gantry extrusion between them.
4. Fit the motors, idlers and belts. Each belt runs in a loop with both ends clamped in the trolley or carriage.
5. Push the gantry by hand. It must roll freely end to end.

## 6. Hoist

1. Drop an M5 nut into the slot in the spool. Hook a belt end into each of the two tracks, then wind both the same way, equal in length and number of turns.
2. Push the spool onto the motor shaft and tighten the grub screws. Press a bearing into the outrigger, screw the outrigger to the carriage from behind, then run an M5x16 screw through the bearing into the spool.
3. Clamp the free ends in the claw's top bar and check that it hangs level. If it tilts, slide one belt in its clamp.
4. Run the claw motor cable as a loose coil from the claw to the carriage. Zip-tie it at both ends so the plug never takes the load.

## 7. Base, chute and electronics

1. Mount the power supply, then the board tray.
2. Fit the front fascia, chute, paddle and cam. The cam's flat side rests against the switch, and swinging the paddle must click it.
3. Lay the deck tiles, then fit the windows and clips.
4. Wire and check it using the [firmware checklist](../firmware/README.md).

## 8. First run

1. Set `DROP = 50` and run an empty cycle. Raise it 20 mm at a time, to 180 at most.
2. Drop prizes down the chute by hand 20 times and check every one is detected.
3. Play 50 rounds yourself before going live.

# Print list

Print brackets, trolleys, carriage and claw parts in PETG with 4 or 5 walls and 40% infill. PLA is fine for the deck, fascia, chute and feet. Everything fits a 220 x 220 mm bed except the left fascia (225 mm), which fits diagonally.

| File | Qty |
|---|---|
| `claw-yoke`, `claw-cage`, `claw-nut-carrier` | 1 each |
| `claw-finger`, `claw-link` | 3 each |
| `carriage`, `trolley-left`, `trolley-right` | 1 each |
| `hoist-spool`, `hoist-outrigger` | 1 each |
| `gt2-20t-pulley` | up to 3, only if you can't reuse the originals |
| `front-corner-idler-left`, `-right` | 1 each |
| `rear-corner-motor-left`, `-right` | 1 each |
| `base-bracket`, `foot` | 4 each |
| `window-clip-lower`, `window-clip-upper` | 4 each |
| `front-window-clip` | 2 |
| `front-fascia-left`, `-right` | 1 each |
| `deck-*` | 1 of each of the 4 |
| `deck-pillars`, `board-tray` | 1 each |
| `prize-chute`, `prize-paddle`, `paddle-cam` | 1 each |
