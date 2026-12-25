#pragma once
#include <Arduino.h>
#include "motion_engine.h"

enum class HudMode : uint8_t {
  BOOT = 0,
  ATTRACT,
  PLAY,
  WIN,
  MISS,
  FAULT,
  MENU
};

enum class SfxType : uint8_t {
  NONE = 0,
  BOOT,
  COIN,
  TICK,
  DROP,
  WIN,
  MISS,
  CLICK,
  FAULT
};

struct HudState {
  HudMode mode = HudMode::BOOT;
  char player[24] = "READY";
  char ip[20] = "AP:192.168.4.1";
  char api_hint[16] = "";
  uint8_t queue_len = 0;
  uint8_t time_left = 0;
  uint8_t time_total = 45;
  bool esp_online = false;
};

/**
 * Drives the salvaged stock Ender 3 12864 ST7920 graphic LCD, rotary encoder,
 * piezo beeper (PA14), and optional TH3D EZNeo 15-LED RGB strip (PA8).
 */
class ArcadeUI {
 public:
  explicit ArcadeUI(MotionEngine& motion);

  void begin();
  void tick();

  HudState& hud() { return hud_; }
  void setMode(HudMode m, uint32_t hold_ms = 0);
  void playSfx(SfxType sfx);

 private:
  void pollEncoder();
  void handleMenuDelta(int8_t delta);
  void handleMenuClick();
  void drawScreen();
  void drawBoot(uint32_t now);
  void drawAttract(uint32_t now);
  void drawPlay(uint32_t now);
  void drawWin(uint32_t now);
  void drawMiss(uint32_t now);
  void drawFault(uint32_t now);
  void drawMenu();
  void drawMiniClaw(int cx, int top_y, int drop_px, bool closed);
  void tickSfx(uint32_t now);
  void tickRgb(uint32_t now);
  void writeNeoPixel(uint8_t r, uint8_t g, uint8_t b);

  MotionEngine& motion_;
  HudState hud_;
  HudMode return_mode_ = HudMode::ATTRACT;
  uint32_t mode_until_ = 0;
  uint32_t last_draw_ = 0;
  uint32_t last_rgb_ = 0;

  // Encoder state
  uint8_t last_ab_ = 0;
  int8_t enc_accum_ = 0;
  bool last_btn_ = true;
  uint32_t last_btn_ms_ = 0;

  // Service menu state
  int8_t menu_idx_ = 0;
  bool menu_editing_ = false;

  // Non-blocking piezo sequencer
  SfxType active_sfx_ = SfxType::NONE;
  uint8_t sfx_step_ = 0;
  uint32_t sfx_next_ms_ = 0;
};
