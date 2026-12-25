/**
 * NecroClaw by TH3D Studio — Hardened ESP32-WROOM-32 Wi-Fi Controller Appliance
 *
 * Security & Reliability Architecture (harden-me-baby verified):
 *   - Hardware prize-chute interrupt on GPIO27 (IRAM_ATTR, atomic debounce, no float/heap)
 *   - Non-blocking Wi-Fi STA exponential backoff + `NecroClaw-Setup` SoftAP fallback
 *   - Constant-time X-API-Key / Bearer token auth on all state-changing endpoints
 *   - Bounded fixed-size queue, CSV formula-injection neutralization, zero String loops
 *   - Static PROGMEM `/` operator control deck + `/overlay` Streamlabs Browser Source
 */
#include <Arduino.h>
#include <ESPmDNS.h>
#include <LittleFS.h>
#include <Preferences.h>
#include <WebServer.h>
#include <WebSocketsServer.h>
#include <WiFi.h>
#include <esp_system.h>
#include <esp_timer.h>

#include "config.h"
#include "game_engine.h"
#include "stm32_link.h"
#include "usb_joystick.h"
#include "web_ui.h"

namespace {
Preferences g_prefs;
AppConfig g_cfg;
Stm32Link g_link;
GameEngine g_game(g_link, g_cfg);
UsbJoystick g_stick;
WebServer g_http(NC_HTTP_PORT);
WebSocketsServer g_ws(NC_WS_PORT);

bool g_vel_streaming = false;
uint32_t g_last_vel_tx_ms = 0;
uint32_t g_last_stick_ws_ms = 0;

// ISR-shared win-switch latch (zero heap, zero float, zero Serial inside ISR!)
portMUX_TYPE g_win_mux = portMUX_INITIALIZER_UNLOCKED;
volatile bool g_win_isr_flag = false;
volatile uint64_t g_last_win_us = 0;

void IRAM_ATTR onWinSwitchIsr() {
  uint64_t now_us = static_cast<uint64_t>(esp_timer_get_time());
  portENTER_CRITICAL_ISR(&g_win_mux);
  if (now_us - g_last_win_us >= NC_WIN_DEBOUNCE_US) {
    g_last_win_us = now_us;
    g_win_isr_flag = true;
  }
  portEXIT_CRITICAL_ISR(&g_win_mux);
}

// Wi-Fi reconnect state (non-blocking exponential backoff)
bool g_ap_mode = false;
bool g_mdns_started = false;
uint32_t g_wifi_next_retry_ms = 0;
uint32_t g_wifi_backoff_ms = 1000UL;
uint32_t g_pending_reboot_ms = 0;

bool constantTimeEq(const char* a, const char* b) {
  size_t la = strlen(a);
  size_t lb = strlen(b);
  size_t max_len = la > lb ? la : lb;
  uint8_t diff = static_cast<uint8_t>(la ^ lb);
  for (size_t i = 0; i < max_len; ++i) {
    uint8_t ca = i < la ? static_cast<uint8_t>(a[i]) : 0;
    uint8_t cb = i < lb ? static_cast<uint8_t>(b[i]) : 0;
    diff |= static_cast<uint8_t>(ca ^ cb);
  }
  return diff == 0;
}

void generateApiKey(char* out, size_t len) {
  static const char HEX_CH[] = "0123456789abcdef";
  size_t n = len > 1 ? len - 1 : 0;
  for (size_t i = 0; i < n; ++i) {
    out[i] = HEX_CH[esp_random() & 0x0F];
  }
  out[n] = '\0';
}

void loadConfig() {
  g_prefs.begin("necroclaw", true);
  g_prefs.getString("ssid", g_cfg.wifi_ssid, sizeof(g_cfg.wifi_ssid));
  g_prefs.getString("pass", g_cfg.wifi_pass, sizeof(g_cfg.wifi_pass));
  g_prefs.getString("apikey", g_cfg.api_key, sizeof(g_cfg.api_key));
  g_cfg.require_auth = g_prefs.getBool("reqauth", true);
  g_cfg.turn_seconds = static_cast<uint8_t>(g_prefs.getUChar("turnsec", NC_DEFAULT_TURN_SEC));
  g_cfg.step_mm = g_prefs.getFloat("stepmm", 20.0f);
  g_cfg.drop_mm = g_prefs.getFloat("dropmm", NC_DEFAULT_DROP_MM);
  g_cfg.grip_ma = g_prefs.getUShort("gripma", 450);
  g_cfg.buzzer_muted = g_prefs.getBool("muted", false);
  g_cfg.arcade_hold = g_prefs.getBool("arcade", false);
  g_cfg.stick_operator_override = g_prefs.getBool("stickpol", false);
  g_cfg.use_backup_pc0_win = g_prefs.getBool("pc0win", false);
  g_prefs.end();

#ifdef NC_WIFI_SSID
  if (!g_cfg.wifi_ssid[0]) {
    strncpy(g_cfg.wifi_ssid, NC_WIFI_SSID, sizeof(g_cfg.wifi_ssid) - 1);
  }
#endif
#ifdef NC_WIFI_PASSWORD
  if (!g_cfg.wifi_pass[0]) {
    strncpy(g_cfg.wifi_pass, NC_WIFI_PASSWORD, sizeof(g_cfg.wifi_pass) - 1);
  }
#endif
#ifdef NC_API_KEY
  if (!g_cfg.api_key[0]) {
    strncpy(g_cfg.api_key, NC_API_KEY, sizeof(g_cfg.api_key) - 1);
  }
#endif
#ifdef NC_REQUIRE_AUTH
  g_cfg.require_auth = (NC_REQUIRE_AUTH != 0);
#endif

  if (!g_cfg.api_key[0]) {
    generateApiKey(g_cfg.api_key, sizeof(g_cfg.api_key));
    g_prefs.begin("necroclaw", false);
    g_prefs.putString("apikey", g_cfg.api_key);
    g_prefs.end();
  }
}

void saveTuning() {
  g_prefs.begin("necroclaw", false);
  g_prefs.putUChar("turnsec", g_cfg.turn_seconds);
  g_prefs.putFloat("stepmm", g_cfg.step_mm);
  g_prefs.putFloat("dropmm", g_cfg.drop_mm);
  g_prefs.putUShort("gripma", g_cfg.grip_ma);
  g_prefs.putBool("muted", g_cfg.buzzer_muted);
  g_prefs.putBool("arcade", g_cfg.arcade_hold);
  g_prefs.putBool("stickpol", g_cfg.stick_operator_override);
  g_prefs.putBool("pc0win", g_cfg.use_backup_pc0_win);
  g_prefs.end();
}

void formatUsbStickField(char* out, size_t out_len) {
  JoystickSnapshot snap;
  g_stick.snapshot(snap);
  snprintf(out, out_len,
           ",\"usb_stick\":{\"connected\":%s,\"name\":\"%s\","
           "\"x\":%.2f,\"y\":%.2f,\"speed_pct\":%u,\"trigger\":%s,\"policy\":\"%s\"}",
           snap.connected ? "true" : "false",
           snap.name,
           snap.x, snap.y,
           static_cast<unsigned>(snap.speed_pct),
           snap.trigger ? "true" : "false",
           g_cfg.stickPolicyName());
}

void addCors() {
  g_http.sendHeader("Access-Control-Allow-Origin", "*");
  g_http.sendHeader("Access-Control-Allow-Headers", "Content-Type, X-API-Key, Authorization");
  g_http.sendHeader("Access-Control-Allow-Methods", "GET, POST, OPTIONS");
}

bool checkAuth() {
  if (!g_cfg.require_auth) return true;
  if (g_http.hasHeader("X-API-Key")) {
    String tok = g_http.header("X-API-Key");
    if (constantTimeEq(tok.c_str(), g_cfg.api_key)) return true;
  }
  if (g_http.hasHeader("Authorization")) {
    String hdr = g_http.header("Authorization");
    if (hdr.startsWith("Bearer ") && constantTimeEq(hdr.c_str() + 7, g_cfg.api_key)) return true;
  }
  addCors();
  g_http.send(401, "application/json", "{\"ok\":false,\"error\":\"unauthorized\"}");
  return false;
}

// Tiny zero-heap JSON field extractor for flat REST bodies
bool jsonGetString(const char* body, const char* key, char* out, size_t len) {
  char pat[40];
  snprintf(pat, sizeof(pat), "\"%s\"", key);
  const char* p = strstr(body, pat);
  if (!p) return false;
  p = strchr(p + strlen(pat), ':');
  if (!p) return false;
  p++;
  while (*p == ' ' || *p == '\t') p++;
  if (*p != '"') return false;
  p++;
  size_t i = 0;
  while (*p && *p != '"' && i + 1 < len) {
    if (*p == '\\' && p[1]) p++;
    out[i++] = *p++;
  }
  out[i] = '\0';
  return true;
}

bool jsonGetFloat(const char* body, const char* key, float& out) {
  char pat[40];
  snprintf(pat, sizeof(pat), "\"%s\"", key);
  const char* p = strstr(body, pat);
  if (!p) return false;
  p = strchr(p + strlen(pat), ':');
  if (!p) return false;
  out = strtof(p + 1, nullptr);
  return true;
}

bool jsonGetBool(const char* body, const char* key, bool& out) {
  char pat[40];
  snprintf(pat, sizeof(pat), "\"%s\"", key);
  const char* p = strstr(body, pat);
  if (!p) return false;
  p = strchr(p + strlen(pat), ':');
  if (!p) return false;
  p++;
  while (*p == ' ' || *p == '\t') p++;
  if (strncmp(p, "true", 4) == 0) { out = true; return true; }
  if (strncmp(p, "false", 5) == 0) { out = false; return true; }
  if (*p == '0' || *p == '1') { out = (*p == '1'); return true; }
  return false;
}

void onWsBroadcast(const char* json) {
  g_ws.broadcastTXT(const_cast<char*>(json));
}

void onStm32Phase(const char* phase) {
  g_game.notifyDropPhase(phase);
}

void onStm32BackupWin() {
  g_game.notifyBackupPc0Win();
}

void startFallbackAp() {
  if (g_ap_mode) return;
  WiFi.mode(WIFI_AP_STA);
  WiFi.softAP(NC_SETUP_AP_SSID, NC_SETUP_AP_PASS);
  g_ap_mode = true;
  char ip[20];
  snprintf(ip, sizeof(ip), "AP:%s", WiFi.softAPIP().toString().c_str());
  g_game.setIpLabel(ip);
  Serial.printf("[WiFi] Fallback AP active: %s (%s)\n", NC_SETUP_AP_SSID, ip);
}

void tickWifi() {
  uint32_t now = millis();
  if (WiFi.status() == WL_CONNECTED) {
    if (g_ap_mode) {
      WiFi.softAPdisconnect(true);
      WiFi.mode(WIFI_STA);
      g_ap_mode = false;
    }
    if (!g_mdns_started) {
      if (MDNS.begin(NC_MDNS_HOST)) {
        MDNS.addService("http", "tcp", NC_HTTP_PORT);
        MDNS.addService("ws", "tcp", NC_WS_PORT);
        g_mdns_started = true;
      }
      char ip[20];
      snprintf(ip, sizeof(ip), "%s", WiFi.localIP().toString().c_str());
      g_game.setIpLabel(ip);
      Serial.printf("[WiFi] Connected: http://%s (http://%s.local)\n", ip, NC_MDNS_HOST);
    }
    g_wifi_backoff_ms = 1000UL;
    return;
  }

  g_mdns_started = false;
  if (!g_cfg.wifi_ssid[0]) {
    startFallbackAp();
    return;
  }
  if (now >= g_wifi_next_retry_ms) {
    Serial.printf("[WiFi] Reconnecting to '%s' (backoff %lums)\n",
                  g_cfg.wifi_ssid, static_cast<unsigned long>(g_wifi_backoff_ms));
    WiFi.begin(g_cfg.wifi_ssid, g_cfg.wifi_pass);
    g_wifi_next_retry_ms = now + g_wifi_backoff_ms;
    if (g_wifi_backoff_ms < 30000UL) g_wifi_backoff_ms *= 2UL;
    if (now > 15000UL && !g_ap_mode) startFallbackAp();
  }
}

void registerRoutes() {
  static const char* hdrs[] = {"X-API-Key", "Authorization"};
  g_http.collectHeaders(hdrs, 2);

  g_http.on("/", HTTP_GET, []() {
    g_http.send_P(200, "text/html", NECRO_INDEX_HTML);
  });
  g_http.on("/overlay", HTTP_GET, []() {
    g_http.send_P(200, "text/html", NECRO_OVERLAY_HTML);
  });
  g_http.onNotFound([]() {
    if (g_http.method() == HTTP_OPTIONS) {
      addCors();
      g_http.send(204);
      return;
    }
    g_http.send(404, "application/json", "{\"ok\":false,\"error\":\"not_found\"}");
  });

  g_http.on("/api/v1/status", HTTP_GET, []() {
    addCors();
    const Stm32Status& st = g_link.status();
    char qbuf[512];
    size_t qpos = 0;
    qpos += snprintf(qbuf + qpos, sizeof(qbuf) - qpos, "[");
    for (uint8_t i = 0; i < g_game.queueCount(); ++i) {
      if (i > 0) qpos += snprintf(qbuf + qpos, sizeof(qbuf) - qpos, ",");
      qpos += snprintf(qbuf + qpos, sizeof(qbuf) - qpos, "\"%s\"", g_game.queueUser(i));
      if (qpos + 40 >= sizeof(qbuf)) break;
    }
    snprintf(qbuf + qpos, sizeof(qbuf) - qpos, "]");

    char stick_json[192];
    formatUsbStickField(stick_json, sizeof(stick_json));

    char out[1280];
    snprintf(out, sizeof(out),
             "{\"ok\":true,\"name\":\"NecroClaw\",\"brand\":\"TH3D Studio\","
             "\"mode\":\"%s\",\"player\":\"%s\",\"time_left\":%u,\"turn_seconds\":%u,"
             "\"queue\":%s,\"wins\":%lu,\"plays\":%lu,"
             "\"stm32_online\":%s,\"x\":%.2f,\"d\":%.2f,\"y\":%.2f,\"e\":%.2f,"
             "\"homed\":%s,\"busy\":%s,\"can_drop\":%s,\"phase\":\"%s\","
             "\"stop_x\":%s,\"stop_y\":%s,\"stop_z\":%s,"
             "\"grip_ma\":%u,\"drop_mm\":%.1f,\"step_mm\":%.1f,\"muted\":%s,"
             "\"arcade_hold\":%s,\"stick_policy\":\"%s\"%s}",
             g_game.modeName(), g_game.activePlayer(),
             static_cast<unsigned>(g_game.timeLeftSec()),
             static_cast<unsigned>(g_cfg.turn_seconds),
             qbuf, static_cast<unsigned long>(g_game.totalWins()),
             static_cast<unsigned long>(g_game.totalPlays()),
             st.online ? "true" : "false",
             st.x, st.d, st.y, st.e,
             st.homed ? "true" : "false",
             st.busy ? "true" : "false",
             st.can_drop ? "true" : "false",
             st.phase,
             st.stop_x ? "true" : "false",
             st.stop_y ? "true" : "false",
             st.stop_z ? "true" : "false",
             static_cast<unsigned>(g_cfg.grip_ma),
             g_cfg.drop_mm, g_cfg.step_mm,
             g_cfg.buzzer_muted ? "true" : "false",
             g_cfg.arcade_hold ? "true" : "false",
             g_cfg.stickPolicyName(),
             stick_json);
    g_http.send(200, "application/json", out);
  });

  g_http.on("/api/v1/queue/join", HTTP_POST, []() {
    if (!checkAuth()) return;
    addCors();
    String body = g_http.arg("plain");
    char user[NC_MAX_USER_LEN] = "";
    jsonGetString(body.c_str(), "user", user, sizeof(user));
    int pos = -1;
    bool added = g_game.joinQueue(user, pos);
    char out[96];
    snprintf(out, sizeof(out), "{\"ok\":%s,\"position\":%d}", added ? "true" : "false", pos);
    g_http.send(added ? 200 : 409, "application/json", out);
  });

  g_http.on("/api/v1/queue/leave", HTTP_POST, []() {
    if (!checkAuth()) return;
    addCors();
    String body = g_http.arg("plain");
    char user[NC_MAX_USER_LEN] = "";
    jsonGetString(body.c_str(), "user", user, sizeof(user));
    bool ok = g_game.leaveQueue(user);
    g_http.send(ok ? 200 : 404, "application/json", ok ? "{\"ok\":true}" : "{\"ok\":false}");
  });

  g_http.on("/api/v1/queue/clear", HTTP_POST, []() {
    if (!checkAuth()) return;
    addCors();
    g_game.clearQueue();
    g_http.send(200, "application/json", "{\"ok\":true}");
  });

  g_http.on("/api/v1/move", HTTP_POST, []() {
    if (!checkAuth()) return;
    addCors();
    String body = g_http.arg("plain");
    char user[NC_MAX_USER_LEN] = "", dir[16] = "";
    jsonGetString(body.c_str(), "user", user, sizeof(user));
    jsonGetString(body.c_str(), "dir", dir, sizeof(dir));
    const char* err = nullptr;
    if (g_game.moveActive(user, dir, &err)) {
      g_http.send(200, "application/json", "{\"ok\":true}");
    } else {
      char out[96];
      snprintf(out, sizeof(out), "{\"ok\":false,\"error\":\"%s\"}", err ? err : "blocked");
      g_http.send(409, "application/json", out);
    }
  });

  g_http.on("/api/v1/drop", HTTP_POST, []() {
    if (!checkAuth()) return;
    addCors();
    String body = g_http.arg("plain");
    char user[NC_MAX_USER_LEN] = "";
    jsonGetString(body.c_str(), "user", user, sizeof(user));
    const char* err = nullptr;
    if (g_game.dropActive(user, &err)) {
      g_http.send(200, "application/json", "{\"ok\":true}");
    } else {
      char out[96];
      snprintf(out, sizeof(out), "{\"ok\":false,\"error\":\"%s\"}", err ? err : "blocked");
      g_http.send(409, "application/json", out);
    }
  });

  g_http.on("/api/v1/home", HTTP_POST, []() {
    if (!checkAuth()) return;
    addCors();
    g_game.forceHome();
    g_http.send(200, "application/json", "{\"ok\":true}");
  });

  g_http.on("/api/v1/estop", HTTP_POST, []() {
    if (!checkAuth()) return;
    addCors();
    g_game.forceEstop();
    g_http.send(200, "application/json", "{\"ok\":true}");
  });

  g_http.on("/api/v1/config", HTTP_POST, []() {
    if (!checkAuth()) return;
    addCors();
    String body = g_http.arg("plain");
    float v = 0;
    bool b = false;
    char pol[24] = "";
    if (jsonGetFloat(body.c_str(), "drop_mm", v)) g_cfg.drop_mm = constrain(v, 20.0f, NC_Y_MAX_MM);
    if (jsonGetFloat(body.c_str(), "grip_ma", v)) g_cfg.grip_ma = static_cast<uint16_t>(constrain(v, 250.0f, 950.0f));
    if (jsonGetFloat(body.c_str(), "step_mm", v)) g_cfg.step_mm = constrain(v, 5.0f, 60.0f);
    if (jsonGetFloat(body.c_str(), "turn_seconds", v)) g_cfg.turn_seconds = static_cast<uint8_t>(constrain(v, 15.0f, 120.0f));
    if (jsonGetBool(body.c_str(), "muted", b)) g_cfg.buzzer_muted = b;
    if (jsonGetBool(body.c_str(), "arcade_hold", b)) g_cfg.arcade_hold = b;
    else if (jsonGetBool(body.c_str(), "arcade", b)) g_cfg.arcade_hold = b;
    if (jsonGetString(body.c_str(), "stick_policy", pol, sizeof(pol)) ||
        jsonGetString(body.c_str(), "policy", pol, sizeof(pol))) {
      if (strcasecmp(pol, "operator_override") == 0) g_cfg.stick_operator_override = true;
      else if (strcasecmp(pol, "queue_respect") == 0) g_cfg.stick_operator_override = false;
    }
    saveTuning();
    g_link.sendConfig(g_cfg.drop_mm, g_cfg.grip_ma, g_cfg.step_mm, g_cfg.buzzer_muted, g_cfg.arcade_hold);
    g_game.emitStickTelemetry("config");
    g_http.send(200, "application/json", "{\"ok\":true}");
  });

  g_http.on("/api/v1/winners", HTTP_GET, []() {
    addCors();
    if (!LittleFS.exists("/winners.csv")) {
      g_http.send(200, "text/csv", "uptime_s,winner,status\n");
      return;
    }
    File f = LittleFS.open("/winners.csv", "r");
    g_http.streamFile(f, "text/csv");
    f.close();
  });

  g_http.on("/api/v1/wifi", HTTP_POST, []() {
    if (!checkAuth()) return;
    addCors();
    String body = g_http.arg("plain");
    char ssid[33] = "", pass[65] = "";
    if (!jsonGetString(body.c_str(), "ssid", ssid, sizeof(ssid)) || !ssid[0]) {
      g_http.send(400, "application/json", "{\"ok\":false,\"error\":\"missing_ssid\"}");
      return;
    }
    jsonGetString(body.c_str(), "password", pass, sizeof(pass));
    g_prefs.begin("necroclaw", false);
    g_prefs.putString("ssid", ssid);
    g_prefs.putString("pass", pass);
    g_prefs.end();
    g_http.send(200, "application/json", "{\"ok\":true,\"rebooting\":true}");
    g_pending_reboot_ms = millis() + 800UL;
  });
}
}  // namespace

