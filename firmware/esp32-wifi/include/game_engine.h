#pragma once
#include <Arduino.h>
#include "config.h"
#include "stm32_link.h"

enum class GameMode : uint8_t {
  ATTRACT = 0,
  PLAY,
  DROPPING,
  WATCH_WIN,
  WIN_SHOW,
  MISS_SHOW,
  FAULT
};

struct AppConfig {
  char wifi_ssid[33] = "";
  char wifi_pass[65] = "";
  char api_key[NC_DEFAULT_API_KEY_LEN] = "";
  bool require_auth = true;
  uint8_t turn_seconds = NC_DEFAULT_TURN_SEC;
  float step_mm = 20.0f;
  float drop_mm = NC_DEFAULT_DROP_MM;
  uint16_t grip_ma = 450;
  bool buzzer_muted = false;
  bool arcade_hold = false;
  bool stick_operator_override = false;  // false = queue_respect (default), true = operator_override
  bool use_backup_pc0_win = false;

  const char* stickPolicyName() const {
    return stick_operator_override ? "operator_override" : "queue_respect";
  }
};

using EventBroadcastCb = void (*)(const char* json);
using StickJsonCb = void (*)(char* out, size_t out_len);

/**
 * Bounded, zero-heap-churn game queue & turn engine for NecroClaw.
 * Eliminates:
 *  - cross-turn stale command spillover (validates active user + deadline)
 *  - M400 win-detection blind window (arms GPIO27 hardware interrupt BEFORE release!)
 *  - CSV formula injection (neutralizes leading =, +, -, @, tab, CR)
 */
class GameEngine {
 public:
  static constexpr const char* ARCADE_USER = "arcade_stick";

  GameEngine(Stm32Link& link, AppConfig& cfg);

  void begin();
  void tick();
  void setBroadcastCallback(EventBroadcastCb cb) { broadcast_cb_ = cb; }
  void setStickJsonCallback(StickJsonCb cb) { stick_json_cb_ = cb; }

  // ISR / Sensor hooks
  void notifyHardwareWinLatch();
  void notifyBackupPc0Win();
  void notifyDropPhase(const char* phase);

  // Queue & Gameplay API
  bool joinQueue(const char* raw_user, int& out_pos);
  bool leaveQueue(const char* raw_user);
  void clearQueue();
  bool moveActive(const char* raw_user, const char* dir, const char** err_out);
  bool dropActive(const char* raw_user, const char** err_out);
  void handleArcadeTrigger();
  bool isArcadeTurn() const;
  void emitStickTelemetry(const char* event_name = "usb_stick");
  void forceHome();
  void forceEstop();

  // Read-only state for REST / WebSocket / LCD
  GameMode mode() const { return mode_; }
  const char* modeName() const;
  const char* activePlayer() const { return active_player_; }
  uint8_t queueCount() const { return q_count_; }
  const char* queueUser(uint8_t idx) const;
  uint8_t timeLeftSec() const;
  uint32_t totalWins() const { return total_wins_; }
  uint32_t totalPlays() const { return total_plays_; }
  void setIpLabel(const char* ip);

  static void sanitizeUsername(const char* raw, char* out, size_t out_len);
  static void csvSafeField(const char* in, char* out, size_t out_len);

 private:
  void startNextTurn();
  void startArcadeTurnImmediate();
  bool enqueueFrontDedup(const char* user);
  void finishWin();
  void finishMiss();
  void logWinnerCsv(const char* user);
  void syncHud(bool force = false);
  void emitEvent(const char* event_name, const char* user, const char* extra = "");
  void clearWinLatch();

  Stm32Link& link_;
  AppConfig& cfg_;
  EventBroadcastCb broadcast_cb_ = nullptr;
  StickJsonCb stick_json_cb_ = nullptr;

  GameMode mode_ = GameMode::ATTRACT;
  char active_player_[NC_MAX_USER_LEN] = "";
  char last_winner_[NC_MAX_USER_LEN] = "";
  char ip_label_[20] = "AP:192.168.4.1";

  char queue_[NC_MAX_QUEUE][NC_MAX_USER_LEN];
  uint8_t q_head_ = 0;
  uint8_t q_count_ = 0;

  uint32_t turn_deadline_ms_ = 0;
  uint32_t watch_deadline_ms_ = 0;
  uint32_t show_until_ms_ = 0;
  uint32_t last_hud_sync_ms_ = 0;
  uint32_t total_wins_ = 0;
  uint32_t total_plays_ = 0;
  GameMode last_hud_mode_ = GameMode::FAULT;
  uint8_t last_hud_sec_ = 255;

  bool drop_win_armed_ = false;
  bool win_latched_sw_ = false;
  bool release_seen_ = false;
};
