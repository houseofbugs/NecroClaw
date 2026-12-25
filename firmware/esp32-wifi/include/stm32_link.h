#pragma once
#include <Arduino.h>

struct Stm32Status {
  float x = 0.0f;
  float d = 0.0f;
  float y = 0.0f;
  float e = 0.0f;
  bool homed = false;
  bool busy = false;
  bool can_drop = false;
  bool stop_x = false;
  bool stop_y = false;
  bool stop_z = false;
  bool fil = false;
  bool muted = false;
  bool arcade_hold = false;
  uint16_t grip_ma = 450;
  float drop_mm = 216.0f;
  char phase[16] = "IDLE";
  bool online = false;
  uint32_t last_rx_ms = 0;
};

using PhaseEventCb = void (*)(const char* phase);
using BackupWinCb = void (*)();

class Stm32Link {
 public:
  void begin();
  void tick();

  void setPhaseCallback(PhaseEventCb cb) { phase_cb_ = cb; }
  void setBackupWinCallback(BackupWinCb cb) { backup_win_cb_ = cb; }

  void sendRaw(const char* cmd);
  void sendHome();
  void sendGoto(float x, float d);
  void sendStep(float dx, float dd);
  void sendVel(float vx_mm_s, float vd_mm_s);
  void sendDrop();
  void sendEstop();
  void sendDisarm();
  void sendConfig(float drop_mm, uint16_t grip_ma, float step_mm, bool mute, bool arcade_hold = false);
  void sendHud(const char* mode, const char* player, uint8_t q_len,
               uint8_t time_left, uint8_t time_total, const char* ip);

  const Stm32Status& status() const { return st_; }

 private:
  void handleLine(char* line);
  void parseKv(const char* src, const char* key, char* out, size_t len);

  Stm32Status st_;
  PhaseEventCb phase_cb_ = nullptr;
  BackupWinCb backup_win_cb_ = nullptr;
  char rx_buf_[256];
  size_t rx_len_ = 0;
  uint32_t last_poll_ms_ = 0;
};
