#include "stm32_link.h"
#include "config.h"

void Stm32Link::begin() {
  Serial2.begin(NC_EZBOARD_BAUD, SERIAL_8N1, NC_EZBOARD_RX_PIN, NC_EZBOARD_TX_PIN);
  rx_len_ = 0;
  sendRaw("PING");
}

void Stm32Link::sendRaw(const char* cmd) {
  Serial2.print(cmd);
  Serial2.print('\n');
}

void Stm32Link::sendHome() { sendRaw("HOME"); }
void Stm32Link::sendDrop() { sendRaw("DROP"); }
void Stm32Link::sendEstop() { sendRaw("ESTOP"); }
void Stm32Link::sendDisarm() { sendRaw("DISARM"); }

void Stm32Link::sendGoto(float x, float d) {
  char buf[48];
  snprintf(buf, sizeof(buf), "GOTO %.1f %.1f", x, d);
  sendRaw(buf);
}

void Stm32Link::sendStep(float dx, float dd) {
  char buf[48];
  snprintf(buf, sizeof(buf), "STEP %.1f %.1f", dx, dd);
  sendRaw(buf);
}

void Stm32Link::sendVel(float vx_mm_s, float vd_mm_s) {
  char buf[48];
  snprintf(buf, sizeof(buf), "VEL %.1f %.1f", vx_mm_s, vd_mm_s);
  sendRaw(buf);
}

void Stm32Link::sendConfig(float drop_mm, uint16_t grip_ma, float step_mm, bool mute, bool arcade_hold) {
  char buf[112];
  snprintf(buf, sizeof(buf), "CFG DROP=%.1f GRIP=%u STEP=%.1f MUTE=%d ARCADE=%d",
           drop_mm, static_cast<unsigned>(grip_ma), step_mm, mute ? 1 : 0, arcade_hold ? 1 : 0);
  sendRaw(buf);
}

void Stm32Link::sendHud(const char* mode, const char* player, uint8_t q_len,
                        uint8_t time_left, uint8_t time_total, const char* ip) {
  char clean_p[24];
  size_t j = 0;
  for (size_t i = 0; player[i] && j + 1 < sizeof(clean_p); ++i) {
    char c = player[i];
    clean_p[j++] = (c == ' ' || c == '\r' || c == '\n') ? '_' : c;
  }
  clean_p[j] = '\0';
  if (j == 0) strncpy(clean_p, "READY", sizeof(clean_p));

  char buf[160];
  snprintf(buf, sizeof(buf), "HUD MODE=%s PLAYER=%s Q=%u T=%u TOTAL=%u IP=%s",
           mode, clean_p, static_cast<unsigned>(q_len),
           static_cast<unsigned>(time_left), static_cast<unsigned>(time_total), ip);
  sendRaw(buf);
}

void Stm32Link::parseKv(const char* src, const char* key, char* out, size_t len) {
  out[0] = '\0';
  size_t klen = strlen(key);
  const char* p = src;
  while (*p) {
    while (*p == ' ') p++;
    if (strncmp(p, key, klen) == 0 && p[klen] == '=') {
      p += klen + 1;
      size_t i = 0;
      while (*p && *p != ' ' && i + 1 < len) out[i++] = *p++;
      out[i] = '\0';
      return;
    }
    while (*p && *p != ' ') p++;
  }
}

void Stm32Link::handleLine(char* line) {
  st_.online = true;
  st_.last_rx_ms = millis();

  if (strncmp(line, "STATUS ", 7) == 0) {
    char v[24];
    const char* a = line + 7;
    parseKv(a, "X", v, sizeof(v));       if (v[0]) st_.x = strtof(v, nullptr);
    parseKv(a, "D", v, sizeof(v));       if (v[0]) st_.d = strtof(v, nullptr);
    parseKv(a, "Y", v, sizeof(v));       if (v[0]) st_.y = strtof(v, nullptr);
    parseKv(a, "E", v, sizeof(v));       if (v[0]) st_.e = strtof(v, nullptr);
    parseKv(a, "HOMED", v, sizeof(v));   if (v[0]) st_.homed = atoi(v) != 0;
    parseKv(a, "BUSY", v, sizeof(v));    if (v[0]) st_.busy = atoi(v) != 0;
    parseKv(a, "CANDROP", v, sizeof(v)); if (v[0]) st_.can_drop = atoi(v) != 0;
    parseKv(a, "STOPX", v, sizeof(v));   if (v[0]) st_.stop_x = atoi(v) != 0;
    parseKv(a, "STOPY", v, sizeof(v));   if (v[0]) st_.stop_y = atoi(v) != 0;
    parseKv(a, "STOPZ", v, sizeof(v));   if (v[0]) st_.stop_z = atoi(v) != 0;
    parseKv(a, "FIL", v, sizeof(v));     if (v[0]) st_.fil = atoi(v) != 0;
    parseKv(a, "MUTE", v, sizeof(v));    if (v[0]) st_.muted = atoi(v) != 0;
    parseKv(a, "ARCADE", v, sizeof(v));  if (v[0]) st_.arcade_hold = atoi(v) != 0;
    parseKv(a, "GRIP", v, sizeof(v));    if (v[0]) st_.grip_ma = static_cast<uint16_t>(atoi(v));
    parseKv(a, "DROP", v, sizeof(v));    if (v[0]) st_.drop_mm = strtof(v, nullptr);
    parseKv(a, "PHASE", v, sizeof(v));   if (v[0]) { strncpy(st_.phase, v, sizeof(st_.phase) - 1); st_.phase[sizeof(st_.phase) - 1] = '\0'; }
  } else if (strncmp(line, "EVENT DROP_PHASE ", 17) == 0) {
    strncpy(st_.phase, line + 17, sizeof(st_.phase) - 1);
    st_.phase[sizeof(st_.phase) - 1] = '\0';
    if (phase_cb_) phase_cb_(st_.phase);
  } else if (strcmp(line, "EVENT WIN_SENSOR_PC0") == 0) {
    if (backup_win_cb_) backup_win_cb_();
  }
}

void Stm32Link::tick() {
  while (Serial2.available()) {
    char c = static_cast<char>(Serial2.read());
    if (c == '\r') continue;
    if (c == '\n') {
      rx_buf_[rx_len_] = '\0';
      if (rx_len_ > 0) handleLine(rx_buf_);
      rx_len_ = 0;
    } else if (rx_len_ + 1 < sizeof(rx_buf_)) {
      rx_buf_[rx_len_++] = c;
    }
  }

  uint32_t now = millis();
  if (now - last_poll_ms_ >= 250) {
    last_poll_ms_ = now;
    sendRaw("STATUS");
  }
  if (st_.online && (now - st_.last_rx_ms > 3000)) {
    st_.online = false;
  }
}
