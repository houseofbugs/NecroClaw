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
  return homing_stage_ != 0 || drop_phase_ != DropPhase::IDLE ||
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
  for (uint8_t i = 0; i < 4; ++i) {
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

  // Lower claw to configured drop depth
  setPhase(DropPhase::LOWERING);
  setTarget(Axis::Y, mmToSteps(Axis::Y, constrain(cfg_.drop_depth_mm, 20.0f, NC_Y_MAX_MM)), 1200);
  return true;
}

void MotionEngine::emergencyStop() {
  estop_ = true;
  homing_stage_ = 0;
  claw_stall_armed_ = false;
  for (int i = 0; i < 4; ++i) {
    noInterrupts();
    moving_[i] = false;
    target_[i] = pos_[i];
    cur_sps_[i] = 0;
    interrupts();
  }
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
        setTarget(Axis::E, mmToSteps(Axis::E, 8.4f), 2200);
      }
      break;

    case DropPhase::GRIPPING:
      if (!moving_[3]) {
        claw_stall_armed_ = false;
        // Fold claw motor current down slightly to hold prize without cooking plastic
        uint16_t hold_ma = static_cast<uint16_t>((cfg_.grip_ma * 65UL) / 100UL);
        tmc_.setRunCurrent(NC_E_TMC_ADDR, hold_ma, 80);
        phase_timer_ = millis() + 400;
        setPhase(DropPhase::SETTLING);
      }
      break;

    case DropPhase::SETTLING:
      if (millis() >= phase_timer_) {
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
