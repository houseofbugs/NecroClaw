#include "motion_engine.h"
#include "ezboard_pins.h"

namespace {
MotionEngine* g_engine = nullptr;

constexpr uint32_t ISR_HZ = 40000;
constexpr uint32_t STEP_PIN[4]   = {NC_X_STEP_PIN, NC_Y_STEP_PIN, NC_Z_STEP_PIN, NC_E_STEP_PIN};
constexpr uint32_t DIR_PIN[4]    = {NC_X_DIR_PIN, NC_Y_DIR_PIN, NC_Z_DIR_PIN, NC_E_DIR_PIN};
constexpr uint32_t EN_PIN[4]     = {NC_X_ENABLE_PIN, NC_Y_ENABLE_PIN, NC_Z_ENABLE_PIN, NC_E_ENABLE_PIN};
constexpr uint32_t STOP_PIN[4]   = {NC_X_STOP_PIN, NC_Y_STOP_PIN, NC_Z_STOP_PIN, NC_E_DIAG_PIN};
constexpr uint8_t  TMC_ADDR[4]   = {NC_X_TMC_ADDR, NC_Y_TMC_ADDR, NC_Z_TMC_ADDR, NC_E_TMC_ADDR};
constexpr uint32_t ACCEL_SPS[4]  = {16000, 4000, 12000, 12000};
constexpr uint32_t MIN_SPS[4]    = {600, 300, 600, 400};

// Velocity streaming constants (T.16000M USB joystick -> VEL <vx> <vd>)
constexpr float    VEL_MAX_MM_S       = 180.0f;
constexpr float    VEL_ACCEL_MM_S2    = 320.0f;
constexpr uint32_t VEL_WATCHDOG_MS    = 350UL;
// At 40 kHz ISR, updating every 200 ticks = 5 ms: 320 mm/s^2 * 80 steps/mm * 0.005 s = 128 sps/tick
constexpr uint32_t VEL_RAMP_TICKS     = 200UL;
constexpr int32_t  VEL_RAMP_STEP_SPS  = 128;
constexpr int32_t  VEL_ACCEL_SPS2     = 25600;

void onTimerIsr() {
  if (g_engine) g_engine->isrStep();
}
}  // namespace

MotionEngine::MotionEngine(Tmc2209Bus& tmc) : tmc_(tmc) {}

void MotionEngine::begin() {
  g_engine = this;

  // Force unused heaters LOW immediately at boot
  pinMode(NC_HEATER_0_PIN, OUTPUT);
  digitalWrite(NC_HEATER_0_PIN, LOW);
  pinMode(NC_HEATER_BED_PIN, OUTPUT);
  digitalWrite(NC_HEATER_BED_PIN, LOW);

  // Control box cooling fan ON
  pinMode(NC_FAN_CTRL_PIN, OUTPUT);
  digitalWrite(NC_FAN_CTRL_PIN, HIGH);

  for (int i = 0; i < 4; ++i) {
    pinMode(STEP_PIN[i], OUTPUT);
    digitalWrite(STEP_PIN[i], LOW);
    pinMode(DIR_PIN[i], OUTPUT);
    digitalWrite(DIR_PIN[i], LOW);
    pinMode(EN_PIN[i], OUTPUT);
    // Active-LOW enable: keep steppers energized immediately so claw NEVER drops on boot!
    digitalWrite(EN_PIN[i], LOW);
  }

  pinMode(NC_X_STOP_PIN, INPUT_PULLUP);
  pinMode(NC_Y_STOP_PIN, INPUT_PULLUP);
  pinMode(NC_Z_STOP_PIN, INPUT_PULLUP);
  pinMode(NC_E_DIAG_PIN, INPUT_PULLDOWN);
  pinMode(NC_FIL_RUNOUT_PIN, INPUT_PULLUP);

  tmc_.begin();
  applyDriverConfig();

  vel_max_steps_x_ = mmToSteps(Axis::X, NC_X_MAX_MM);
  vel_max_steps_z_ = mmToSteps(Axis::Z, NC_D_MAX_MM);

  timer_ = new HardwareTimer(TIM3);
  timer_->setOverflow(ISR_HZ, HERTZ_FORMAT);
  timer_->attachInterrupt(onTimerIsr);
  timer_->resume();
}

