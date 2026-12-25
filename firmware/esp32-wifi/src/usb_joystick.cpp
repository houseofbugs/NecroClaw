#include "usb_joystick.h"
#include <math.h>
#include <string.h>

#if defined(NC_USB_HOST_T16000M) && NC_USB_HOST_T16000M

#include <esp_timer.h>
#include <freertos/FreeRTOS.h>
#include <freertos/task.h>
#include <usb/usb_host.h>

namespace {
constexpr float STICK_DEADZONE = 0.06f;
constexpr float STICK_EXPO = 1.25f;
constexpr float POV_NUDGE = 0.22f;
constexpr float POV_DIAG = 0.1556f;  // 0.22 * 0.7071
constexpr uint64_t TRIGGER_LOCKOUT_US = static_cast<uint64_t>(NC_STICK_TRIGGER_LOCKOUT_MS) * 1000ULL;
constexpr size_t IN_XFER_BUF_SIZE = 64;
constexpr size_t CTRL_XFER_BUF_SIZE = 256;

void usbDaemonTaskEntry(void* arg) {
  static_cast<UsbJoystick*>(arg)->runDaemonTask();
  vTaskDelete(nullptr);
}

void usbClientTaskEntry(void* arg) {
  static_cast<UsbJoystick*>(arg)->runClientTask();
  vTaskDelete(nullptr);
}

void clientEventCbTrampoline(const usb_host_client_event_msg_t* event_msg, void* arg) {
  static_cast<UsbJoystick*>(arg)->onClientEvent(event_msg);
}

void inTransferCbTrampoline(usb_transfer_t* xfer) {
  static_cast<UsbJoystick*>(xfer->context)->onInTransfer(xfer);
}

void ctrlTransferCbTrampoline(usb_transfer_t* xfer) {
  static_cast<UsbJoystick*>(xfer->context)->onCtrlTransfer(xfer);
}

void copyUsbStringAscii(const usb_str_desc_t* str_desc, char* out, size_t out_len) {
  if (!out || out_len == 0) return;
  out[0] = '\0';
  if (!str_desc || str_desc->bLength <= 2) return;
  size_t num_chars = (str_desc->bLength - 2) / 2;
  size_t j = 0;
  for (size_t i = 0; i < num_chars && j + 1 < out_len; ++i) {
    uint16_t ch = str_desc->wData[i];
    if (ch >= 32 && ch <= 126 && ch != '"' && ch != '\\') {
      out[j++] = static_cast<char>(ch);
    }
  }
  // Trim trailing spaces
  while (j > 0 && out[j - 1] == ' ') j--;
  out[j] = '\0';
}

int32_t signExtend(uint32_t val, uint8_t bits) {
  if (bits == 0 || bits >= 32) return static_cast<int32_t>(val);
  uint32_t sign_bit = 1UL << (bits - 1);
  if (val & sign_bit) {
    val |= (~0UL << bits);
  }
  return static_cast<int32_t>(val);
}
}  // namespace

void UsbJoystick::begin() {
  usb_host_config_t host_cfg = {};
  host_cfg.skip_phy_setup = false;
  host_cfg.intr_flags = ESP_INTR_FLAG_LEVEL1;

  esp_err_t err = usb_host_install(&host_cfg);
  if (err != ESP_OK) {
    Serial.printf("[USB] usb_host_install failed: 0x%x\n", static_cast<unsigned>(err));
    return;
  }

  // Allocate reusable internal-SRAM DMA transfers ONCE at boot (zero runtime heap churn!)
  usb_transfer_t* in_t = nullptr;
  err = usb_host_transfer_alloc(IN_XFER_BUF_SIZE, 0, &in_t);
  if (err != ESP_OK || !in_t) {
    Serial.printf("[USB] in transfer alloc failed: 0x%x\n", static_cast<unsigned>(err));
    return;
  }
  in_xfer_ = in_t;

  usb_transfer_t* ctrl_t = nullptr;
  if (usb_host_transfer_alloc(CTRL_XFER_BUF_SIZE, 0, &ctrl_t) == ESP_OK && ctrl_t) {
    ctrl_xfer_ = ctrl_t;
  }

  // Spawn USB Host daemon & client tasks on Core 0 (leaves Core 1 free for Arduino loop)
  xTaskCreatePinnedToCore(usbDaemonTaskEntry, "usb_host_d", 3072, this, 4, nullptr, 0);
  xTaskCreatePinnedToCore(usbClientTaskEntry, "usb_hid_c", 4096, this, 5, nullptr, 0);
  Serial.println("[USB] ESP32-S3 USB-OTG Host ready (T.16000M 044F:B10A + Generic HID)");
}

