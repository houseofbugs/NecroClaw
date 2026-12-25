#pragma once
#include <Arduino.h>
#include "tmc2209_uart.h"

enum class Axis : uint8_t { X = 0, Y = 1, Z = 2, E = 3 };

enum class DropPhase : uint8_t {
  IDLE = 0,
  LOWERING,
  GRIPPING,
  SETTLING,
  LIFTING,
  CARRYING,
  RELEASING,
  DONE
};

struct MachineConfig {
  float drop_depth_mm = 216.0f;
  float step_mm = 20.0f;
  uint16_t grip_ma = 450;
  uint16_t claw_sgthrs = 75;
  float chute_keep_x = 160.0f;
  float chute_keep_d = 140.0f;
  float front_min_d = 10.0f;
  float x_steps_per_mm = 80.0f;
  float y_steps_per_mm = 36.0f;
  float z_steps_per_mm = 80.0f;
  float e_steps_per_mm = 400.0f;
  bool buzzer_muted = false;
  bool rgb_enabled = true;
  bool arcade_hold = false;
};

using PhaseCallback = void (*)(DropPhase phase);

/**
 * Real-time timer-driven stepper engine + safety interlocks for NecroClaw.
 * - Permanent hoist (Y) holding torque: NEVER times out and drops the claw!
 * - Blocks lateral moves while lowered (Y > 2 mm).
 * - Enforces expanded chute keepout (X < 160 && D < 140) + front wall (D < 10).
 * - Uses TMC2209 StallGuard on claw (E) + current foldback to prevent plastic crush.
 */
class MotionEngine {
 public:
  explicit MotionEngine(Tmc2209Bus& tmc);

  void begin();
  void tick();
  void isrStep();

  void setPhaseCallback(PhaseCallback cb) { phase_cb_ = cb; }

  // High-level actions
  bool startHomeAll();
  bool moveTo(float x_mm, float d_mm, bool bypass_safety = false);
  bool stepXY(float dx_mm, float dd_mm);
  bool setVelocity(float vx_mm_s, float vd_mm_s);
  void stopVelocity(bool immediate = false);
  bool moveHoist(float y_mm);
  bool moveClaw(float e_mm, bool stall_stop = false);
  bool canDrop() const;
  bool canDropAt(float x_mm, float d_mm) const;
  bool startDropCycle();
  void emergencyStop();
  void disarmAll();  // explicit maintenance only!

  // Config updates
  MachineConfig& config() { return cfg_; }
  const MachineConfig& config() const { return cfg_; }
  void applyDriverConfig();

  // Telemetry
  float posX() const;
  float posY() const;
  float posZ() const;
  float posE() const;
  bool isHomed() const { return homed_; }
  bool isBusy() const;
  bool isHoming() const { return homing_stage_ != 0; }
  bool isDropping() const { return drop_phase_ != DropPhase::IDLE; }
  DropPhase dropPhase() const { return drop_phase_; }
  const char* dropPhaseName() const;
  bool readEndstop(Axis a) const;
  bool readBackupWinSwitch() const;

 private:
  void setTarget(Axis a, int32_t target_steps, uint32_t max_sps);
  void stopAxis(Axis a);
  void setPhase(DropPhase p);
  int32_t mmToSteps(Axis a, float mm) const;
  float stepsToMm(Axis a, int32_t steps) const;

  Tmc2209Bus& tmc_;
  MachineConfig cfg_;
  HardwareTimer* timer_ = nullptr;
  PhaseCallback phase_cb_ = nullptr;

  bool homed_ = false;
  bool fault_ = false;
  bool estop_ = false;
  bool claw_stall_armed_ = false;

  // Homing state machine (0=idle, 1=open E, 2=home Y up, 3=backoff Y, 4=home X, 5=backoff X, 6=home Z, 7=backoff Z)
  uint8_t homing_stage_ = 0;
  uint32_t homing_deadline_ = 0;

  // Drop cycle state machine
  DropPhase drop_phase_ = DropPhase::IDLE;
  uint32_t phase_timer_ = 0;

  // ISR-shared per-axis state
  volatile int32_t pos_[4] = {0, 0, 0, 0};
  volatile int32_t target_[4] = {0, 0, 0, 0};
  volatile uint32_t acc_[4] = {0, 0, 0, 0};
  volatile uint32_t cur_sps_[4] = {0, 0, 0, 0};
  volatile uint32_t max_sps_[4] = {6400, 1440, 6400, 2600};
  volatile bool moving_[4] = {false, false, false, false};
  volatile bool invert_dir_[4] = {false, false, false, false};
  volatile bool claw_stalled_ = false;

  // Real-time joystick velocity mode (X & Z/D axes, 350 ms deadman watchdog)
  volatile bool vel_mode_ = false;
  volatile int32_t vel_target_sps_[4] = {0, 0, 0, 0};
  volatile int32_t vel_cur_sps_[4] = {0, 0, 0, 0};
  volatile uint32_t vel_ramp_div_ = 0;
  volatile int32_t vel_max_steps_x_ = 19680;
  volatile int32_t vel_max_steps_z_ = 20400;
  uint32_t vel_watchdog_ms_ = 0;
};