void MotionEngine::applyDriverConfig() {
  // X: single travel motor (800 mA, 50% hold)
  tmc_.configureDriver(NC_X_TMC_ADDR, 800, 50, true, 0);
  // Y: HOIST — 850 mA run, 90% hold, PERMANENTLY energized (never drops claw!)
  tmc_.configureDriver(NC_Y_TMC_ADDR, 850, 90, true, 0);
  // Z: dual parallel front/back motors (1200 mA total, 55% hold)
  tmc_.configureDriver(NC_Z_TMC_ADDR, 1200, 55, true, 0);
  // E: claw lead screw (GRIP_MA, 70% hold, StallGuard active on DIAG PB10)
  tmc_.configureDriver(NC_E_TMC_ADDR, cfg_.grip_ma, 70, true, static_cast<uint8_t>(cfg_.claw_sgthrs));
}

bool MotionEngine::readEndstop(Axis a) const {
  if (a == Axis::E) {
    return digitalRead(NC_E_DIAG_PIN) == HIGH;  // TMC2209 DIAG pulses HIGH on stall
  }
  return digitalRead(STOP_PIN[static_cast<uint8_t>(a)]) == LOW;  // NC/NO active-LOW switch
}

bool MotionEngine::readBackupWinSwitch() const {
  return digitalRead(NC_FIL_RUNOUT_PIN) == LOW;
}

int32_t MotionEngine::mmToSteps(Axis a, float mm) const {
  switch (a) {
    case Axis::X: return static_cast<int32_t>(lroundf(mm * cfg_.x_steps_per_mm));
    case Axis::Y: return static_cast<int32_t>(lroundf(mm * cfg_.y_steps_per_mm));
    case Axis::Z: return static_cast<int32_t>(lroundf(mm * cfg_.z_steps_per_mm));
    case Axis::E: return static_cast<int32_t>(lroundf(mm * cfg_.e_steps_per_mm));
  }
  return 0;
}

float MotionEngine::stepsToMm(Axis a, int32_t steps) const {
  switch (a) {
    case Axis::X: return static_cast<float>(steps) / cfg_.x_steps_per_mm;
    case Axis::Y: return static_cast<float>(steps) / cfg_.y_steps_per_mm;
    case Axis::Z: return static_cast<float>(steps) / cfg_.z_steps_per_mm;
    case Axis::E: return static_cast<float>(steps) / cfg_.e_steps_per_mm;
  }
  return 0.0f;
}

float MotionEngine::posX() const { return stepsToMm(Axis::X, pos_[0]); }
float MotionEngine::posY() const { return stepsToMm(Axis::Y, pos_[1]); }
float MotionEngine::posZ() const { return stepsToMm(Axis::Z, pos_[2]); }
float MotionEngine::posE() const { return stepsToMm(Axis::E, pos_[3]); }

bool MotionEngine::isBusy() const {
  bool vel_active = vel_mode_ && (vel_cur_sps_[0] != 0 || vel_cur_sps_[2] != 0);
  return homing_stage_ != 0 || drop_phase_ != DropPhase::IDLE || vel_active ||
         moving_[0] || moving_[1] || moving_[2] || moving_[3];
}

const char* MotionEngine::dropPhaseName() const {
  switch (drop_phase_) {
    case DropPhase::IDLE:      return "IDLE";
    case DropPhase::LOWERING:  return "LOWERING";
    case DropPhase::GRIPPING:  return "GRIPPING";
    case DropPhase::SETTLING:  return "SETTLING";
    case DropPhase::LIFTING:   return "LIFTING";
    case DropPhase::CARRYING:  return "CARRYING";
    case DropPhase::RELEASING: return "RELEASING";
    case DropPhase::DONE:      return "DONE";
  }
  return "IDLE";
}

void MotionEngine::setPhase(DropPhase p) {
  drop_phase_ = p;
  if (phase_cb_) phase_cb_(p);
}

void MotionEngine::setTarget(Axis a, int32_t target_steps, uint32_t max_sps) {
  uint8_t i = static_cast<uint8_t>(a);
  if (estop_) return;
  digitalWrite(EN_PIN[i], LOW);  // ensure driver enabled
  noInterrupts();
  if (i == 0 || i == 2) {
    vel_mode_ = false;
    vel_target_sps_[i] = 0;
    vel_cur_sps_[i] = 0;
  }
  target_[i] = target_steps;
  max_sps_[i] = max_sps;
  if (target_steps != pos_[i]) {
    bool fwd = (target_steps > pos_[i]);
    digitalWrite(DIR_PIN[i], (fwd ^ invert_dir_[i]) ? HIGH : LOW);
    if (!moving_[i]) {
      cur_sps_[i] = MIN_SPS[i];
      acc_[i] = 0;
    }
    moving_[i] = true;
  } else {
    moving_[i] = false;
  }
  interrupts();
}