void UsbJoystick::runDaemonTask() {
  while (true) {
    uint32_t event_flags = 0;
    esp_err_t err = usb_host_lib_handle_events(pdMS_TO_TICKS(100), &event_flags);
    if (err == ESP_OK) {
      if (event_flags & USB_HOST_LIB_EVENT_FLAGS_NO_CLIENTS) {
        usb_host_device_free_all();
      }
    }
  }
}

void UsbJoystick::runClientTask() {
  usb_host_client_config_t client_cfg = {};
  client_cfg.is_synchronous = false;
  client_cfg.max_num_event_msg = 8;
  client_cfg.async.client_event_callback = clientEventCbTrampoline;
  client_cfg.async.callback_arg = this;

  usb_host_client_handle_t hdl = nullptr;
  esp_err_t err = usb_host_client_register(&client_cfg, &hdl);
  if (err != ESP_OK || !hdl) {
    Serial.printf("[USB] client_register failed: 0x%x\n", static_cast<unsigned>(err));
    return;
  }
  client_hdl_ = hdl;

  while (true) {
    usb_host_client_handle_events(hdl, pdMS_TO_TICKS(20));

    if (pending_dev_gone_) {
      pending_dev_gone_ = false;
      closeActiveDevice();
    }

    if (pending_new_addr_ != 0 && dev_hdl_ == nullptr) {
      uint8_t addr = pending_new_addr_;
      pending_new_addr_ = 0;
      openPendingDevice(addr);
    }
  }
}

void UsbJoystick::onClientEvent(const void* event_msg_ptr) {
  const auto* msg = static_cast<const usb_host_client_event_msg_t*>(event_msg_ptr);
  if (!msg) return;

  if (msg->event == USB_HOST_CLIENT_EVENT_NEW_DEV) {
    if (dev_hdl_ == nullptr && pending_new_addr_ == 0) {
      pending_new_addr_ = msg->new_dev.address;
    }
  } else if (msg->event == USB_HOST_CLIENT_EVENT_DEV_GONE) {
    if (dev_hdl_ != nullptr && msg->dev_gone.dev_hdl == static_cast<usb_device_handle_t>(dev_hdl_)) {
      closing_ = true;
      pending_dev_gone_ = true;
      // Immediately clear live snapshot so main loop sends VEL 0 0 without waiting for cleanup!
      portENTER_CRITICAL(&mux_);
      snap_.connected = false;
      snap_.is_t16000m = false;
      snap_.x = 0.0f;
      snap_.y = 0.0f;
      snap_.trigger = false;
      snap_.sniper = false;
      snap_.buttons = 0;
      snap_.pov = 0x0F;
      strncpy(snap_.name, "None", sizeof(snap_.name) - 1);
      snap_.name[sizeof(snap_.name) - 1] = '\0';
      portEXIT_CRITICAL(&mux_);
    }
  }
}

