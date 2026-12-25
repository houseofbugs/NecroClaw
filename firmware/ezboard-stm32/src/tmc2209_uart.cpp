#include "tmc2209_uart.h"
#include "ezboard_pins.h"

namespace {
constexpr uint8_t REG_GCONF      = 0x00;
constexpr uint8_t REG_IHOLD_IRUN = 0x10;
constexpr uint8_t REG_TPOWERDOWN = 0x11;
constexpr uint8_t REG_TCOOLTHRS  = 0x14;
constexpr uint8_t REG_SGTHRS     = 0x40;
constexpr uint8_t REG_SG_RESULT  = 0x41;
constexpr uint8_t REG_CHOPCONF   = 0x6C;
constexpr uint8_t REG_DRV_STATUS = 0x6F;
}  // namespace

Tmc2209Bus::Tmc2209Bus(uint32_t rx_pin, uint32_t tx_pin, uint32_t baud)
    : serial_(rx_pin, tx_pin), baud_(baud) {}

void Tmc2209Bus::begin() {
  serial_.begin(baud_);
  delay(5);
}

uint8_t Tmc2209Bus::crc8(const uint8_t* data, size_t len) {
  uint8_t crc = 0;
  for (size_t i = 0; i < len; ++i) {
    uint8_t b = data[i];
    for (uint8_t bit = 0; bit < 8; ++bit) {
      if ((crc >> 7) ^ (b & 0x01)) {
        crc = static_cast<uint8_t>((crc << 1) ^ 0x07);
      } else {
        crc = static_cast<uint8_t>(crc << 1);
      }
      b >>= 1;
    }
  }
  return crc;
}

uint8_t Tmc2209Bus::rmsToCs(uint16_t ma, float rsense) {
  if (ma < 100) ma = 100;
  if (ma > 1800) ma = 1800;
  // I_rms = (CS + 1) / 32 * 0.325 / (Rsense + 0.02) / sqrt(2)
  float cs = (static_cast<float>(ma) / 1000.0f) * 32.0f * (rsense + 0.02f) * 1.4142135f / 0.325f - 1.0f;
  if (cs < 0.0f) cs = 0.0f;
  if (cs > 31.0f) cs = 31.0f;
  return static_cast<uint8_t>(cs + 0.5f);
}

bool Tmc2209Bus::writeRegister(uint8_t addr, uint8_t reg, uint32_t value) {
  uint8_t pkt[8];
  pkt[0] = 0x05;
  pkt[1] = static_cast<uint8_t>(addr & 0x03);
  pkt[2] = static_cast<uint8_t>(reg | 0x80);
  pkt[3] = static_cast<uint8_t>((value >> 24) & 0xFF);
  pkt[4] = static_cast<uint8_t>((value >> 16) & 0xFF);
  pkt[5] = static_cast<uint8_t>((value >> 8) & 0xFF);
  pkt[6] = static_cast<uint8_t>(value & 0xFF);
  pkt[7] = crc8(pkt, 7);

  while (serial_.available()) serial_.read();
  serial_.write(pkt, sizeof(pkt));
  serial_.flush();
  delayMicroseconds(800);
  while (serial_.available()) serial_.read();  // discard single-wire echo
  return true;
}

bool Tmc2209Bus::readRegister(uint8_t addr, uint8_t reg, uint32_t& out_value) {
  uint8_t req[4];
  req[0] = 0x05;
  req[1] = static_cast<uint8_t>(addr & 0x03);
  req[2] = static_cast<uint8_t>(reg & 0x7F);
  req[3] = crc8(req, 3);

  while (serial_.available()) serial_.read();
  serial_.write(req, sizeof(req));
  serial_.flush();

  uint8_t buf[12];
  size_t idx = 0;
  uint32_t deadline = millis() + 20;
  while (millis() < deadline && idx < sizeof(buf)) {
    if (serial_.available()) {
      buf[idx++] = static_cast<uint8_t>(serial_.read());
    }
  }
  // Echo is 4 bytes, reply is 8 bytes starting with 0x05 0xFF
  if (idx < 8) return false;
  size_t off = (idx == 12) ? 4 : 0;
  if (buf[off] != 0x05 || buf[off + 1] != 0xFF || buf[off + 2] != (reg & 0x7F)) {
    return false;
  }
  if (crc8(&buf[off], 7) != buf[off + 7]) return false;
  out_value = (static_cast<uint32_t>(buf[off + 3]) << 24) |
              (static_cast<uint32_t>(buf[off + 4]) << 16) |
              (static_cast<uint32_t>(buf[off + 5]) << 8) |
              static_cast<uint32_t>(buf[off + 6]);
  return true;
}

void Tmc2209Bus::configureDriver(uint8_t addr, uint16_t run_ma, uint8_t hold_pct,
                                 bool stealthchop, uint8_t sgthrs) {
  // GCONF: pdn_disable=1 (bit6), mstep_reg_select=1 (bit7), en_spreadcycle (bit2)
  uint32_t gconf = (1UL << 6) | (1UL << 7) | (stealthchop ? 0UL : (1UL << 2));
  writeRegister(addr, REG_GCONF, gconf);

  // CHOPCONF: 1/16 microsteps (mres=4 -> 24..27), intpol=1 (bit28), dedge=0, toff=3, hstrt=4, hend=1
  uint32_t chopconf = (1UL << 28) | (4UL << 24) | (1UL << 7) | (4UL << 4) | 3UL;
  writeRegister(addr, REG_CHOPCONF, chopconf);

  // Short TPOWERDOWN so current folds smoothly on idle (except Y hoist kept high!)
  writeRegister(addr, REG_TPOWERDOWN, 10);

  setRunCurrent(addr, run_ma, hold_pct);
  writeRegister(addr, REG_TCOOLTHRS, 0xFFFFF);
  setStallThreshold(addr, sgthrs);
}

void Tmc2209Bus::setRunCurrent(uint8_t addr, uint16_t run_ma, uint8_t hold_pct) {
  uint8_t irun = rmsToCs(run_ma, NC_TMC_RSENSE);
  uint16_t hold_ma = static_cast<uint16_t>((static_cast<uint32_t>(run_ma) * hold_pct) / 100U);
  uint8_t ihold = rmsToCs(hold_ma, NC_TMC_RSENSE);
  if (addr < 4) {
    last_irun_[addr] = irun;
    last_ihold_[addr] = ihold;
  }
  uint32_t val = (6UL << 16) | (static_cast<uint32_t>(irun) << 8) | ihold;
  writeRegister(addr, REG_IHOLD_IRUN, val);
}

void Tmc2209Bus::setStallThreshold(uint8_t addr, uint8_t sgthrs) {
  writeRegister(addr, REG_SGTHRS, sgthrs);
}

uint16_t Tmc2209Bus::readSgResult(uint8_t addr) {
  uint32_t v = 0;
  if (!readRegister(addr, REG_SG_RESULT, v)) return 0;
  return static_cast<uint16_t>(v & 0x3FF);
}

uint32_t Tmc2209Bus::readDrvStatus(uint8_t addr) {
  uint32_t v = 0;
  if (!readRegister(addr, REG_DRV_STATUS, v)) return 0;
  return v;
}
