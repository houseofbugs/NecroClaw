#include "game_engine.h"
#include <LittleFS.h>
#include <ctype.h>

GameEngine::GameEngine(Stm32Link& link, AppConfig& cfg) : link_(link), cfg_(cfg) {
  memset(queue_, 0, sizeof(queue_));
}

void GameEngine::begin() {
  mode_ = GameMode::ATTRACT;
  syncHud(true);
}

void GameEngine::sanitizeUsername(const char* raw, char* out, size_t out_len) {
  size_t j = 0;
  for (size_t i = 0; raw && raw[i] && j + 1 < out_len; ++i) {
    unsigned char c = static_cast<unsigned char>(raw[i]);
    if (isalnum(c) || c == '_' || c == '-') {
      out[j++] = static_cast<char>(tolower(c));
    }
  }
  out[j] = '\0';
}

void GameEngine::csvSafeField(const char* in, char* out, size_t out_len) {
  if (out_len < 2) {
    if (out_len == 1) out[0] = '\0';
    return;
  }
  size_t j = 0;
  if (in[0] == '=' || in[0] == '+' || in[0] == '-' || in[0] == '@' ||
      in[0] == '\t' || in[0] == '\r') {
    out[j++] = '\'';
  }
  for (size_t i = 0; in[i] && j + 1 < out_len; ++i) {
    char c = in[i];
    if (c == ',' || c == '"' || c == '\n' || c == '\r') continue;
    out[j++] = c;
  }
  out[j] = '\0';
}

const char* GameEngine::modeName() const {
  switch (mode_) {
    case GameMode::ATTRACT:   return "ATTRACT";
    case GameMode::PLAY:      return "PLAY";
    case GameMode::DROPPING:  return "DROPPING";
    case GameMode::WATCH_WIN: return "WATCH_WIN";
    case GameMode::WIN_SHOW:  return "WIN";
    case GameMode::MISS_SHOW: return "MISS";
    case GameMode::FAULT:     return "FAULT";
  }
  return "ATTRACT";
}

const char* GameEngine::queueUser(uint8_t idx) const {
  if (idx >= q_count_) return "";
  return queue_[(q_head_ + idx) % NC_MAX_QUEUE];
}

uint8_t GameEngine::timeLeftSec() const {
  if (mode_ != GameMode::PLAY) return 0;
  uint32_t now = millis();
  if (now >= turn_deadline_ms_) return 0;
  return static_cast<uint8_t>((turn_deadline_ms_ - now + 999UL) / 1000UL);
}

void GameEngine::setIpLabel(const char* ip) {
  strncpy(ip_label_, ip, sizeof(ip_label_) - 1);
  ip_label_[sizeof(ip_label_) - 1] = '\0';
  syncHud(true);
}

void GameEngine::clearWinLatch() {
  win_latched_sw_ = false;
  drop_win_armed_ = true;
}

void GameEngine::notifyHardwareWinLatch() {
  if (drop_win_armed_) {
    win_latched_sw_ = true;
  }
}

void GameEngine::notifyBackupPc0Win() {
  if (cfg_.use_backup_pc0_win && drop_win_armed_) {
    win_latched_sw_ = true;
  }
}

void GameEngine::notifyDropPhase(const char* phase) {
  if (mode_ == GameMode::DROPPING) {
    if (strcmp(phase, "RELEASING") == 0) {
      // Zero-blind-window: already armed since DROP started; start post-release watch timer
      release_seen_ = true;
      watch_deadline_ms_ = millis() + NC_WIN_WATCH_MS;
      mode_ = GameMode::WATCH_WIN;
      emitEvent("release", active_player_);
    } else if (strcmp(phase, "IDLE") == 0 && !release_seen_) {
      // Cycle aborted cleanly or returned early
      mode_ = GameMode::WATCH_WIN;
      watch_deadline_ms_ = millis() + NC_WIN_WATCH_MS;
    }
  }
}

bool GameEngine::joinQueue(const char* raw_user, int& out_pos) {
  char user[NC_MAX_USER_LEN];
  sanitizeUsername(raw_user, user, sizeof(user));
  if (!user[0]) {
    out_pos = -1;
    return false;
  }
  if (active_player_[0] && strcmp(active_player_, user) == 0) {
    out_pos = 0;
    return false;
  }
  for (uint8_t i = 0; i < q_count_; ++i) {
    if (strcmp(queueUser(i), user) == 0) {
      out_pos = static_cast<int>(i + 1);
      return false;
    }
  }
  if (q_count_ >= NC_MAX_QUEUE) {
    out_pos = -1;
    return false;
  }
  uint8_t slot = static_cast<uint8_t>((q_head_ + q_count_) % NC_MAX_QUEUE);
  strncpy(queue_[slot], user, NC_MAX_USER_LEN - 1);
  queue_[slot][NC_MAX_USER_LEN - 1] = '\0';
  q_count_++;
  out_pos = static_cast<int>(q_count_);
  emitEvent("queue_join", user);
  syncHud(true);
  return true;
}

