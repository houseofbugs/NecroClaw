#include "arcade_ui.h"
#include <U8g2lib.h>
#include "ezboard_pins.h"
#include "necroclaw_bitmaps.h"

namespace {
// Stock Ender 3 CR10_STOCKDISPLAY ST7920 over EXP1 (software SPI)
U8G2_ST7920_128X64_F_SW_SPI g_lcd(
    U8G2_R0,
    NC_LCD_SCK_PIN,   // clock (PB13)
    NC_LCD_MOSI_PIN,  // data  (PB15)
    NC_LCD_CS_PIN,    // cs    (PB12)
    U8X8_PIN_NONE);

constexpr int8_t MENU_COUNT = 10;
const char* const MENU_LABELS[MENU_COUNT] = {
    "Exit Menu",
    "Home All Axes",
    "Run Test Drop",
    "Jog X (mm)",
    "Jog Depth (mm)",
    "Jog Hoist (mm)",
    "Grip Current mA",
    "Drop Depth mm",
    "Beeper Mute",
    "Disarm Steppers",
};

struct Note { uint16_t freq; uint16_t ms; };
constexpr Note SFX_BOOT[]  = {{262,70},{330,70},{392,70},{523,140},{0,0}};
constexpr Note SFX_COIN[]  = {{988,65},{1319,160},{0,0}};
constexpr Note SFX_TICK[]  = {{1046,35},{0,0}};
constexpr Note SFX_DROP[]  = {{659,55},{523,55},{392,80},{262,120},{0,0}};
constexpr Note SFX_WIN[]   = {{523,80},{659,80},{784,80},{1046,160},{784,70},{1046,240},{0,0}};
constexpr Note SFX_MISS[]  = {{392,110},{349,110},{311,110},{262,260},{0,0}};
constexpr Note SFX_CLICK[] = {{1400,18},{0,0}};
constexpr Note SFX_FAULT[] = {{220,160},{0,60},{220,160},{0,0}};

const Note* sfxTable(SfxType s) {
  switch (s) {
    case SfxType::BOOT:  return SFX_BOOT;
    case SfxType::COIN:  return SFX_COIN;
    case SfxType::TICK:  return SFX_TICK;
    case SfxType::DROP:  return SFX_DROP;
    case SfxType::WIN:   return SFX_WIN;
    case SfxType::MISS:  return SFX_MISS;
    case SfxType::CLICK: return SFX_CLICK;
    case SfxType::FAULT: return SFX_FAULT;
    default:             return nullptr;
  }
}

// DWT cycle-accurate WS2812B single-pixel bit-bang for TH3D EZNeo on PA8
inline void sendWsByte(uint8_t byte_val, uint32_t t0h, uint32_t t1h, uint32_t tbit) {
  for (int i = 7; i >= 0; --i) {
    uint32_t high_cycles = (byte_val & (1 << i)) ? t1h : t0h;
    uint32_t start = DWT->CYCCNT;
    digitalWrite(NC_NEOPIXEL_PIN, HIGH);
    while ((DWT->CYCCNT - start) < high_cycles) {}
    digitalWrite(NC_NEOPIXEL_PIN, LOW);
    while ((DWT->CYCCNT - start) < tbit) {}
  }
}
}  // namespace

ArcadeUI::ArcadeUI(MotionEngine& motion) : motion_(motion) {}

void ArcadeUI::begin() {
  pinMode(NC_LCD_BTN_EN1_PIN, INPUT_PULLUP);
  pinMode(NC_LCD_BTN_EN2_PIN, INPUT_PULLUP);
  pinMode(NC_LCD_BTN_ENC_PIN, INPUT_PULLUP);
  pinMode(NC_LCD_BEEPER_PIN, OUTPUT);
  digitalWrite(NC_LCD_BEEPER_PIN, LOW);

  pinMode(NC_NEOPIXEL_PIN, OUTPUT);
  digitalWrite(NC_NEOPIXEL_PIN, LOW);
  CoreDebug->DEMCR |= CoreDebug_DEMCR_TRCENA_Msk;
  DWT->CTRL |= DWT_CTRL_CYCCNTENA_Msk;

  g_lcd.begin();
  g_lcd.setFontMode(1);
  hud_.mode = HudMode::BOOT;
  mode_until_ = millis() + 2600;
  return_mode_ = HudMode::ATTRACT;
  playSfx(SfxType::BOOT);
}