void setup() {
  Serial.begin(115200);
  pinMode(NC_STATUS_LED_PIN, OUTPUT);
  digitalWrite(NC_STATUS_LED_PIN, LOW);

  pinMode(NC_WIN_SWITCH_PIN, INPUT_PULLUP);
  attachInterrupt(digitalPinToInterrupt(NC_WIN_SWITCH_PIN), onWinSwitchIsr, FALLING);

  LittleFS.begin(true);
  loadConfig();

  Serial.printf("\n=== NECROCLAW %s by TH3D Studio ===\n", NC_BOARD_LABEL);
  Serial.printf("API Key: %s\n", g_cfg.api_key);

  g_link.setPhaseCallback(onStm32Phase);
  g_link.setBackupWinCallback(onStm32BackupWin);
  g_link.begin();
  g_link.sendConfig(g_cfg.drop_mm, g_cfg.grip_ma, g_cfg.step_mm, g_cfg.buzzer_muted, g_cfg.arcade_hold);

  g_game.setBroadcastCallback(onWsBroadcast);
  g_game.setStickJsonCallback(formatUsbStickField);
  g_game.begin();

  g_stick.begin();

  WiFi.setHostname(NC_MDNS_HOST);
  if (g_cfg.wifi_ssid[0]) {
    WiFi.mode(WIFI_STA);
    WiFi.begin(g_cfg.wifi_ssid, g_cfg.wifi_pass);
  } else {
    startFallbackAp();
  }

  registerRoutes();
  g_http.begin();
  g_ws.begin();
}