bool GameEngine::leaveQueue(const char* raw_user) {
  char user[NC_MAX_USER_LEN];
  sanitizeUsername(raw_user, user, sizeof(user));
  if (!user[0]) return false;
  for (uint8_t i = 0; i < q_count_; ++i) {
    uint8_t pos = static_cast<uint8_t>((q_head_ + i) % NC_MAX_QUEUE);
    if (strcmp(queue_[pos], user) == 0) {
      // Shift tail down compactly
      for (uint8_t j = i; j + 1 < q_count_; ++j) {
        uint8_t dst = static_cast<uint8_t>((q_head_ + j) % NC_MAX_QUEUE);
        uint8_t src = static_cast<uint8_t>((q_head_ + j + 1) % NC_MAX_QUEUE);
        memcpy(queue_[dst], queue_[src], NC_MAX_USER_LEN);
      }
      q_count_--;
      emitEvent("queue_leave", user);
      syncHud(true);
      return true;
    }
  }
  return false;
}

void GameEngine::clearQueue() {
  q_head_ = 0;
  q_count_ = 0;
  emitEvent("queue_clear", "");
  syncHud(true);
}

bool GameEngine::moveActive(const char* raw_user, const char* dir, const char** err_out) {
  char user[NC_MAX_USER_LEN];
  sanitizeUsername(raw_user, user, sizeof(user));
  if (mode_ != GameMode::PLAY) {
    *err_out = "not_playing";
    return false;
  }
  if (millis() >= turn_deadline_ms_) {
    *err_out = "turn_expired";
    return false;
  }
  if (strcmp(user, "operator") != 0 && strcmp(user, active_player_) != 0) {
    *err_out = "not_active_player";
    return false;
  }

  float dx = 0.0f, dd = 0.0f;
  if (strcasecmp(dir, "left") == 0) dx = -cfg_.step_mm;
  else if (strcasecmp(dir, "right") == 0) dx = cfg_.step_mm;
  else if (strcasecmp(dir, "forward") == 0) dd = cfg_.step_mm;
  else if (strcasecmp(dir, "back") == 0) dd = -cfg_.step_mm;
  else {
    *err_out = "bad_direction";
    return false;
  }

  link_.sendStep(dx, dd);
  emitEvent("move", active_player_);
  return true;
}

bool GameEngine::dropActive(const char* raw_user, const char** err_out) {
  char user[NC_MAX_USER_LEN];
  sanitizeUsername(raw_user, user, sizeof(user));
  if (mode_ != GameMode::PLAY) {
    *err_out = "not_playing";
    return false;
  }
  if (strcmp(user, "operator") != 0 && strcmp(user, active_player_) != 0) {
    *err_out = "not_active_player";
    return false;
  }
  const Stm32Status& st = link_.status();
  if (!st.can_drop && millis() < turn_deadline_ms_) {
    *err_out = "chute_keepout";
    return false;
  }
  if (!st.can_drop) {
    // Timed out while parked in chute keepout -> move to safe center first
    link_.sendGoto(123.0f, 150.0f);
  }
  link_.sendVel(0.0f, 0.0f);
  clearWinLatch();
  release_seen_ = false;
  mode_ = GameMode::DROPPING;
  total_plays_++;
  watch_deadline_ms_ = millis() + 25000UL;  // fallback safety ceiling
  link_.sendDrop();
  emitEvent("drop", active_player_);
  syncHud(true);
  return true;
}

bool GameEngine::isArcadeTurn() const {
  return mode_ == GameMode::PLAY && strcmp(active_player_, ARCADE_USER) == 0;
}

bool GameEngine::enqueueFrontDedup(const char* user) {
  if (!user || !user[0]) return false;
  if (active_player_[0] && strcmp(active_player_, user) == 0) return false;
  for (uint8_t i = 0; i < q_count_; ++i) {
    if (strcmp(queueUser(i), user) == 0) {
      return false;  // Already queued (deduped)
    }
  }
  if (q_count_ >= NC_MAX_QUEUE) return false;
  q_head_ = static_cast<uint8_t>((q_head_ + NC_MAX_QUEUE - 1) % NC_MAX_QUEUE);
  strncpy(queue_[q_head_], user, NC_MAX_USER_LEN - 1);
  queue_[q_head_][NC_MAX_USER_LEN - 1] = '\0';
  q_count_++;
  emitEvent("queue_join", user);
  syncHud(true);
  return true;
}