void ArcadeUI::setMode(HudMode m, uint32_t hold_ms) {
  if (hud_.mode == HudMode::MENU && m != HudMode::FAULT) return;
  bool changed = (hud_.mode != m);
  hud_.mode = m;
  mode_until_ = hold_ms > 0 ? millis() + hold_ms : 0;
  if (!changed) return;
  if (m == HudMode::WIN) playSfx(SfxType::WIN);
  else if (m == HudMode::MISS) playSfx(SfxType::MISS);
  else if (m == HudMode::PLAY) playSfx(SfxType::COIN);
  else if (m == HudMode::FAULT) playSfx(SfxType::FAULT);
}

void ArcadeUI::playSfx(SfxType sfx) {
  if (motion_.config().buzzer_muted && sfx != SfxType::FAULT) return;
  active_sfx_ = sfx;
  sfx_step_ = 0;
  sfx_next_ms_ = millis();
}

void ArcadeUI::tick() {
  uint32_t now = millis();
  pollEncoder();
  tickSfx(now);
  tickRgb(now);

  if (mode_until_ > 0 && now >= mode_until_ && hud_.mode != HudMode::MENU) {
    hud_.mode = return_mode_;
    mode_until_ = 0;
  }

  if (now - last_draw_ >= 66) {  // ~15 FPS non-blocking HUD refresh
    last_draw_ = now;
    drawScreen();
  }
}

void ArcadeUI::pollEncoder() {
  uint8_t a = digitalRead(NC_LCD_BTN_EN1_PIN);
  uint8_t b = digitalRead(NC_LCD_BTN_EN2_PIN);
  uint8_t ab = static_cast<uint8_t>((a << 1) | b);
  if (ab != last_ab_) {
    static const int8_t TRANS[16] = {0,-1,1,0, 1,0,0,-1, -1,0,0,1, 0,1,-1,0};
    enc_accum_ += TRANS[(last_ab_ << 2) | ab];
    last_ab_ = ab;
    if (enc_accum_ >= 4) { enc_accum_ = 0; handleMenuDelta(1); }
    else if (enc_accum_ <= -4) { enc_accum_ = 0; handleMenuDelta(-1); }
  }

  bool btn = digitalRead(NC_LCD_BTN_ENC_PIN);
  if (last_btn_ && !btn && (millis() - last_btn_ms_ > 180)) {
    last_btn_ms_ = millis();
    handleMenuClick();
  }
  last_btn_ = btn;
}

void ArcadeUI::handleMenuDelta(int8_t delta) {
  if (hud_.mode != HudMode::MENU) return;
  playSfx(SfxType::CLICK);
  if (!menu_editing_) {
    menu_idx_ = static_cast<int8_t>((menu_idx_ + delta + MENU_COUNT) % MENU_COUNT);
    return;
  }
  MachineConfig& cfg = motion_.config();
  switch (menu_idx_) {
    case 3: motion_.moveTo(motion_.posX() + delta * 5.0f, motion_.posZ(), true); break;
    case 4: motion_.moveTo(motion_.posX(), motion_.posZ() + delta * 5.0f, true); break;
    case 5: motion_.moveHoist(motion_.posY() + delta * 5.0f); break;
    case 6:
      cfg.grip_ma = static_cast<uint16_t>(constrain(static_cast<int>(cfg.grip_ma) + delta * 25, 250, 900));
      motion_.applyDriverConfig();
      break;
    case 7:
      cfg.drop_depth_mm = constrain(cfg.drop_depth_mm + delta * 5.0f, 30.0f, NC_Y_MAX_MM);
      break;
    default: break;
  }
}

void ArcadeUI::handleMenuClick() {
  playSfx(SfxType::CLICK);
  if (hud_.mode != HudMode::MENU) {
    hud_.mode = HudMode::MENU;
    menu_idx_ = 0;
    menu_editing_ = false;
    return;
  }
  if (menu_editing_) {
    menu_editing_ = false;
    return;
  }
  MachineConfig& cfg = motion_.config();
  switch (menu_idx_) {
    case 0: hud_.mode = HudMode::ATTRACT; break;
    case 1: motion_.startHomeAll(); hud_.mode = HudMode::ATTRACT; break;
    case 2: motion_.startDropCycle(); hud_.mode = HudMode::ATTRACT; break;
    case 3: case 4: case 5: case 6: case 7:
      menu_editing_ = true;
      break;
    case 8: cfg.buzzer_muted = !cfg.buzzer_muted; break;
    case 9: motion_.disarmAll(); hud_.mode = HudMode::FAULT; break;
  }
}