void MotionEngine::stopAxis(Axis a) {
  uint8_t i = static_cast<uint8_t>(a);
  noInterrupts();
  moving_[i] = false;
  target_[i] = pos_[i];
  cur_sps_[i] = 0;
  interrupts();
}

void MotionEngine::isrStep() {
  bool ramp_tick = false;
  if (vel_mode_) {
    vel_ramp_div_++;
    if (vel_ramp_div_ >= VEL_RAMP_TICKS) {
      vel_ramp_div_ = 0;
      ramp_tick = true;
    }
  }

  for (uint8_t i = 0; i < 4; ++i) {
    // Real-time velocity control for X (0) and Z/D (2) with soft-limit braking
    if (vel_mode_ && (i == 0 || i == 2)) {
      const int32_t max_steps = (i == 0) ? vel_max_steps_x_ : vel_max_steps_z_;
      int32_t cur_pos = pos_[i];
      int32_t cur_v = vel_cur_sps_[i];
      int32_t tgt_v = vel_target_sps_[i];

      // Enforce soft-limit deceleration envelope inside [0 .. max_steps]
      if (cur_v > 0 || tgt_v > 0) {
        int32_t rem = max_steps - cur_pos;
        int32_t abs_v = cur_v > 0 ? cur_v : 0;
        int32_t brake = static_cast<int32_t>((static_cast<int64_t>(abs_v) * abs_v) / (2LL * VEL_ACCEL_SPS2)) + 8;
        if (rem <= brake) {
          if (tgt_v > 0) tgt_v = 0;
        }
      }
      if (cur_v < 0 || tgt_v < 0) {
        int32_t rem = cur_pos;
        int32_t abs_v = cur_v < 0 ? -cur_v : 0;
        int32_t brake = static_cast<int32_t>((static_cast<int64_t>(abs_v) * abs_v) / (2LL * VEL_ACCEL_SPS2)) + 8;
        if (rem <= brake) {
          if (tgt_v < 0) tgt_v = 0;
        }
      }

      if (ramp_tick) {
        if (cur_v < tgt_v) {
          cur_v += VEL_RAMP_STEP_SPS;
          if (cur_v > tgt_v) cur_v = tgt_v;
        } else if (cur_v > tgt_v) {
          cur_v -= VEL_RAMP_STEP_SPS;
          if (cur_v < tgt_v) cur_v = tgt_v;
        }
        vel_cur_sps_[i] = cur_v;
      }

      if (cur_v != 0) {
        bool fwd = (cur_v > 0);
        if ((fwd && cur_pos >= max_steps) || (!fwd && cur_pos <= 0)) {
          vel_cur_sps_[i] = 0;
          acc_[i] = 0;
          target_[i] = cur_pos;
          continue;
        }
        digitalWrite(DIR_PIN[i], (fwd ^ invert_dir_[i]) ? HIGH : LOW);
        uint32_t abs_sps = static_cast<uint32_t>(fwd ? cur_v : -cur_v);
        acc_[i] += abs_sps;
        if (acc_[i] >= ISR_HZ) {
          acc_[i] -= ISR_HZ;
          digitalWrite(STEP_PIN[i], HIGH);
          delayMicroseconds(2);
          digitalWrite(STEP_PIN[i], LOW);
          pos_[i] = cur_pos + (fwd ? 1 : -1);
          target_[i] = pos_[i];
        }
      } else {
        acc_[i] = 0;
      }
      continue;
    }

    if (!moving_[i]) continue;

    // Hardware StallGuard early-stop on claw closing (E axis)
    if (i == 3 && claw_stall_armed_ && digitalRead(NC_E_DIAG_PIN) == HIGH) {
      claw_stalled_ = true;
      moving_[i] = false;
      target_[i] = pos_[i];
      continue;
    }

    int32_t cur = pos_[i];
    int32_t tgt = target_[i];
    int32_t rem = tgt - cur;
    if (rem == 0) {
      moving_[i] = false;
      continue;
    }
    int32_t abs_rem = rem > 0 ? rem : -rem;

    // Simple symmetric deceleration envelope
    uint32_t sps = cur_sps_[i];
    uint32_t brake_dist = (sps * sps) / (2UL * ACCEL_SPS[i]) + 4UL;
    if (static_cast<uint32_t>(abs_rem) <= brake_dist) {
      if (sps > MIN_SPS[i] + 20) sps -= 20;
    } else if (sps < max_sps_[i]) {
      sps += 20;
      if (sps > max_sps_[i]) sps = max_sps_[i];
    }
    cur_sps_[i] = sps;

    acc_[i] += sps;
    if (acc_[i] >= ISR_HZ) {
      acc_[i] -= ISR_HZ;
      digitalWrite(STEP_PIN[i], HIGH);
      delayMicroseconds(2);
      digitalWrite(STEP_PIN[i], LOW);
      pos_[i] = cur + (rem > 0 ? 1 : -1);
      if (pos_[i] == tgt) {
        moving_[i] = false;
      }
    }
  }
}