void UsbJoystick::openPendingDevice(uint8_t addr) {
  auto client_hdl = static_cast<usb_host_client_handle_t>(client_hdl_);
  usb_device_handle_t dev_hdl = nullptr;

  if (usb_host_device_open(client_hdl, addr, &dev_hdl) != ESP_OK || !dev_hdl) {
    return;
  }

  const usb_device_desc_t* dev_desc = nullptr;
  const usb_config_desc_t* cfg_desc = nullptr;
  if (usb_host_get_device_descriptor(dev_hdl, &dev_desc) != ESP_OK || !dev_desc ||
      usb_host_get_active_config_descriptor(dev_hdl, &cfg_desc) != ESP_OK || !cfg_desc) {
    usb_host_device_close(client_hdl, dev_hdl);
    return;
  }

  // Locate first HID interface (class 0x03) with an Interrupt IN endpoint
  bool found_hid = false;
  uint8_t found_intf = 0;
  uint8_t found_alt = 0;
  uint8_t found_ep = 0;
  uint16_t found_mps = 64;
  uint16_t found_hid_desc_len = 0;

  int offset = 0;
  bool in_hid_intf = false;
  const usb_standard_desc_t* cur = reinterpret_cast<const usb_standard_desc_t*>(cfg_desc);
  while (cur != nullptr) {
    if (cur->bDescriptorType == USB_B_DESCRIPTOR_TYPE_INTERFACE && cur->bLength >= USB_INTF_DESC_SIZE) {
      const auto* intf = reinterpret_cast<const usb_intf_desc_t*>(cur);
      if (intf->bInterfaceClass == USB_CLASS_HID) {
        in_hid_intf = true;
        found_intf = intf->bInterfaceNumber;
        found_alt = intf->bAlternateSetting;
        found_ep = 0;
        found_hid_desc_len = 0;
      } else {
        in_hid_intf = false;
      }
    } else if (in_hid_intf && cur->bDescriptorType == 0x21 && cur->bLength >= 9) {
      // HID class descriptor: bytes 7..8 are wDescriptorLength (LE)
      const uint8_t* raw = reinterpret_cast<const uint8_t*>(cur);
      found_hid_desc_len = static_cast<uint16_t>(raw[7] | (static_cast<uint16_t>(raw[8]) << 8));
    } else if (in_hid_intf && cur->bDescriptorType == USB_B_DESCRIPTOR_TYPE_ENDPOINT && cur->bLength >= USB_EP_DESC_SIZE) {
      const auto* ep = reinterpret_cast<const usb_ep_desc_t*>(cur);
      if (USB_EP_DESC_GET_XFERTYPE(ep) == USB_TRANSFER_TYPE_INTR &&
          USB_EP_DESC_GET_EP_DIR(ep) == 1) {
        found_ep = ep->bEndpointAddress;
        found_mps = static_cast<uint16_t>(USB_EP_DESC_GET_MPS(ep));
        if (found_mps == 0) found_mps = 8;
        if (found_mps > IN_XFER_BUF_SIZE) found_mps = IN_XFER_BUF_SIZE;
        found_hid = true;
        break;
      }
    }
    cur = usb_parse_next_descriptor(cur, cfg_desc->wTotalLength, &offset);
  }

  if (!found_hid) {
    usb_host_device_close(client_hdl, dev_hdl);
    return;
  }

  if (usb_host_interface_claim(client_hdl, dev_hdl, found_intf, found_alt) != ESP_OK) {
    usb_host_device_close(client_hdl, dev_hdl);
    return;
  }

  dev_hdl_ = dev_hdl;
  intf_num_ = found_intf;
  alt_setting_ = found_alt;
  in_ep_addr_ = found_ep;
  in_ep_mps_ = found_mps;
  hid_desc_len_ = found_hid_desc_len;
  intf_claimed_ = true;
  closing_ = false;
  active_vid_ = dev_desc->idVendor;
  active_pid_ = dev_desc->idProduct;
  is_t16000m_ = (active_vid_ == T16000M_VID && active_pid_ == T16000M_PID);
  generic_layout_ = GenericHidLayout{};

  // Read cached product string descriptor into fixed buffer (zero heap!)
  active_name_[0] = '\0';
  usb_device_info_t info = {};
  if (usb_host_device_info(dev_hdl, &info) == ESP_OK && info.str_desc_product) {
    copyUsbStringAscii(info.str_desc_product, active_name_, sizeof(active_name_));
  }
  if (!active_name_[0]) {
    if (is_t16000m_) {
      strncpy(active_name_, "Thrustmaster T.16000M", sizeof(active_name_) - 1);
    } else {
      snprintf(active_name_, sizeof(active_name_), "USB HID %04X:%04X",
               static_cast<unsigned>(active_vid_), static_cast<unsigned>(active_pid_));
    }
    active_name_[sizeof(active_name_) - 1] = '\0';
  }

  // For generic HID devices, fetch HID Report Descriptor once via control transfer
  if (!is_t16000m_ && ctrl_xfer_ != nullptr && hid_desc_len_ > 0) {
    auto* cx = static_cast<usb_transfer_t*>(ctrl_xfer_);
    size_t want_len = hid_desc_len_;
    if (want_len > CTRL_XFER_BUF_SIZE - USB_SETUP_PACKET_SIZE) {
      want_len = CTRL_XFER_BUF_SIZE - USB_SETUP_PACKET_SIZE;
    }
    auto* setup = reinterpret_cast<usb_setup_packet_t*>(cx->data_buffer);
    setup->bmRequestType = USB_BM_REQUEST_TYPE_DIR_IN | USB_BM_REQUEST_TYPE_TYPE_STANDARD | USB_BM_REQUEST_TYPE_RECIP_INTERFACE;
    setup->bRequest = USB_B_REQUEST_GET_DESCRIPTOR;
    setup->wValue = static_cast<uint16_t>(0x22U << 8);  // HID Report Descriptor
    setup->wIndex = intf_num_;
    setup->wLength = static_cast<uint16_t>(want_len);

    cx->device_handle = dev_hdl;
    cx->bEndpointAddress = 0;
    cx->num_bytes = static_cast<int>(USB_SETUP_PACKET_SIZE + want_len);
    cx->callback = ctrlTransferCbTrampoline;
    cx->context = this;

    ctrl_done_ = false;
    ctrl_ok_ = false;
    ctrl_actual_len_ = 0;
    if (usb_host_transfer_submit_control(client_hdl, cx) == ESP_OK) {
      uint32_t wait_start = millis();
      while (!ctrl_done_ && !closing_ && (millis() - wait_start) < 250UL) {
        usb_host_client_handle_events(client_hdl, pdMS_TO_TICKS(10));
      }
      if (ctrl_done_ && ctrl_ok_ && ctrl_actual_len_ > USB_SETUP_PACKET_SIZE) {
        parseHidReportDesc(cx->data_buffer + USB_SETUP_PACKET_SIZE,
                           ctrl_actual_len_ - USB_SETUP_PACKET_SIZE);
      }
    }
  }

  if (closing_) {
    closeActiveDevice();
    return;
  }

  // Publish connected state
  portENTER_CRITICAL(&mux_);
  snap_.connected = true;
  snap_.is_t16000m = is_t16000m_;
  snap_.vid = active_vid_;
  snap_.pid = active_pid_;
  strncpy(snap_.name, active_name_, sizeof(snap_.name) - 1);
  snap_.name[sizeof(snap_.name) - 1] = '\0';
  snap_.x = 0.0f;
  snap_.y = 0.0f;
  snap_.speed_pct = is_t16000m_ ? 100 : 80;
  snap_.pov = 0x0F;
  snap_.buttons = 0;
  snap_.trigger = false;
  snap_.sniper = false;
  snap_.last_rx_ms = millis();
  prev_buttons_ = 0;
  portEXIT_CRITICAL(&mux_);

  // Submit reusable Interrupt IN transfer
  auto* ix = static_cast<usb_transfer_t*>(in_xfer_);
  ix->device_handle = dev_hdl;
  ix->bEndpointAddress = in_ep_addr_;
  ix->num_bytes = static_cast<int>(in_ep_mps_);
  ix->callback = inTransferCbTrampoline;
  ix->context = this;

  in_xfer_inflight_ = true;
  if (usb_host_transfer_submit(ix) != ESP_OK) {
    in_xfer_inflight_ = false;
    closeActiveDevice();
    return;
  }

  Serial.printf("[USB] Connected %s (%04X:%04X) EP=0x%02X MPS=%u %s\n",
                active_name_, static_cast<unsigned>(active_vid_),
                static_cast<unsigned>(active_pid_), static_cast<unsigned>(in_ep_addr_),
                static_cast<unsigned>(in_ep_mps_),
                is_t16000m_ ? "[T.16000M native]" : "[Generic HID]");
}

