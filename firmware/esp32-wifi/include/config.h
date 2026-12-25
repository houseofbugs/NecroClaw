#pragma once
/**
 * NecroClaw ESP32 hardware & security configuration.
 * Supports both classic ESP32-WROOM-32 and ESP32-S3-DevKitC-1 N16R8 (USB-OTG Host).
 * All GPIOs avoid boot-strapping pins (ESP32: 0,2,12,15; ESP32-S3: 0,3,45,46).
 */

#ifndef NC_USB_HOST_T16000M
  #define NC_USB_HOST_T16000M   0
#endif

#if defined(NC_TARGET_ESP32S3) && NC_TARGET_ESP32S3
  #define NC_BOARD_LABEL        "ESP32-S3-DevKitC-1 N16R8"
  // --- Serial2 link to TH3D EZBoard V2 Header N (5V / GND / TX / RX / NC) ---
  #define NC_EZBOARD_RX_PIN     16   // Connect to EZBoard Header N TX (PA9)
  #define NC_EZBOARD_TX_PIN     17   // Connect to EZBoard Header N RX (PA10)
  // --- Prize Chute Win Sensor (direct hardware interrupt = ZERO blind window!) ---
  #define NC_WIN_SWITCH_PIN     4    // Safe non-strapping GPIO4 on ESP32-S3; closes to GND
  // --- Status LED (GPIO2 is non-strapping on ESP32-S3; onboard RGB on GPIO48 optional) ---
  #define NC_STATUS_LED_PIN     2
#else
  #define NC_BOARD_LABEL        "ESP32-WROOM-32"
  // --- Serial2 link to TH3D EZBoard V2 Header N (5V / GND / TX / RX / NC) ---
  #define NC_EZBOARD_RX_PIN     16   // Connect to EZBoard Header N TX (PA9)
  #define NC_EZBOARD_TX_PIN     17   // Connect to EZBoard Header N RX (PA10)
  // --- Prize Chute Win Sensor (direct hardware interrupt = ZERO blind window!) ---
  #define NC_WIN_SWITCH_PIN     27   // INPUT_PULLUP; switch closes to GND on prize drop
  // --- Optional Status LED ---
  #define NC_STATUS_LED_PIN     25
#endif

#define NC_EZBOARD_BAUD         115200
#define NC_WIN_DEBOUNCE_US      25000ULL  // 25 ms atomic debounce

// --- Synced Machine Geometry & Arcade Defaults ---
#define NC_Y_MAX_MM             220.0f
#define NC_E_MAX_MM             8.8f
#define NC_DEFAULT_DROP_MM      216.0f
#define NC_VEL_MAX_MM_S         180.0f
#define NC_STICK_VEL_INTERVAL_MS    20UL   // 50 Hz VEL streaming
#define NC_STICK_TRIGGER_LOCKOUT_MS 450UL  // 450 ms anti-double-drop lockout

// --- Networking & AP Fallback ---
#define NC_MDNS_HOST            "necroclaw"
#define NC_SETUP_AP_SSID        "NecroClaw-Setup"
#define NC_SETUP_AP_PASS        "th3dstudio"   // min 8 chars WPA2 setup AP
#define NC_HTTP_PORT            80
#define NC_WS_PORT              81

// --- Bounded Game & Storage Limits (zero unbounded heap growth!) ---
#define NC_MAX_QUEUE            32
#define NC_MAX_USER_LEN         28
#define NC_MAX_WINNERS_BYTES    65536
#define NC_DEFAULT_TURN_SEC     45
#define NC_WIN_WATCH_MS         5000UL
#define NC_WIN_HOLD_MS          4500UL
#define NC_MISS_HOLD_MS         2800UL
#define NC_DEFAULT_API_KEY_LEN  33

// Optional compile-time secrets override (gitignored!)
#if __has_include("secrets.h")
  #include "secrets.h"
#endif