bool MotionEngine::startHomeAll() {
  estop_ = false;
  fault_ = false;
  drop_phase_ = DropPhase::IDLE;
  claw_stall_armed_ = false;
  claw_stalled_ = false;
  applyDriverConfig();

  // Stage 1: open claw slightly before lifting
  homing_stage_ = 1;
  homing_deadline_ = millis() + 4000;
  setTarget(Axis::E, pos_[3] - mmToSteps(Axis::E, 10.4f), 2600);
  return true;
}

bool MotionEngine::canDropAt(float x_mm, float d_mm) const {
  if (d_mm < cfg_.front_min_d) return false;
  if (x_mm < cfg_.chute_keep_x && d_mm < cfg_.chute_keep_d) return false;
  return true;
}

bool MotionEngine::canDrop() const {
  return canDropAt(posX(), posY() > 2.0f ? -1.0f : posZ());
}

bool MotionEngine::moveTo(float x_mm, float d_mm, bool bypass_safety) {
  if (estop_ || drop_phase_ != DropPhase::IDLE) return false;
  if (!bypass_safety) {
    if (!homed_) return false;
    if (posY() > 2.0f) return false;  // NEVER move sideways while claw is lowered!
  }
  x_mm = constrain(x_mm, 0.0f, NC_X_MAX_MM);
  d_mm = constrain(d_mm, 0.0f, NC_D_MAX_MM);
  setTarget(Axis::X, mmToSteps(Axis::X, x_mm), 6400);
  setTarget(Axis::Z, mmToSteps(Axis::Z, d_mm), 6400);
  return true;
}

bool MotionEngine::stepXY(float dx_mm, float dd_mm) {
  return moveTo(posX() + dx_mm, posZ() + dd_mm, false);
}

bool MotionEngine::setVelocity(float vx_mm_s, float vd_mm_s) {
  if (estop_ || !homed_ || drop_phase_ != DropPhase::IDLE || homing_stage_ != 0) {
    return false;
  }
  if (posY() > 2.0f) {
    return false;  // NEVER move laterally while claw is lowered!
  }

  vx_mm_s = constrain(vx_mm_s, -VEL_MAX_MM_S, VEL_MAX_MM_S);
  vd_mm_s = constrain(vd_mm_s, -VEL_MAX_MM_S, VEL_MAX_MM_S);

  int32_t vx_sps = static_cast<int32_t>(lroundf(vx_mm_s * cfg_.x_steps_per_mm));
  int32_t vd_sps = static_cast<int32_t>(lroundf(vd_mm_s * cfg_.z_steps_per_mm));

  digitalWrite(EN_PIN[0], LOW);
  digitalWrite(EN_PIN[2], LOW);

  noInterrupts();
  moving_[0] = false;
  moving_[2] = false;
  target_[0] = pos_[0];
  target_[2] = pos_[2];
  vel_max_steps_x_ = mmToSteps(Axis::X, NC_X_MAX_MM);
  vel_max_steps_z_ = mmToSteps(Axis::Z, NC_D_MAX_MM);
  vel_target_sps_[0] = vx_sps;
  vel_target_sps_[2] = vd_sps;
  if (!vel_mode_) {
    vel_ramp_div_ = 0;
    acc_[0] = 0;
    acc_[2] = 0;
  }
  vel_mode_ = true;
  interrupts();

  vel_watchdog_ms_ = millis() + VEL_WATCHDOG_MS;
  return true;
}