void UsbJoystick::closeActiveDevice() {
  if (!dev_hdl_) return;
  auto client_hdl = static_cast<usb_host_client_handle_t>(client_hdl_);
  auto dev_hdl = static_cast<usb_device_handle_t>(dev_hdl_);

  closing_ = true;

  if (intf_claimed_ && in_ep_addr_ != 0) {
    usb_host_endpoint_halt(dev_hdl, in_ep_addr_);
    usb_host_endpoint_flush(dev_hdl, in_ep_addr_);
    usb_host_endpoint_clear(dev_hdl, in_ep_addr_);
  }

  // Drain any canceling IN transfer callback cleanly before releasing interface
  uint32_t wait_start = millis();
  while (in_xfer_inflight_ && (millis() - wait_start) < 120UL) {
    usb_host_client_handle_events(client_hdl, pdMS_TO_TICKS(10));
  }

  if (intf_claimed_) {
    usb_host_interface_release(client_hdl, dev_hdl, intf_num_);
    intf_claimed_ = false;
  }
  usb_host_device_close(client_hdl, dev_hdl);

  dev_hdl_ = nullptr;
  in_ep_addr_ = 0;
  in_xfer_inflight_ = false;
  closing_ = false;
  is_t16000m_ = false;

  portENTER_CRITICAL(&mux_);
  snap_.connected = false;
  snap_.is_t16000m = false;
  snap_.vid = 0;
  snap_.pid = 0;
  snap_.x = 0.0f;
  snap_.y = 0.0f;
  snap_.trigger = false;
  snap_.sniper = false;
  snap_.buttons = 0;
  snap_.pov = 0x0F;
  strncpy(snap_.name, "None", sizeof(snap_.name) - 1);
  snap_.name[sizeof(snap_.name) - 1] = '\0';
  prev_buttons_ = 0;
  portEXIT_CRITICAL(&mux_);

  Serial.println("[USB] Joystick disconnected cleanly");
}

