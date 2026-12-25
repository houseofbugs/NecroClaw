#pragma once
#include <Arduino.h>
#include "config.h"

/**
 * Thread-safe snapshot of the USB-OTG Host flight stick (Thrustmaster T.16000M FCS
 * VID 0x044F / PID 0xB10A, with generic HID joystick fallback).
 *
 * Protected by portMUX_TYPE across the USB client FreeRTOS task and Arduino loop().
 */
struct JoystickSnapshot {
  bool connected = false;
  bool is_t16000m = false;
  uint16_t vid = 0;
  uint16_t pid = 0;
  char name[40] = "None";
  float x = 0.0f;           // [-1.0 .. +1.0], 6% deadzone + 1.25 expo (+POV nudge)
  float y = 0.0f;           // [-1.0 .. +1.0], forward = +D (+POV nudge)
  uint8_t speed_pct = 100;  // 40..100 from throttle slider (Byte 8)
  uint8_t pov = 0x0F;       // 0..7 directional, 0x0F neutral
  uint16_t buttons = 0;     // 16-bit button bitmask
  bool trigger = false;     // Btn 1 (bit 0) held
  bool sniper = false;      // Btn 2 (bit 1) held -> 50% precision speed
  uint32_t last_rx_ms = 0;
};

struct JoystickEvents {
  bool trigger_pressed = false;  // Btn 1 rising edge (450 ms lockout enforced)
  bool home_pressed = false;     // Btn 3 rising edge (operator home)
  bool mute_pressed = false;     // Btn 4 rising edge (operator mute toggle)
  bool connect_changed = false;  // Hot-plug connect or disconnect transition
};

class UsbJoystick {
 public:
  static constexpr uint16_t T16000M_VID = 0x044F;
  static constexpr uint16_t T16000M_PID = 0xB10A;

  void begin();

  // Atomically reads latest snapshot and consumes latched edge events.
  void poll(JoystickSnapshot& out_snap, JoystickEvents& out_events);

  // Read-only thread-safe snapshot without consuming edge latches (for HTTP/WS status).
  void snapshot(JoystickSnapshot& out_snap) const;

 private:
  mutable portMUX_TYPE mux_ = portMUX_INITIALIZER_UNLOCKED;
  JoystickSnapshot snap_;
  bool prev_connected_ = false;
  uint16_t prev_buttons_ = 0;
  uint64_t last_trigger_us_ = 0;
  bool lat_trigger_ = false;
  bool lat_home_ = false;
  bool lat_mute_ = false;

#if defined(NC_USB_HOST_T16000M) && NC_USB_HOST_T16000M
 public:
  // Internal FreeRTOS / USB Host callbacks (zero heap churn)
  void runDaemonTask();
  void runClientTask();
  void onClientEvent(const void* event_msg_ptr);
  void onInTransfer(void* xfer_ptr);
  void onCtrlTransfer(void* xfer_ptr);

 private:
  struct GenericHidLayout {
    bool valid = false;
    bool has_x = false;
    bool has_y = false;
    bool has_btn1 = false;
    bool uses_report_id = false;
    uint8_t report_id = 0;
    uint16_t x_bit = 0;
    uint8_t x_size = 8;
    int32_t x_min = 0;
    int32_t x_max = 255;
    uint16_t y_bit = 8;
    uint8_t y_size = 8;
    int32_t y_min = 0;
    int32_t y_max = 255;
    uint16_t btn1_bit = 16;
  };

  void openPendingDevice(uint8_t addr);
  void closeActiveDevice();
  void parseHidReportDesc(const uint8_t* desc, size_t len);
  void parseReport(const uint8_t* buf, size_t len);
  void parseT16000MReport(const uint8_t* buf, size_t len);
  void parseGenericHidReport(const uint8_t* buf, size_t len);
  void commitParsedState(float nx, float ny, uint16_t buttons, uint8_t pov, uint8_t speed_pct);

  static float shapeAxis(float raw_norm);
  static int32_t extractBits(const uint8_t* buf, size_t len, uint16_t bit_off,
                             uint8_t bit_size, bool is_signed);

  void* client_hdl_ = nullptr;
  void* dev_hdl_ = nullptr;
  void* in_xfer_ = nullptr;
  void* ctrl_xfer_ = nullptr;

  uint8_t pending_new_addr_ = 0;
  volatile bool pending_dev_gone_ = false;
  volatile bool closing_ = false;
  volatile bool in_xfer_inflight_ = false;
  volatile bool ctrl_done_ = false;
  volatile bool ctrl_ok_ = false;
  volatile size_t ctrl_actual_len_ = 0;

  uint8_t intf_num_ = 0;
  uint8_t alt_setting_ = 0;
  uint8_t in_ep_addr_ = 0;
  uint16_t in_ep_mps_ = 64;
  uint16_t hid_desc_len_ = 0;
  bool intf_claimed_ = false;
  bool is_t16000m_ = false;
  uint16_t active_vid_ = 0;
  uint16_t active_pid_ = 0;
  char active_name_[40] = "None";
  GenericHidLayout generic_layout_;
#endif
};