void MotionEngine::stopVelocity(bool immediate) {
  noInterrupts();
  vel_target_sps_[0] = 0;
  vel_target_sps_[2] = 0;
  if (immediate) {
    vel_cur_sps_[0] = 0;
    vel_cur_sps_[2] = 0;
    vel_mode_ = false;
    acc_[0] = 0;
    acc_[2] = 0;
    target_[0] = pos_[0];
    target_[2] = pos_[2];
  }
  interrupts();
}

bool MotionEngine::moveHoist(float y_mm) {
  if (estop_ || drop_phase_ != DropPhase::IDLE) return false;
  y_mm = constrain(y_mm, 0.0f, NC_Y_MAX_MM);
  setTarget(Axis::Y, mmToSteps(Axis::Y, y_mm), 1200);
  return true;
}

bool MotionEngine::moveClaw(float e_mm, bool stall_stop) {
  if (estop_) return false;
  e_mm = constrain(e_mm, 0.0f, NC_E_MAX_MM);
  claw_stalled_ = false;
  claw_stall_armed_ = stall_stop;
  setTarget(Axis::E, mmToSteps(Axis::E, e_mm), 2600);
  return true;
}

bool MotionEngine::startDropCycle() {
  if (estop_ || !homed_ || drop_phase_ != DropPhase::IDLE || homing_stage_ != 0) return false;
  if (posY() > 2.0f) return false;
  if (!canDropAt(posX(), posZ())) return false;

  stopVelocity(true);

  // Lower claw to configured drop depth
  setPhase(DropPhase::LOWERING);
  setTarget(Axis::Y, mmToSteps(Axis::Y, constrain(cfg_.drop_depth_mm, 20.0f, NC_Y_MAX_MM)), 1200);
  return true;
}

void MotionEngine::emergencyStop() {
  estop_ = true;
  homing_stage_ = 0;
  claw_stall_armed_ = false;
  noInterrupts();
  vel_mode_ = false;
  for (int i = 0; i < 4; ++i) {
    moving_[i] = false;
    target_[i] = pos_[i];
    cur_sps_[i] = 0;
    vel_target_sps_[i] = 0;
    vel_cur_sps_[i] = 0;
  }
  interrupts();
  // IMPORTANT: Keep Y (hoist) enabled so the claw freezes mid-air instead of crashing!
  digitalWrite(EN_PIN[1], LOW);
  setPhase(DropPhase::IDLE);
}

void MotionEngine::disarmAll() {
  emergencyStop();
  homed_ = false;
  for (int i = 0; i < 4; ++i) {
    digitalWrite(EN_PIN[i], HIGH);  // active-LOW disable: operator must support claw first!
  }
}

