/**
 * NecroClaw by TH3D Studio — Custom EZBoard V2 (STM32F405RGT6) Controller
 *
 * Interfaces:
 *   - Header N (USART1 PA9/PA10, 115200 baud): ESP32-WROOM-32 Wi-Fi appliance
 *   - Mini-USB CDC (SerialUSB, 115200 baud):   Bench diagnostics & manual control
 *   - EXP1 header (ST7920 12864 LCD + encoder + piezo beeper)
 *
 * Line Protocol (Header N & USB):
 *   PING | STATUS | HOME | GOTO X D | STEP DX DD | VEL VX VD | DROP | ESTOP | DISARM
 *   CLAW OPEN|CLOSE | HOIST Y
 *   CFG DROP=<mm> GRIP=<ma> STEP=<mm> SG=<0..255> MUTE=<0|1> RGB=<0|1> ARCADE=<0|1>
 *   HUD MODE=<ATTRACT|PLAY|WIN|MISS|FAULT> PLAYER=<name> Q=<n> T=<sec> TOTAL=<sec> IP=<ip>
 */
#include <Arduino.h>
#include "arcade_ui.h"
#include "ezboard_pins.h"
#include "motion_engine.h"
#include "tmc2209_uart.h"

namespace {
Tmc2209Bus g_tmc(NC_TMC_RX_PIN, NC_TMC_TX_PIN, NC_TMC_BAUD);
MotionEngine g_motion(g_tmc);
ArcadeUI g_ui(g_motion);
HardwareSerial g_esp(NC_ESP_RX_PIN, NC_ESP_TX_PIN);

char g_esp_buf[192];
size_t g_esp_len = 0;
char g_usb_buf[192];
size_t g_usb_len = 0;
uint32_t g_last_esp_rx = 0;
bool g_last_win_pin = true;

void sendLine(Stream& out, const char* msg) {
  out.println(msg);
}

void onDropPhase(DropPhase phase) {
  char buf[48];
  snprintf(buf, sizeof(buf), "EVENT DROP_PHASE %s", g_motion.dropPhaseName());
  sendLine(g_esp, buf);
  if (phase == DropPhase::LOWERING) g_ui.playSfx(SfxType::DROP);
}

void sendStatus(Stream& out) {
  char buf[224];
  snprintf(
      buf, sizeof(buf),
      "STATUS X=%.2f D=%.2f Y=%.2f E=%.2f HOMED=%d BUSY=%d PHASE=%s "
      "CANDROP=%d STOPX=%d STOPY=%d STOPZ=%d FIL=%d GRIP=%u DROP=%.1f MUTE=%d ARCADE=%d",
      g_motion.posX(), g_motion.posZ(), g_motion.posY(), g_motion.posE(),
      g_motion.isHomed() ? 1 : 0,
      g_motion.isBusy() ? 1 : 0,
      g_motion.dropPhaseName(),
      g_motion.canDrop() ? 1 : 0,
      g_motion.readEndstop(Axis::X) ? 1 : 0,
      g_motion.readEndstop(Axis::Y) ? 1 : 0,
      g_motion.readEndstop(Axis::Z) ? 1 : 0,
      g_motion.readBackupWinSwitch() ? 1 : 0,
      g_motion.config().grip_ma,
      g_motion.config().drop_depth_mm,
      g_motion.config().buzzer_muted ? 1 : 0,
      g_motion.config().arcade_hold ? 1 : 0);
  sendLine(out, buf);
}

void parseKv(const char* args, const char* key, char* out, size_t out_len) {
  out[0] = '\0';
  size_t klen = strlen(key);
  const char* p = args;
  while (*p) {
    while (*p == ' ') p++;
    if (strncmp(p, key, klen) == 0 && p[klen] == '=') {
      p += klen + 1;
      size_t i = 0;
      while (*p && *p != ' ' && i + 1 < out_len) out[i++] = *p++;
      out[i] = '\0';
      return;
    }
    while (*p && *p != ' ') p++;
  }
}

void handleCommand(char* line, Stream& out, bool from_esp) {
  if (from_esp) {
    g_last_esp_rx = millis();
    g_ui.hud().esp_online = true;
  }
  while (*line == ' ' || *line == '\t') line++;
  if (!*line) return;

  // Strip optional *XX checksum suffix
  char* star = strchr(line, '*');
  if (star) *star = '\0';

  if (strcasecmp(line, "PING") == 0) {
    sendLine(out, "OK PONG NECROCLAW_STM32 v1.0");
  } else if (strcasecmp(line, "STATUS") == 0 || strcasecmp(line, "M114") == 0) {
    sendStatus(out);
  } else if (strcasecmp(line, "HOME") == 0 || strncasecmp(line, "G28", 3) == 0) {
    g_motion.startHomeAll();
    sendLine(out, "OK HOMING");
  } else if (strncasecmp(line, "GOTO ", 5) == 0) {
    float x = 0, d = 0;
    if (sscanf(line + 5, "%f %f", &x, &d) == 2 && g_motion.moveTo(x, d)) {
      sendLine(out, "OK GOTO");
    } else {
      sendLine(out, "ERR GOTO_BLOCKED");
    }
  } else if (strncasecmp(line, "STEP ", 5) == 0) {
    float dx = 0, dd = 0;
    if (sscanf(line + 5, "%f %f", &dx, &dd) == 2 && g_motion.stepXY(dx, dd)) {
      sendLine(out, "OK STEP");
    } else {
      sendLine(out, "ERR STEP_BLOCKED");
    }
  } else if (strncasecmp(line, "VEL ", 4) == 0) {
    float vx = 0, vd = 0;
    if (sscanf(line + 4, "%f %f", &vx, &vd) == 2 && g_motion.setVelocity(vx, vd)) {
      sendLine(out, "OK VEL");
    } else {
      sendLine(out, "ERR VEL_BLOCKED");
    }
  } else if (strcasecmp(line, "DROP") == 0) {
    if (g_motion.startDropCycle()) {
      sendLine(out, "OK DROP");
    } else {
      sendLine(out, "ERR DROP_BLOCKED");
    }
  } else if (strncasecmp(line, "HOIST ", 6) == 0) {
    float y = strtof(line + 6, nullptr);
    sendLine(out, g_motion.moveHoist(y) ? "OK HOIST" : "ERR HOIST");
  } else if (strcasecmp(line, "CLAW OPEN") == 0) {
    g_motion.moveClaw(0.0f, false);
    sendLine(out, "OK CLAW_OPEN");
  } else if (strcasecmp(line, "CLAW CLOSE") == 0) {
    g_motion.moveClaw(NC_E_MAX_MM, true);
    sendLine(out, "OK CLAW_CLOSE");
  } else if (strcasecmp(line, "ESTOP") == 0 || strcasecmp(line, "M112") == 0) {
    g_motion.emergencyStop();
    g_ui.setMode(HudMode::FAULT);
    sendLine(out, "OK ESTOP_HOLD");
  } else if (strcasecmp(line, "DISARM") == 0 || strcasecmp(line, "M18") == 0) {
    g_motion.disarmAll();
    g_ui.setMode(HudMode::FAULT);
    sendLine(out, "OK DISARMED");
  } else if (strncasecmp(line, "CFG ", 4) == 0) {
    char v[24];
    MachineConfig& c = g_motion.config();
    parseKv(line + 4, "DROP", v, sizeof(v)); if (v[0]) c.drop_depth_mm = constrain(strtof(v, nullptr), 20.0f, NC_Y_MAX_MM);
    parseKv(line + 4, "GRIP", v, sizeof(v)); if (v[0]) c.grip_ma = static_cast<uint16_t>(constrain(atoi(v), 250, 950));
    parseKv(line + 4, "STEP", v, sizeof(v)); if (v[0]) c.step_mm = constrain(strtof(v, nullptr), 5.0f, 60.0f);
    parseKv(line + 4, "SG", v, sizeof(v));   if (v[0]) c.claw_sgthrs = static_cast<uint16_t>(constrain(atoi(v), 10, 255));
    parseKv(line + 4, "MUTE", v, sizeof(v));   if (v[0]) c.buzzer_muted = atoi(v) != 0;
    parseKv(line + 4, "RGB", v, sizeof(v));    if (v[0]) c.rgb_enabled = atoi(v) != 0;
    parseKv(line + 4, "ARCADE", v, sizeof(v)); if (v[0]) c.arcade_hold = atoi(v) != 0;
    g_motion.applyDriverConfig();
    sendLine(out, "OK CFG");
  } else if (strncasecmp(line, "HUD ", 4) == 0) {
    char v[32];
    HudState& h = g_ui.hud();
    parseKv(line + 4, "PLAYER", v, sizeof(v)); if (v[0]) { strncpy(h.player, v, sizeof(h.player) - 1); h.player[sizeof(h.player) - 1] = '\0'; }
    parseKv(line + 4, "IP", v, sizeof(v));     if (v[0]) { strncpy(h.ip, v, sizeof(h.ip) - 1); h.ip[sizeof(h.ip) - 1] = '\0'; }
    parseKv(line + 4, "Q", v, sizeof(v));      if (v[0]) h.queue_len = static_cast<uint8_t>(atoi(v));
    parseKv(line + 4, "T", v, sizeof(v));      if (v[0]) h.time_left = static_cast<uint8_t>(atoi(v));
    parseKv(line + 4, "TOTAL", v, sizeof(v));  if (v[0]) h.time_total = static_cast<uint8_t>(atoi(v));
    parseKv(line + 4, "MODE", v, sizeof(v));
    if (v[0]) {
      if (strcasecmp(v, "ATTRACT") == 0) g_ui.setMode(HudMode::ATTRACT);
      else if (strcasecmp(v, "PLAY") == 0) g_ui.setMode(HudMode::PLAY);
      else if (strcasecmp(v, "WIN") == 0) g_ui.setMode(HudMode::WIN, 4000);
      else if (strcasecmp(v, "MISS") == 0) g_ui.setMode(HudMode::MISS, 2800);
      else if (strcasecmp(v, "FAULT") == 0) g_ui.setMode(HudMode::FAULT);
    }
    sendLine(out, "OK HUD");
  } else {
    sendLine(out, "ERR UNKNOWN");
  }
}

void pollSerial(Stream& s, char* buf, size_t& len, size_t cap, bool from_esp) {
  while (s.available()) {
    char c = static_cast<char>(s.read());
    if (c == '\r') continue;
    if (c == '\n') {
      buf[len] = '\0';
      handleCommand(buf, s, from_esp);
      len = 0;
    } else if (len + 1 < cap) {
      buf[len++] = c;
    }
  }
}
}  // namespace

void setup() {
  Serial.begin(115200);
  g_esp.begin(NC_ESP_BAUD);
  g_motion.setPhaseCallback(onDropPhase);
  g_motion.begin();
  g_ui.begin();
  sendLine(g_esp, "EVENT BOOT NECROCLAW_STM32 v1.0");
}

void loop() {
  pollSerial(g_esp, g_esp_buf, g_esp_len, sizeof(g_esp_buf), true);
  pollSerial(Serial, g_usb_buf, g_usb_len, sizeof(g_usb_buf), false);

  // Backup prize-switch edge detect on FIL. SENSOR header (PC0)
  bool win_pin = g_motion.readBackupWinSwitch();
  if (!g_last_win_pin && win_pin) {
    sendLine(g_esp, "EVENT WIN_SENSOR_PC0");
  }
  g_last_win_pin = win_pin;

  // Mark ESP offline if silent for >5 s
  if (g_ui.hud().esp_online && (millis() - g_last_esp_rx > 5000)) {
    g_ui.hud().esp_online = false;
  }

  g_motion.tick();
  g_ui.tick();
}