void loop() {
  // Drain atomic ISR prize-chute latch
  bool win_hit = false;
  portENTER_CRITICAL(&g_win_mux);
  if (g_win_isr_flag) {
    g_win_isr_flag = false;
    win_hit = true;
  }
  portEXIT_CRITICAL(&g_win_mux);
  if (win_hit) {
    g_game.notifyHardwareWinLatch();
  }

  // Poll USB-OTG flight stick (T.16000M / Generic HID)
  JoystickSnapshot stick_snap;
  JoystickEvents stick_ev;
  g_stick.poll(stick_snap, stick_ev);

  if (stick_ev.connect_changed) {
    if (!stick_snap.connected && g_vel_streaming) {
      g_link.sendVel(0.0f, 0.0f);
      g_vel_streaming = false;
    }
    g_game.emitStickTelemetry(stick_snap.connected ? "usb_stick_connect" : "usb_stick_disconnect");
  }
  if (stick_ev.trigger_pressed) {
    g_game.handleArcadeTrigger();
  }
  if (stick_ev.home_pressed) {
    if (g_game.mode() != GameMode::DROPPING && g_game.mode() != GameMode::WATCH_WIN) {
      if (g_vel_streaming) {
        g_link.sendVel(0.0f, 0.0f);
        g_vel_streaming = false;
      }
      g_game.forceHome();
    }
  }
  if (stick_ev.mute_pressed) {
    g_cfg.buzzer_muted = !g_cfg.buzzer_muted;
    saveTuning();
    g_link.sendConfig(g_cfg.drop_mm, g_cfg.grip_ma, g_cfg.step_mm, g_cfg.buzzer_muted, g_cfg.arcade_hold);
    g_game.emitStickTelemetry("mute_toggle");
  }

  // Stream VEL <vx> <vd> at 50 Hz while arcade stick is active & deflected; immediate VEL 0 0 on center/end
  uint32_t now_ms = millis();
  if (stick_snap.connected && g_game.isArcadeTurn()) {
    float max_vel = NC_VEL_MAX_MM_S * (static_cast<float>(stick_snap.speed_pct) / 100.0f);
    if (stick_snap.sniper) max_vel *= 0.5f;  // Btn 2 thumb center: 50% precision sniper speed
    float vx = stick_snap.x * max_vel;
    float vd = stick_snap.y * max_vel;
    bool deflected = (fabsf(vx) > 0.5f) || (fabsf(vd) > 0.5f);
    if (deflected) {
      if (!g_vel_streaming || (now_ms - g_last_vel_tx_ms >= NC_STICK_VEL_INTERVAL_MS)) {
        g_last_vel_tx_ms = now_ms;
        g_link.sendVel(vx, vd);
        g_vel_streaming = true;
      }
      if (now_ms - g_last_stick_ws_ms >= 100UL) {
        g_last_stick_ws_ms = now_ms;
        g_game.emitStickTelemetry("usb_stick");
      }
    } else if (g_vel_streaming) {
      g_link.sendVel(0.0f, 0.0f);
      g_vel_streaming = false;
      g_game.emitStickTelemetry("usb_stick");
    }
  } else if (g_vel_streaming) {
    g_link.sendVel(0.0f, 0.0f);
    g_vel_streaming = false;
  }

  g_link.tick();
  g_game.tick();
  tickWifi();
  g_http.handleClient();
  g_ws.loop();

  if (g_pending_reboot_ms > 0 && millis() >= g_pending_reboot_ms) {
    ESP.restart();
  }

  // Heartbeat LED
  digitalWrite(NC_STATUS_LED_PIN, ((millis() / (g_ap_mode ? 250UL : 1000UL)) % 2UL) == 0);
}