void UsbJoystick::onCtrlTransfer(void* xfer_ptr) {
  auto* xfer = static_cast<usb_transfer_t*>(xfer_ptr);
  if (!xfer) return;
  ctrl_ok_ = (xfer->status == USB_TRANSFER_STATUS_COMPLETED);
  ctrl_actual_len_ = xfer->actual_num_bytes > 0 ? static_cast<size_t>(xfer->actual_num_bytes) : 0;
  ctrl_done_ = true;
}

void UsbJoystick::onInTransfer(void* xfer_ptr) {
  auto* xfer = static_cast<usb_transfer_t*>(xfer_ptr);
  in_xfer_inflight_ = false;
  if (!xfer || closing_ || dev_hdl_ == nullptr) return;

  if (xfer->status == USB_TRANSFER_STATUS_COMPLETED && xfer->actual_num_bytes > 0) {
    parseReport(xfer->data_buffer, static_cast<size_t>(xfer->actual_num_bytes));
  } else if (xfer->status == USB_TRANSFER_STATUS_NO_DEVICE ||
             xfer->status == USB_TRANSFER_STATUS_CANCELED) {
    return;
  }

  // Resubmit static DMA transfer (zero allocations)
  if (!closing_ && dev_hdl_ != nullptr) {
    in_xfer_inflight_ = true;
    if (usb_host_transfer_submit(xfer) != ESP_OK) {
      in_xfer_inflight_ = false;
    }
  }
}

float UsbJoystick::shapeAxis(float raw_norm) {
  if (raw_norm > 1.0f) raw_norm = 1.0f;
  if (raw_norm < -1.0f) raw_norm = -1.0f;
  float mag = fabsf(raw_norm);
  if (mag < STICK_DEADZONE) return 0.0f;
  float scaled = (mag - STICK_DEADZONE) / (1.0f - STICK_DEADZONE);
  float shaped = powf(scaled, STICK_EXPO);
  return raw_norm < 0.0f ? -shaped : shaped;
}