void ArcadeUI::drawMiniClaw(int cx, int top_y, int drop_px, bool closed) {
  int y = top_y + drop_px;
  // Twin hoist belts
  g_lcd.drawVLine(cx - 2, top_y, drop_px);
  g_lcd.drawVLine(cx + 2, top_y, drop_px);
  // Motor yoke housing
  g_lcd.drawBox(cx - 6, y, 13, 8);
  // 3-finger claw profile
  int spread = closed ? 4 : 9;
  g_lcd.drawLine(cx - 5, y + 8, cx - spread, y + 14);
  g_lcd.drawLine(cx - spread, y + 14, cx - (closed ? 1 : 5), y + 20);
  g_lcd.drawLine(cx + 5, y + 8, cx + spread, y + 14);
  g_lcd.drawLine(cx + spread, y + 14, cx + (closed ? 1 : 5), y + 20);
  g_lcd.drawVLine(cx, y + 8, 9);
}

void ArcadeUI::drawScreen() {
  uint32_t now = millis();
  g_lcd.clearBuffer();
  switch (hud_.mode) {
    case HudMode::BOOT:    drawBoot(now); break;
    case HudMode::ATTRACT: drawAttract(now); break;
    case HudMode::PLAY:    drawPlay(now); break;
    case HudMode::WIN:     drawWin(now); break;
    case HudMode::MISS:    drawMiss(now); break;
    case HudMode::FAULT:   drawFault(now); break;
    case HudMode::MENU:    drawMenu(); break;
  }
  g_lcd.sendBuffer();
}

void ArcadeUI::drawBoot(uint32_t now) {
  g_lcd.drawFrame(0, 0, 128, 64);
  g_lcd.drawXBMP(4, 10, 24, 24, NECRO_SKULL_24x24);
  g_lcd.setFont(u8g2_font_helvB12_tr);
  g_lcd.drawStr(32, 24, "NECROCLAW");
  g_lcd.setFont(u8g2_font_5x8_tr);
  g_lcd.drawStr(33, 35, "by TH3D STUDIO");
  g_lcd.drawHLine(4, 42, 120);
  g_lcd.drawStr(10, 53, "6 Dead Enders. 1 Arcade.");
  int bar = static_cast<int>(((now % 2600) * 116) / 2600);
  g_lcd.drawBox(6, 57, bar, 3);
}

void ArcadeUI::drawAttract(uint32_t now) {
  // Header banner
  g_lcd.drawBox(0, 0, 128, 12);
  g_lcd.setDrawColor(0);
  g_lcd.setFont(u8g2_font_6x10_tr);
  g_lcd.drawStr(4, 10, "NECROCLAW");
  g_lcd.drawStr(88, 10, motion_.isHomed() ? "READY" : "HOME?");
  g_lcd.setDrawColor(1);

  // Animated swinging claw graphic on left
  int sway = static_cast<int>(sinf(now * 0.003f) * 8.0f);
  int drop = 8 + static_cast<int>((sinf(now * 0.0018f) * 0.5f + 0.5f) * 10.0f);
  drawMiniClaw(22 + sway, 13, drop, (now / 1500) % 2 == 0);

  // Right info stack
  g_lcd.drawVLine(44, 13, 39);
  g_lcd.setFont(u8g2_font_5x8_tr);
  g_lcd.drawStr(49, 22, (now / 2500) % 2 == 0 ? "JOIN FROM CHAT!" : "CLICK KNOB: MENU");
  char line[28];
  snprintf(line, sizeof(line), "QUEUE: %u WAITING", hud_.queue_len);
  g_lcd.drawStr(49, 33, line);
  snprintf(line, sizeof(line), "GRIP: %umA D:%u", motion_.config().grip_ma,
           static_cast<unsigned>(motion_.config().drop_depth_mm));
  g_lcd.drawStr(49, 44, line);

  // Footer with Wi-Fi IP / link badge
  g_lcd.drawHLine(0, 52, 128);
  g_lcd.drawStr(2, 62, hud_.ip);
  g_lcd.drawStr(100, 62, hud_.esp_online ? "WIFI" : "NO-AP");
}

