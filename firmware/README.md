# Firmware

The EZBoard V2 runs Marlin 2 (TH3D's Unified 2 is based on it). These are the settings the machine needs. **They haven't been compiled or run on a board yet.**

## Configuration.h

```cpp
// No hotend or bed: fixed 25 C dummy readings so Marlin doesn't halt
#define TEMP_SENSOR_0 998
#define DUMMY_THERMISTOR_998_VALUE 25
#define TEMP_SENSOR_BED 0

// X = left/right, Y = hoist, Z = front/back. All home toward their switch
#define X_HOME_DIR -1
#define Y_HOME_DIR -1
#define Z_HOME_DIR -1
#define X_BED_SIZE 246
#define Y_BED_SIZE 195
#define Z_MAX_POS 255

// 20-tooth pulleys, average hoist spool, T8 lead screw, 1/16 steps
#define DEFAULT_AXIS_STEPS_PER_UNIT { 80, 36, 80, 400 }   // X, Y (hoist), Z, E
#define DEFAULT_MAX_FEEDRATE        { 120, 40, 100, 8 }

// Prize paddle switch on the filament sensor port
#define FILAMENT_RUNOUT_SENSOR
#define FIL_RUNOUT_STATE LOW
```

Leave auto bed leveling, probe and `Z_SAFE_HOMING` off.

The controller also sends steps, speeds and motor currents every time it starts, so you can tune those without reflashing.

## Check in this order

Run each command from a serial terminal such as Pronterface at 115200 baud. Keep one hand on the power switch.

1. `M119` lists `x_min`, `y_min`, `z_min` and `filament`.
2. Press each switch by hand and send `M119` again. The pressed one must read `TRIGGERED`. For the prize paddle, resting must read `open` and swung must read `TRIGGERED`. If it's reversed, flip `FIL_RUNOUT_STATE`.
3. With belts **off**, send `G91` then `G1 X5 F600`, and the same for Y and Z. Check directions. To reverse one, power off and flip its motor plug.
4. The two front/back motors must drive the gantry the **same** way. They face each other, so one needs a coil pair swapped.
5. `G1 E2 F200` must raise the claw nut (after `M302 P1`).
6. Fit the belts, then home one axis at a time: `G28 Y`, `G28 X`, `G28 Z`.