void UsbJoystick::commitParsedState(float nx, float ny, uint16_t buttons, uint8_t pov, uint8_t speed_pct) {
  // POV hat micro-nudge when stick is centered
  if (nx == 0.0f && ny == 0.0f && pov <= 7) {
    switch (pov) {
      case 0: ny =  POV_NUDGE; break;                          // N (+D)
      case 1: nx =  POV_DIAG;  ny =  POV_DIAG;  break;         // NE
      case 2: nx =  POV_NUDGE; break;                          // E (+X)
      case 3: nx =  POV_DIAG;  ny = -POV_DIAG;  break;         // SE
      case 4: ny = -POV_NUDGE; break;                          // S (-D)
      case 5: nx = -POV_DIAG;  ny = -POV_DIAG;  break;         // SW
      case 6: nx = -POV_NUDGE; break;                          // W (-X)
      case 7: nx = -POV_DIAG;  ny =  POV_DIAG;  break;         // NW
      default: break;
    }
  }

  uint64_t now_us = static_cast<uint64_t>(esp_timer_get_time());
  uint32_t now_ms = millis();

  portENTER_CRITICAL(&mux_);
  uint16_t rising = static_cast<uint16_t>(buttons & ~prev_buttons_);
  prev_buttons_ = buttons;

  // Btn 1 (bit 0) trigger with 450 ms lockout
  if ((rising & 0x0001U) && (now_us - last_trigger_us_ >= TRIGGER_LOCKOUT_US)) {
    last_trigger_us_ = now_us;
    lat_trigger_ = true;
  }
  // Btn 3 (bit 2) optional operator home
  if (rising & 0x0004U) {
    lat_home_ = true;
  }
  // Btn 4 (bit 3) optional operator mute toggle
  if (rising & 0x0008U) {
    lat_mute_ = true;
  }

  snap_.x = nx;
  snap_.y = ny;
  snap_.buttons = buttons;
  snap_.pov = pov;
  snap_.speed_pct = speed_pct;
  snap_.trigger = (buttons & 0x0001U) != 0;
  snap_.sniper = (buttons & 0x0002U) != 0;
  snap_.last_rx_ms = now_ms;
  portEXIT_CRITICAL(&mux_);
}

void UsbJoystick::parseReport(const uint8_t* buf, size_t len) {
  if (!buf || len == 0) return;
  if (is_t16000m_) {
    parseT16000MReport(buf, len);
  } else {
    parseGenericHidReport(buf, len);
  }
}

void UsbJoystick::parseT16000MReport(const uint8_t* buf, size_t len) {
  // Thrustmaster T.16000M FCS (044F:B10A):
  //   Native 9-byte report (Bytes 0..8), or 10-byte report with 1-byte Report ID prefix.
  if (len < 9) return;
  const uint8_t* p = buf;
  if (len >= 10) {
    bool shifted_14bit_ok = ((buf[5] & 0xC0U) == 0) && ((buf[7] & 0xC0U) == 0);
    bool unshifted_14bit_ok = ((buf[4] & 0xC0U) == 0) && ((buf[6] & 0xC0U) == 0);
    if (len == 10 && shifted_14bit_ok) {
      p = buf + 1;
    } else if (!unshifted_14bit_ok && shifted_14bit_ok) {
      p = buf + 1;
    }
  }

  // Bytes 0-1: 16 buttons LE
  uint16_t buttons = static_cast<uint16_t>(p[0] | (static_cast<uint16_t>(p[1]) << 8));
  // Byte 2 & 0x0F: POV hat (0..7, 0x0F neutral)
  uint8_t pov = p[2] & 0x0FU;
  // Bytes 3-4 & 5-6: 14-bit LE X/Y (& 0x3FFF, center 8192)
  uint16_t raw_x = static_cast<uint16_t>((p[3] | (static_cast<uint16_t>(p[4]) << 8)) & 0x3FFFU);
  uint16_t raw_y = static_cast<uint16_t>((p[5] | (static_cast<uint16_t>(p[6]) << 8)) & 0x3FFFU);
  // Byte 8: throttle slider (0..255 -> 40%..100% of 180 mm/s)
  uint8_t throttle = p[8];

  float nx = shapeAxis((static_cast<float>(raw_x) - 8192.0f) / 8192.0f);
  // Invert Y so pushing stick forward = +D (into cabinet)
  float ny = shapeAxis(-(static_cast<float>(raw_y) - 8192.0f) / 8192.0f);
  uint8_t speed_pct = static_cast<uint8_t>(40U + ((static_cast<uint32_t>(throttle) * 60U + 127U) / 255U));
  if (speed_pct < 40) speed_pct = 40;
  if (speed_pct > 100) speed_pct = 100;

  commitParsedState(nx, ny, buttons, pov, speed_pct);
}

