#pragma once
/**
 * NecroClaw ESP32-WROOM-32 DevKit hardware & security configuration.
 * All GPIOs avoid ESP32 boot-strapping pins (0, 2, 12, 15).
 */

// --- Serial2 link to TH3D EZBoard V2 Header N (5V / GND / TX / RX / NC) ---
#define NC_EZBOARD_RX_PIN       16   // Connect to EZBoard Header N TX (PA9)
#define NC_EZBOARD_TX_PIN       17   // Connect to EZBoard Header N RX (PA10)
#define NC_EZBOARD_BAUD         115200

// --- Prize Chute Win Sensor (direct hardware interrupt = ZERO blind window!) ---
#define NC_WIN_SWITCH_PIN       27   // INPUT_PULLUP; switch closes to GND on prize drop
#define NC_WIN_DEBOUNCE_US      25000ULL  // 25 ms atomic debounce

// --- Optional Status LED ---
#define NC_STATUS_LED_PIN       25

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