void MotionEngine::tick() {
  if (estop_) return;

  // --- 350 ms hardware deadman watchdog for joystick VEL streaming ---
  if (vel_mode_) {
    if (posY() > 2.0f || drop_phase_ != DropPhase::IDLE || homing_stage_ != 0) {
      stopVelocity(true);
    } else {
      if (static_cast<int32_t>(millis() - vel_watchdog_ms_) >= 0) {
        noInterrupts();
        vel_target_sps_[0] = 0;
        vel_target_sps_[2] = 0;
        interrupts();
      }
      if (vel_target_sps_[0] == 0 && vel_target_sps_[2] == 0 &&
          vel_cur_sps_[0] == 0 && vel_cur_sps_[2] == 0) {
        vel_mode_ = false;
      }
    }
  }

  // --- Homing sequence (Y UP FIRST -> X LEFT -> Z FRONT) ---
  if (homing_stage_ != 0) {
    if (millis() > homing_deadline_) {
      fault_ = true;
      homing_stage_ = 0;
      return;
    }
    switch (homing_stage_) {
      case 1:  // wait open claw
        if (!moving_[3]) {
          noInterrupts();
          pos_[3] = 0;
          target_[3] = 0;
          interrupts();
          homing_stage_ = 2;
          homing_deadline_ = millis() + 20000;
          setTarget(Axis::Y, -mmToSteps(Axis::Y, NC_Y_MAX_MM + 20.0f), 900);
        }
        break;
      case 2:  // home Y up until Y_STOP triggers
        if (readEndstop(Axis::Y) || !moving_[1]) {
          stopAxis(Axis::Y);
          noInterrupts();
          pos_[1] = 0;
          target_[1] = 0;
          interrupts();
          homing_stage_ = 3;
          homing_deadline_ = millis() + 4000;
          setTarget(Axis::Y, mmToSteps(Axis::Y, 4.0f), 600);
        }
        break;
      case 3:  // re-seat Y at 0
        if (!moving_[1]) {
          noInterrupts();
          pos_[1] = 0;
          target_[1] = 0;
          interrupts();
          homing_stage_ = 4;
          homing_deadline_ = millis() + 15000;
          setTarget(Axis::X, -mmToSteps(Axis::X, NC_X_MAX_MM + 20.0f), 2800);
        }
        break;
      case 4:  // home X left
        if (readEndstop(Axis::X) || !moving_[0]) {
          stopAxis(Axis::X);
          noInterrupts();
          pos_[0] = 0;
          target_[0] = 0;
          interrupts();
          homing_stage_ = 5;
          homing_deadline_ = millis() + 15000;
          setTarget(Axis::Z, -mmToSteps(Axis::Z, NC_D_MAX_MM + 20.0f), 2800);
        }
        break;
      case 5:  // home Z front
        if (readEndstop(Axis::Z) || !moving_[2]) {
          stopAxis(Axis::Z);
          noInterrupts();
          pos_[2] = 0;
          target_[2] = 0;
          interrupts();
          homing_stage_ = 0;
          homed_ = true;
        }
        break;
    }
    return;
  }

  // --- Atomic drop-grab-lift-carry-release state machine ---
  switch (drop_phase_) {
    case DropPhase::IDLE:
      break;

    case DropPhase::LOWERING:
      if (!moving_[1]) {
        setPhase(DropPhase::GRIPPING);
        tmc_.setRunCurrent(NC_E_TMC_ADDR, cfg_.grip_ma, 70);
        claw_stalled_ = false;
        claw_stall_armed_ = true;
        setTarget(Axis::E, mmToSteps(Axis::E, NC_E_MAX_MM), 2200);
      }
      break;

    case DropPhase::GRIPPING:
      if (!moving_[3]) {
        claw_stall_armed_ = false;
        // Stage 1 -> Stage 2 hold foldback:
        //   Normal mode (ARCADE=0): 65% hold current to keep prize secure without cooking plastic
        //   Two-stage arcade mode (ARCADE=1): keep firmer 75% during initial settle, then step down to 42% on lift/carry
        uint16_t hold_ma = cfg_.arcade_hold
            ? static_cast<uint16_t>((cfg_.grip_ma * 75UL) / 100UL)
            : static_cast<uint16_t>((cfg_.grip_ma * 65UL) / 100UL);
        tmc_.setRunCurrent(NC_E_TMC_ADDR, hold_ma, 80);
        phase_timer_ = millis() + 400;
        setPhase(DropPhase::SETTLING);
      }
      break;

    case DropPhase::SETTLING:
      if (millis() >= phase_timer_) {
        if (cfg_.arcade_hold) {
          // Stage 2 arcade hold drop: soften grip current as hoist begins lifting
          uint16_t arcade_ma = static_cast<uint16_t>((cfg_.grip_ma * 42UL) / 100UL);
          if (arcade_ma < 180) arcade_ma = 180;
          tmc_.setRunCurrent(NC_E_TMC_ADDR, arcade_ma, 60);
        }
        setPhase(DropPhase::LIFTING);
        setTarget(Axis::Y, 0, 1200);
      }
      break;

    case DropPhase::LIFTING:
      if (readEndstop(Axis::Y) || !moving_[1]) {
        stopAxis(Axis::Y);
        noInterrupts();
        pos_[1] = 0;
        target_[1] = 0;
        interrupts();
        setPhase(DropPhase::CARRYING);
        // Carry over chute drop point (X=10, D=10 clears front window cleanly!)
        setTarget(Axis::X, mmToSteps(Axis::X, 10.0f), 6400);
        setTarget(Axis::Z, mmToSteps(Axis::Z, 12.0f), 6400);
      }
      break;

    case DropPhase::CARRYING:
      if (!moving_[0] && !moving_[2]) {
        // Emit RELEASING event BEFORE the first opening step so ESP32 win latch is wide open!
        setPhase(DropPhase::RELEASING);
        tmc_.setRunCurrent(NC_E_TMC_ADDR, cfg_.grip_ma, 70);
        claw_stall_armed_ = false;
        setTarget(Axis::E, 0, 2600);
      }
      break;

    case DropPhase::RELEASING:
      if (!moving_[3]) {
        setPhase(DropPhase::DONE);
        setPhase(DropPhase::IDLE);
      }
      break;

    case DropPhase::DONE:
      setPhase(DropPhase::IDLE);
      break;
  }
}