void UsbJoystick::parseHidReportDesc(const uint8_t* desc, size_t len) {
  // Compact zero-heap HID Report Descriptor scanner for Usage Page 0x01 (X/Y) & 0x09 (Btn 1)
  uint16_t usage_page = 0;
  uint32_t report_size = 0;
  uint32_t report_count = 0;
  int32_t logical_min = 0;
  int32_t logical_max = 255;
  uint8_t cur_report_id = 0;
  bool uses_report_id = false;
  uint16_t bit_pos = 0;

  uint16_t usages[16];
  uint8_t usage_count = 0;
  uint16_t usage_min = 0;
  bool has_usage_range = false;

  GenericHidLayout layout = {};

  size_t i = 0;
  while (i < len) {
    uint8_t hdr = desc[i++];
    if (hdr == 0xFE) {
      // Long item: skip bDataSize + bLongItemTag
      if (i + 1 >= len) break;
      uint8_t dsz = desc[i];
      i += 2 + dsz;
      continue;
    }
    uint8_t sz_code = hdr & 0x03U;
    uint8_t dsz = (sz_code == 3) ? 4 : sz_code;
    uint8_t type = (hdr >> 2) & 0x03U;
    uint8_t tag = (hdr >> 4) & 0x0FU;
    if (i + dsz > len) break;

    uint32_t uval = 0;
    for (uint8_t b = 0; b < dsz; ++b) {
      uval |= (static_cast<uint32_t>(desc[i + b]) << (8U * b));
    }
    int32_t sval = (dsz > 0) ? signExtend(uval, static_cast<uint8_t>(dsz * 8U)) : 0;
    i += dsz;

    if (type == 1) {  // Global
      switch (tag) {
        case 0x00: usage_page = static_cast<uint16_t>(uval); break;
        case 0x01: logical_min = sval; break;
        case 0x02: logical_max = sval; break;
        case 0x07: report_size = uval; break;
        case 0x08:
          if (uval != 0 && uval != cur_report_id) {
            uses_report_id = true;
            cur_report_id = static_cast<uint8_t>(uval);
            bit_pos = 0;
          }
          break;
        case 0x09: report_count = uval; break;
        default: break;
      }
    } else if (type == 2) {  // Local
      switch (tag) {
        case 0x00:
          if (usage_count < 16) usages[usage_count++] = static_cast<uint16_t>(uval);
          break;
        case 0x01:
          usage_min = static_cast<uint16_t>(uval);
          has_usage_range = true;
          break;
        default: break;
      }
    } else if (type == 0) {  // Main
      if (tag == 0x08) {  // Input
        bool is_const = (uval & 0x01U) != 0;
        if (!is_const && report_size > 0 && report_size <= 32 && report_count > 0 && report_count <= 64) {
          if (usage_page == 0x01) {  // Generic Desktop: X=0x30, Y=0x31
            for (uint32_t k = 0; k < report_count; ++k) {
              uint16_t u = 0;
              if (k < usage_count) u = usages[k];
              else if (has_usage_range) u = static_cast<uint16_t>(usage_min + k);
              uint16_t field_bit = static_cast<uint16_t>(bit_pos + k * report_size);
              if (u == 0x30 && !layout.has_x) {
                layout.has_x = true;
                layout.x_bit = field_bit;
                layout.x_size = static_cast<uint8_t>(report_size);
                layout.x_min = logical_min;
                layout.x_max = logical_max;
                layout.uses_report_id = uses_report_id;
                layout.report_id = cur_report_id;
              } else if (u == 0x31 && !layout.has_y) {
                layout.has_y = true;
                layout.y_bit = field_bit;
                layout.y_size = static_cast<uint8_t>(report_size);
                layout.y_min = logical_min;
                layout.y_max = logical_max;
              }
            }
          } else if (usage_page == 0x09 && !layout.has_btn1) {  // Button page
            if (!uses_report_id || cur_report_id == layout.report_id || !layout.has_x) {
              layout.has_btn1 = true;
              layout.btn1_bit = bit_pos;
            }
          }
        }
        bit_pos = static_cast<uint16_t>(bit_pos + report_size * report_count);
      }
      // Clear local items after every Main item
      usage_count = 0;
      has_usage_range = false;
    }
  }

  if (layout.has_x && layout.has_y && layout.x_max > layout.x_min && layout.y_max > layout.y_min) {
    layout.valid = true;
    generic_layout_ = layout;
  }
}