void GameEngine::startArcadeTurnImmediate() {
  // Remove any queued duplicate of arcade_stick before activating
  leaveQueue(ARCADE_USER);
  strncpy(active_player_, ARCADE_USER, NC_MAX_USER_LEN - 1);
  active_player_[NC_MAX_USER_LEN - 1] = '\0';
  drop_win_armed_ = false;
  win_latched_sw_ = false;
  release_seen_ = false;
  turn_deadline_ms_ = millis() + static_cast<uint32_t>(cfg_.turn_seconds) * 1000UL;
  mode_ = GameMode::PLAY;
  link_.sendGoto(180.0f, 165.0f);
  emitEvent("turn_start", active_player_);
  syncHud(true);
}

void GameEngine::handleArcadeTrigger() {
  // Second pull while walk-up arcade stick is active -> drop claw!
  if (isArcadeTurn()) {
    const char* err = nullptr;
    dropActive(ARCADE_USER, &err);
    return;
  }

  // Idle (ATTRACT): trigger immediately starts arcade_stick turn (P:ARCADE + COIN SFX)
  if (mode_ == GameMode::ATTRACT) {
    const Stm32Status& st = link_.status();
    if (!st.online || (st.homed && !st.busy)) {
      startArcadeTurnImmediate();
    } else {
      enqueueFrontDedup(ARCADE_USER);
    }
    return;
  }

  // Active online viewer's turn: apply stick policy (queue_respect vs operator_override)
  if (mode_ == GameMode::PLAY) {
    if (cfg_.stick_operator_override) {
      char displaced[NC_MAX_USER_LEN];
      strncpy(displaced, active_player_, sizeof(displaced) - 1);
      displaced[sizeof(displaced) - 1] = '\0';
      active_player_[0] = '\0';
      if (displaced[0] && strcmp(displaced, ARCADE_USER) != 0) {
        enqueueFrontDedup(displaced);
      }
      startArcadeTurnImmediate();
    } else {
      // queue_respect: queue arcade_stick next in line (deduped)
      enqueueFrontDedup(ARCADE_USER);
    }
    return;
  }

  // Mid-drop / result banner: queue next in line (deduped) so walk-up starts right after
  if (mode_ == GameMode::DROPPING || mode_ == GameMode::WATCH_WIN ||
      mode_ == GameMode::WIN_SHOW || mode_ == GameMode::MISS_SHOW) {
    enqueueFrontDedup(ARCADE_USER);
  }
}

void GameEngine::emitStickTelemetry(const char* event_name) {
  emitEvent(event_name ? event_name : "usb_stick", active_player_);
}

void GameEngine::forceHome() {
  drop_win_armed_ = false;
  win_latched_sw_ = false;
  active_player_[0] = '\0';
  mode_ = GameMode::ATTRACT;
  link_.sendHome();
  emitEvent("home", "operator");
  syncHud(true);
}

void GameEngine::forceEstop() {
  drop_win_armed_ = false;
  win_latched_sw_ = false;
  active_player_[0] = '\0';
  mode_ = GameMode::FAULT;
  link_.sendEstop();
  emitEvent("estop", "operator");
  syncHud(true);
}

void GameEngine::startNextTurn() {
  if (q_count_ == 0) return;
  strncpy(active_player_, queue_[q_head_], NC_MAX_USER_LEN - 1);
  active_player_[NC_MAX_USER_LEN - 1] = '\0';
  q_head_ = static_cast<uint8_t>((q_head_ + 1) % NC_MAX_QUEUE);
  q_count_--;
  drop_win_armed_ = false;
  win_latched_sw_ = false;
  release_seen_ = false;
  turn_deadline_ms_ = millis() + static_cast<uint32_t>(cfg_.turn_seconds) * 1000UL;
  mode_ = GameMode::PLAY;
  // Center safely above prize pit (outside chute keepout!)
  link_.sendGoto(180.0f, 165.0f);
  emitEvent("turn_start", active_player_);
  syncHud(true);
}

