#pragma once
/**
 * TH3D EZBoard V2 (STM32F405RGT6) exact hardware pin map for NecroClaw.
 * Verified against Marlin's pins_TH3D_EZBOARD_V2.h and TH3D's EZKlipper config.
 */

// --- Steppers (TMC2209 onboard, single-wire UART on PC10/PC11) ---
// Machine X (left/right carriage, 1 motor)
#define NC_X_STEP_PIN      PB3
#define NC_X_DIR_PIN       PD2
#define NC_X_ENABLE_PIN    PB5
#define NC_X_STOP_PIN      PC1
#define NC_X_DIAG_PIN      PB4
#define NC_X_TMC_ADDR      0

// Machine Y (hoist spool, 1 motor) — NEVER auto-disabled!
#define NC_Y_STEP_PIN      PB8
#define NC_Y_DIR_PIN       PC13
#define NC_Y_ENABLE_PIN    PC12
#define NC_Y_STOP_PIN      PC2
#define NC_Y_DIAG_PIN      PB9
#define NC_Y_TMC_ADDR      1

// Machine Z / Depth (front/back gantry, 2 parallel motors on dual-Z header)
#define NC_Z_STEP_PIN      PA3
#define NC_Z_DIR_PIN       PB1
#define NC_Z_ENABLE_PIN    PC14
#define NC_Z_STOP_PIN      PC3
#define NC_Z_TMC_ADDR      2

// Machine E (claw lead screw, 1 motor + StallGuard grip detection)
#define NC_E_STEP_PIN      PA15
#define NC_E_DIR_PIN       PB11
#define NC_E_ENABLE_PIN    PB2
#define NC_E_DIAG_PIN      PB10
#define NC_E_TMC_ADDR      3

// Shared TMC2209 UART4/USART3 single-wire bus (address 0..3)
#define NC_TMC_TX_PIN      PC10
#define NC_TMC_RX_PIN      PC11
#define NC_TMC_BAUD        19200
#define NC_TMC_RSENSE      0.11f

// --- Header N: Serial Header (5V / GND / TX / RX / NC) -> ESP32 Serial2 ---
#define NC_ESP_TX_PIN      PA9   // USART1_TX -> ESP32 GPIO16 (RX2)
#define NC_ESP_RX_PIN      PA10  // USART1_RX <- ESP32 GPIO17 (TX2)
#define NC_ESP_BAUD        115200

// --- Optional Backup Prize Switch on FIL. SENSOR header ---
#define NC_FIL_RUNOUT_PIN  PC0

// --- Unused Heaters (forced LOW at boot for safety) ---
#define NC_HEATER_0_PIN    PC8
#define NC_HEATER_BED_PIN  PC9

// --- Fans & TH3D EZNeo RGB Strip ---
#define NC_FAN0_PIN        PC6
#define NC_FAN_CTRL_PIN    PC7
#define NC_NEOPIXEL_PIN    PA8
#define NC_NEOPIXEL_COUNT  15

// --- EXP1 Header: Salvaged Stock Ender 3 12864 ST7920 LCD + Encoder + Beeper ---
#define NC_LCD_BEEPER_PIN  PA14  // EXP1_1
#define NC_LCD_BTN_ENC_PIN PB0   // EXP1_2
#define NC_LCD_BTN_EN1_PIN PC4   // EXP1_3
#define NC_LCD_BTN_EN2_PIN PC5   // EXP1_5
#define NC_LCD_SCK_PIN     PB13  // EXP1_6
#define NC_LCD_CS_PIN      PB12  // EXP1_7
#define NC_LCD_MOSI_PIN    PB15  // EXP1_8

// --- NecroClaw Machine Geometry & Safety Defaults ---
#define NC_X_MAX_MM        246.0f
#define NC_D_MAX_MM        255.0f
#define NC_Y_MAX_MM        195.0f
#define NC_E_MAX_MM        10.4f

// Expanded keepout matching full 64.4 mm open finger radius + pendulum margin
#define NC_CHUTE_KEEP_X    160.0f
#define NC_CHUTE_KEEP_D    140.0f
#define NC_FRONT_MIN_D     10.0f

// Steps/mm (20T GT2=80, single hoist spool=36, T8x8 lead screw=400 @ 1/16)
#define NC_X_STEPS_PER_MM  80.0f
#define NC_Y_STEPS_PER_MM  36.0f
#define NC_Z_STEPS_PER_MM  80.0f
#define NC_E_STEPS_PER_MM  400.0f