int32_t UsbJoystick::extractBits(const uint8_t* buf, size_t len, uint16_t bit_off,
                                 uint8_t bit_size, bool is_signed) {
  if (bit_size == 0 || bit_size > 32) return 0;
  uint32_t acc = 0;
  for (uint8_t b = 0; b < bit_size; ++b) {
    uint16_t pos = static_cast<uint16_t>(bit_off + b);
    size_t byte_idx = pos >> 3;
    if (byte_idx >= len) break;
    uint8_t bit_val = (buf[byte_idx] >> (pos & 7U)) & 1U;
    acc |= (static_cast<uint32_t>(bit_val) << b);
  }
  return is_signed ? signExtend(acc, bit_size) : static_cast<int32_t>(acc);
}

void UsbJoystick::parseGenericHidReport(const uint8_t* buf, size_t len) {
  float nx = 0.0f;
  float ny = 0.0f;
  uint16_t buttons = 0;

  if (generic_layout_.valid) {
    const uint8_t* payload = buf;
    size_t plen = len;
    if (generic_layout_.uses_report_id) {
      if (len < 2 || buf[0] != generic_layout_.report_id) return;
      payload = buf + 1;
      plen = len - 1;
    }
    int32_t rx = extractBits(payload, plen, generic_layout_.x_bit,
                             generic_layout_.x_size, generic_layout_.x_min < 0);
    int32_t ry = extractBits(payload, plen, generic_layout_.y_bit,
                             generic_layout_.y_size, generic_layout_.y_min < 0);
    float x_mid = 0.5f * static_cast<float>(generic_layout_.x_min + generic_layout_.x_max);
    float x_half = 0.5f * static_cast<float>(generic_layout_.x_max - generic_layout_.x_min);
    float y_mid = 0.5f * static_cast<float>(generic_layout_.y_min + generic_layout_.y_max);
    float y_half = 0.5f * static_cast<float>(generic_layout_.y_max - generic_layout_.y_min);
    if (x_half > 0.0f) nx = shapeAxis((static_cast<float>(rx) - x_mid) / x_half);
    if (y_half > 0.0f) ny = shapeAxis(-(static_cast<float>(ry) - y_mid) / y_half);
    if (generic_layout_.has_btn1) {
      int32_t b1 = extractBits(payload, plen, generic_layout_.btn1_bit, 1, false);
      if (b1) buttons |= 0x0001U;
    }
  } else if (len >= 3) {
    // Minimal byte-level fallback: 8-bit X, 8-bit Y, Btn1 in byte 2 bit 0
    nx = shapeAxis((static_cast<float>(buf[0]) - 128.0f) / 128.0f);
    ny = shapeAxis(-(static_cast<float>(buf[1]) - 128.0f) / 128.0f);
    if (buf[2] & 0x01U) buttons |= 0x0001U;
  } else {
    return;
  }

  commitParsedState(nx, ny, buttons, 0x0F, 80);
}

#else  // !NC_USB_HOST_T16000M (classic ESP32-WROOM-32 stub)

void UsbJoystick::begin() {}

#endif

void UsbJoystick::poll(JoystickSnapshot& out_snap, JoystickEvents& out_events) {
  out_events = JoystickEvents{};
  portENTER_CRITICAL(&mux_);
  out_snap = snap_;
  out_events.trigger_pressed = lat_trigger_;
  out_events.home_pressed = lat_home_;
  out_events.mute_pressed = lat_mute_;
  lat_trigger_ = false;
  lat_home_ = false;
  lat_mute_ = false;
  portEXIT_CRITICAL(&mux_);

  if (out_snap.connected != prev_connected_) {
    prev_connected_ = out_snap.connected;
    out_events.connect_changed = true;
  }
}

void UsbJoystick::snapshot(JoystickSnapshot& out_snap) const {
  portENTER_CRITICAL(&mux_);
  out_snap = snap_;
  portEXIT_CRITICAL(&mux_);
}