void ArcadeUI::drawPlay(uint32_t now) {
  // Inverted player banner
  g_lcd.drawBox(0, 0, 128, 12);
  g_lcd.setDrawColor(0);
  g_lcd.setFont(u8g2_font_6x10_tr);
  char hdr[28];
  snprintf(hdr, sizeof(hdr), "P:%.14s", hud_.player);
  g_lcd.drawStr(3, 10, hdr);
  snprintf(hdr, sizeof(hdr), "%2us", hud_.time_left);
  g_lcd.drawStr(106, 10, hdr);
  g_lcd.setDrawColor(1);

  // Countdown bar
  uint8_t total = hud_.time_total > 0 ? hud_.time_total : 45;
  int bw = static_cast<int>((static_cast<uint32_t>(hud_.time_left) * 124) / total);
  g_lcd.drawFrame(2, 14, 124, 5);
  g_lcd.drawBox(2, 14, bw, 5);

  // Top-down XY gantry radar (54 x 40 px)
  const int rx = 4, ry = 22, rw = 54, rh = 38;
  g_lcd.drawFrame(rx, ry, rw, rh);
  // Shade chute keepout corner (X<160, D<140)
  int kw = static_cast<int>((motion_.config().chute_keep_x / NC_X_MAX_MM) * rw);
  int kh = static_cast<int>((motion_.config().chute_keep_d / NC_D_MAX_MM) * rh);
  for (int x = 2; x < kw; x += 4) {
    for (int y = 2; y < kh; y += 4) {
      g_lcd.drawPixel(rx + x, ry + rh - y);
    }
  }
  // Crosshair at current claw position
  int cx = rx + static_cast<int>((motion_.posX() / NC_X_MAX_MM) * (rw - 2)) + 1;
  int cy = ry + rh - 1 - static_cast<int>((motion_.posZ() / NC_D_MAX_MM) * (rh - 2));
  g_lcd.drawCircle(cx, cy, 2);
  g_lcd.drawHLine(cx - 4, cy, 9);
  g_lcd.drawVLine(cx, cy - 4, 9);

  // Hoist vertical gauge
  const int hx = 64, hy = 22, hh = 38;
  g_lcd.drawFrame(hx, hy, 8, hh);
  int hfill = static_cast<int>((motion_.posY() / NC_Y_MAX_MM) * (hh - 2));
  if (hfill < 2) hfill = 2;
  g_lcd.drawBox(hx + 1, hy + 1, 6, hfill);

  // Phase & telemetry text
  g_lcd.setFont(u8g2_font_5x8_tr);
  char buf[24];
  snprintf(buf, sizeof(buf), "ST: %s", motion_.dropPhaseName());
  g_lcd.drawStr(76, 30, buf);
  snprintf(buf, sizeof(buf), "X%3d D%3d", static_cast<int>(motion_.posX()), static_cast<int>(motion_.posZ()));
  g_lcd.drawStr(76, 42, buf);
  snprintf(buf, sizeof(buf), "DROP:%s", motion_.canDrop() ? "OK!" : "CHUT");
  g_lcd.drawStr(76, 54, buf);
  (void)now;
}

void ArcadeUI::drawWin(uint32_t now) {
  bool inv = (now / 200) % 2 == 0;
  if (inv) {
    g_lcd.drawBox(0, 0, 128, 64);
    g_lcd.setDrawColor(0);
  }
  g_lcd.drawFrame(2, 2, 124, 60);
  g_lcd.drawXBMP(8, 22, 16, 16, NECRO_TROPHY_16x16);
  g_lcd.drawXBMP(104, 22, 16, 16, NECRO_TROPHY_16x16);
  g_lcd.setFont(u8g2_font_helvB12_tr);
  g_lcd.drawStr(32, 28, "WINNER!");
  g_lcd.setFont(u8g2_font_6x10_tr);
  g_lcd.drawStr(28, 46, hud_.player);
  g_lcd.setDrawColor(1);
}

void ArcadeUI::drawMiss(uint32_t now) {
  (void)now;
  g_lcd.drawFrame(1, 1, 126, 62);
  g_lcd.drawXBMP(10, 24, 16, 16, NECRO_TOMB_16x16);
  g_lcd.setFont(u8g2_font_helvB12_tr);
  g_lcd.drawStr(34, 30, "NO PRIZE");
  g_lcd.setFont(u8g2_font_5x8_tr);
  g_lcd.drawStr(34, 44, "TRY AGAIN MORTAL");
}

void ArcadeUI::drawFault(uint32_t now) {
  (void)now;
  g_lcd.drawBox(0, 0, 128, 14);
  g_lcd.setDrawColor(0);
  g_lcd.setFont(u8g2_font_6x10_tr);
  g_lcd.drawStr(14, 11, "!! E-STOP / SAFE !!");
  g_lcd.setDrawColor(1);
  g_lcd.setFont(u8g2_font_5x8_tr);
  g_lcd.drawStr(6, 30, "STEPPERS LOCKED / OFF");
  g_lcd.drawStr(6, 44, "CLICK KNOB -> MENU");
  g_lcd.drawStr(6, 56, "HOME ALL TO RESUME");
}