void GameEngine::finishWin() {
  drop_win_armed_ = false;
  win_latched_sw_ = false;
  total_wins_++;
  strncpy(last_winner_, active_player_, NC_MAX_USER_LEN - 1);
  last_winner_[NC_MAX_USER_LEN - 1] = '\0';
  logWinnerCsv(last_winner_);
  mode_ = GameMode::WIN_SHOW;
  show_until_ms_ = millis() + NC_WIN_HOLD_MS;
  emitEvent("win", last_winner_);
  syncHud(true);
}

void GameEngine::finishMiss() {
  drop_win_armed_ = false;
  win_latched_sw_ = false;
  emitEvent("miss", active_player_);
  active_player_[0] = '\0';
  mode_ = GameMode::MISS_SHOW;
  show_until_ms_ = millis() + NC_MISS_HOLD_MS;
  syncHud(true);
}

void GameEngine::logWinnerCsv(const char* user) {
  char safe[NC_MAX_USER_LEN + 2];
  csvSafeField(user, safe, sizeof(safe));
  if (LittleFS.exists("/winners.csv")) {
    File check = LittleFS.open("/winners.csv", "r");
    size_t sz = check ? check.size() : 0;
    if (check) check.close();
    if (sz >= NC_MAX_WINNERS_BYTES) {
      LittleFS.remove("/winners.csv");
    }
  }
  bool need_hdr = !LittleFS.exists("/winners.csv");
  File f = LittleFS.open("/winners.csv", "a");
  if (!f) return;
  if (need_hdr) f.println("uptime_s,winner,status");
  f.printf("%lu,%s,to_mail\n", static_cast<unsigned long>(millis() / 1000UL), safe);
  f.close();
}

void GameEngine::emitEvent(const char* event_name, const char* user, const char* extra) {
  if (!broadcast_cb_) return;
  char stick_buf[192] = "";
  if (stick_json_cb_) {
    stick_json_cb_(stick_buf, sizeof(stick_buf));
  }
  char json[512];
  snprintf(json, sizeof(json),
           "{\"event\":\"%s\",\"mode\":\"%s\",\"player\":\"%s\",\"queue\":%u,"
           "\"time_left\":%u,\"wins\":%lu,\"plays\":%lu%s%s}",
           event_name, modeName(), user ? user : "", static_cast<unsigned>(q_count_),
           static_cast<unsigned>(timeLeftSec()), static_cast<unsigned long>(total_wins_),
           static_cast<unsigned long>(total_plays_),
           extra ? extra : "",
           stick_buf);
  broadcast_cb_(json);
}

void GameEngine::syncHud(bool force) {
  uint32_t now = millis();
  uint8_t sec = timeLeftSec();
  if (!force && mode_ == last_hud_mode_ && sec == last_hud_sec_ && (now - last_hud_sync_ms_ < 1000UL)) {
    return;
  }
  last_hud_mode_ = mode_;
  last_hud_sec_ = sec;
  last_hud_sync_ms_ = now;
  const char* display_mode = (mode_ == GameMode::DROPPING || mode_ == GameMode::WATCH_WIN) ? "PLAY" : modeName();
  const char* raw_name = (mode_ == GameMode::WIN_SHOW) ? last_winner_ :
                         (active_player_[0] ? active_player_ : "READY");
  const char* display_name = (strcmp(raw_name, ARCADE_USER) == 0) ? "ARCADE" : raw_name;
  link_.sendHud(display_mode, display_name, q_count_, sec, cfg_.turn_seconds, ip_label_);
}

void GameEngine::tick() {
  uint32_t now = millis();

  // Win check fires INSTANTLY during DROPPING or WATCH_WIN!
  if ((mode_ == GameMode::DROPPING || mode_ == GameMode::WATCH_WIN) && win_latched_sw_) {
    finishWin();
    return;
  }

  switch (mode_) {
    case GameMode::ATTRACT:
      if (q_count_ > 0 && link_.status().homed && !link_.status().busy) {
        startNextTurn();
      }
      break;

    case GameMode::PLAY:
      if (now >= turn_deadline_ms_) {
        const char* err = nullptr;
        dropActive("operator", &err);
      }
      break;

    case GameMode::DROPPING:
      if (now >= watch_deadline_ms_) {
        finishMiss();
      }
      break;

    case GameMode::WATCH_WIN:
      if (now >= watch_deadline_ms_) {
        finishMiss();
      }
      break;

    case GameMode::WIN_SHOW:
    case GameMode::MISS_SHOW:
      if (now >= show_until_ms_) {
        active_player_[0] = '\0';
        mode_ = GameMode::ATTRACT;
        syncHud(true);
      }
      break;

    case GameMode::FAULT:
      break;
  }

  syncHud(false);
}
