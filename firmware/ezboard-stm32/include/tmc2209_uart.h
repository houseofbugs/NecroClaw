#pragma once
#include <Arduino.h>

/**
 * Lightweight, dependency-free TMC2209 single-wire UART driver for EZBoard V2.
 * Uses PC10 (TX) / PC11 (RX) shared bus with slave addresses 0..3.
 */
class Tmc2209Bus {
 public:
  Tmc2209Bus(uint32_t rx_pin, uint32_t tx_pin, uint32_t baud = 19200);

  void begin();
  void configureDriver(uint8_t addr, uint16_t run_ma, uint8_t hold_pct,
                       bool stealthchop, uint8_t sgthrs);
  void setRunCurrent(uint8_t addr, uint16_t run_ma, uint8_t hold_pct);
  void setStallThreshold(uint8_t addr, uint8_t sgthrs);
  bool writeRegister(uint8_t addr, uint8_t reg, uint32_t value);
  bool readRegister(uint8_t addr, uint8_t reg, uint32_t& out_value);
  uint16_t readSgResult(uint8_t addr);
  uint32_t readDrvStatus(uint8_t addr);

 private:
  static uint8_t crc8(const uint8_t* data, size_t len);
  static uint8_t rmsToCs(uint16_t ma, float rsense);
  HardwareSerial serial_;
  uint32_t baud_;
  uint8_t last_irun_[4] = {16, 16, 20, 12};
  uint8_t last_ihold_[4] = {10, 14, 12, 8};
};