void ArcadeUI::drawMenu() {
  g_lcd.drawBox(0, 0, 128, 11);
  g_lcd.setDrawColor(0);
  g_lcd.setFont(u8g2_font_5x8_tr);
  g_lcd.drawStr(4, 9, menu_editing_ ? "NECRO MENU [EDIT]" : "NECRO SERVICE MENU");
  g_lcd.setDrawColor(1);

  int start = menu_idx_ > 4 ? menu_idx_ - 4 : 0;
  for (int row = 0; row < 5 && (start + row) < MENU_COUNT; ++row) {
    int idx = start + row;
    int y = 21 + row * 10;
    bool sel = (idx == menu_idx_);
    if (sel) {
      g_lcd.drawBox(0, y - 8, 128, 10);
      g_lcd.setDrawColor(0);
    }
    char line[28];
    MachineConfig& c = motion_.config();
    switch (idx) {
      case 3: snprintf(line, sizeof(line), "Jog X: %.0f", motion_.posX()); break;
      case 4: snprintf(line, sizeof(line), "Jog D: %.0f", motion_.posZ()); break;
      case 5: snprintf(line, sizeof(line), "Jog Y: %.0f", motion_.posY()); break;
      case 6: snprintf(line, sizeof(line), "Grip: %umA", c.grip_ma); break;
      case 7: snprintf(line, sizeof(line), "Drop: %.0fmm", c.drop_depth_mm); break;
      case 8: snprintf(line, sizeof(line), "Mute: %s", c.buzzer_muted ? "YES" : "NO"); break;
      default: snprintf(line, sizeof(line), "%s", MENU_LABELS[idx]); break;
    }
    g_lcd.drawStr(sel ? 8 : 4, y, line);
    if (sel) g_lcd.setDrawColor(1);
  }
}

void ArcadeUI::tickSfx(uint32_t now) {
  const Note* seq = sfxTable(active_sfx_);
  if (!seq) return;
  if (now < sfx_next_ms_) return;
  Note n = seq[sfx_step_];
  if (n.ms == 0) {
    noTone(NC_LCD_BEEPER_PIN);
    active_sfx_ = SfxType::NONE;
    return;
  }
  if (n.freq > 0) tone(NC_LCD_BEEPER_PIN, n.freq, n.ms);
  else noTone(NC_LCD_BEEPER_PIN);
  sfx_next_ms_ = now + n.ms + 12;
  sfx_step_++;
}

void ArcadeUI::writeNeoPixel(uint8_t r, uint8_t g, uint8_t b) {
  const uint32_t cpu_mhz = SystemCoreClock / 1000000UL;
  const uint32_t t0h = (cpu_mhz * 35) / 100;   // 0.35 us
  const uint32_t t1h = (cpu_mhz * 80) / 100;   // 0.80 us
  const uint32_t tbit = (cpu_mhz * 125) / 100; // 1.25 us
  noInterrupts();
  for (int i = 0; i < NC_NEOPIXEL_COUNT; ++i) {
    sendWsByte(g, t0h, t1h, tbit);
    sendWsByte(r, t0h, t1h, tbit);
    sendWsByte(b, t0h, t1h, tbit);
  }
  interrupts();
}

void ArcadeUI::tickRgb(uint32_t now) {
  if (!motion_.config().rgb_enabled || now - last_rgb_ < 50) return;
  last_rgb_ = now;
  float pulse = 0.5f + 0.5f * sinf(now * 0.004f);
  switch (hud_.mode) {
    case HudMode::WIN:
      writeNeoPixel((now / 120) % 2 ? 255 : 0, 255, (now / 120) % 2 ? 40 : 0);
      break;
    case HudMode::MISS:
    case HudMode::FAULT:
      writeNeoPixel(static_cast<uint8_t>(40 + pulse * 180), 0, 0);
      break;
    case HudMode::PLAY:
      if (motion_.isDropping()) writeNeoPixel(255, 60, 0);
      else writeNeoPixel(0, 200, 140);
      break;
    default:  // NecroClaw toxic zombie green breathe
      writeNeoPixel(static_cast<uint8_t>(10 + pulse * 20),
                    static_cast<uint8_t>(40 + pulse * 180), 0);
      break;
  }
}
