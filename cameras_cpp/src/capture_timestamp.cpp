#include "capture_timestamp.h"

#include <cstring>
#include <ctime>
#include <iostream>
#include <optional>

#include "libcamera/control_ids.h"

// Marker UUID so receivers can identify OUR SEI among any others that may be
// present in the stream. Content is arbitrary; the trailing 0x00...0x01 also
// happens to exercise the emulation-prevention path (see below).
static const uint8_t kSeiUuid[16] = {
    0x47, 0x49, 0x4C, 0x41, 0x54, 0x45, 0x4E, 0x4E,   // "GILATENN"
    0x49, 0x53, 0x00, 0x00, 0x00, 0x00, 0x00, 0x01    // "IS" + reserved
};

// Emulation prevention (H.264 7.4.1 / 7.3.2.3.1): the coded bitstream must
// never contain the byte sequences 00 00 00 / 00 00 01 / 00 00 02 / 00 00 03,
// because those look like Annex-B start codes and would break NAL splitting.
// So whenever two consecutive 0x00 are followed by a value <= 0x03, we insert
// a 0x03 escape byte. The receiver reverses this (de-emulation) before parsing.
// Our UUID's trailing "...\0\0\0\0\0\1" always triggers at least one insertion.
static size_t apply_emulation_prevention(const uint8_t* src, size_t src_len,
                                         uint8_t* dst, size_t dst_cap) {
  size_t out = 0;
  int zero_count = 0;
  for (size_t i = 0; i < src_len; ++i) {
      if (zero_count >= 2 && src[i] <= 0x03) {
          if (out + 1 > dst_cap) return 0;
          dst[out++] = 0x03;      // escape byte, reset the zero-run count
          zero_count = 0;
      }
      if (out + 1 > dst_cap) return 0;
      dst[out++] = src[i];
      zero_count = (src[i] == 0x00) ? zero_count + 1 : 0;
  }
  return out;
}

uint64_t capture_timestamp_for_request(const libcamera::Request* req) {
  struct timespec rt, mono;
  clock_gettime(CLOCK_REALTIME, &rt);
  clock_gettime(CLOCK_MONOTONIC, &mono);
  int64_t realtime_ns = (int64_t)rt.tv_sec * 1000000000 + rt.tv_nsec;
  int64_t monotonic_ns = (int64_t)mono.tv_sec * 1000000000 + mono.tv_nsec;
  int64_t offset_ns = realtime_ns - monotonic_ns;

  int64_t sensor_ns;
  std::optional<long long> sensor_monotonic_ns =
      req->metadata().get(libcamera::controls::SensorTimestamp);
  if (!sensor_monotonic_ns.has_value()) {
    std::cerr << "error: failed to get sensor_monotonic_ns \n";
    sensor_ns = monotonic_ns;
  } else {
    sensor_ns = static_cast<int64_t>(sensor_monotonic_ns.value());
  }
  return static_cast<uint64_t>(sensor_ns + offset_ns);
}

uint64_t ns_to_ticks(uint64_t capture_ns) {
  return (capture_ns / 1000000) * 90               // whole 1 ms units * 90 ticks/ms
       + ((capture_ns % 1000000) * 90) / 1000000;  // fractional remainder, 0..89 ticks
}

int64_t ticks_to_ns(uint64_t ticks) {
  return (int64_t)((ticks / 90000) * 1000000000ULL)
       + (int64_t)(((ticks % 90000) * 1000000000ULL) / 90000);
}

size_t build_capture_timestamp_sei(uint64_t capture_ns, uint8_t* out,
                                   size_t out_cap) {
  // SEI message payload (user_data_unregistered, H.264 7.3.2.3.1):
  //   0x05    payload_type = 5  -> user_data_unregistered
  //   0x18    payload_size = 24 -> 16 (UUID) + 8 (capture_ns)
  //   UUID    16-byte marker (kSeiUuid)
  //   capture_ns  uint64, big-endian (network byte order)
  //   0x80    rbsp_trailing_bits: '1' stop bit then zero-pad to byte boundary
  uint8_t rbsp[1 + 1 + 16 + 8 + 1];
  size_t p = 0;
  rbsp[p++] = 0x05;
  rbsp[p++] = 0x18;
  std::memcpy(rbsp + p, kSeiUuid, 16); p += 16;
  for (int b = 7; b >= 0; --b)
      rbsp[p++] = static_cast<uint8_t>((capture_ns >> (8 * b)) & 0xFF);
  rbsp[p++] = 0x80;

  // Apply emulation prevention, then prefix the NAL header.
  uint8_t ep[sizeof(rbsp) * 2];
  size_t ep_len = apply_emulation_prevention(rbsp, p, ep, sizeof(ep));
  if (ep_len == 0 || ep_len + 1 > out_cap) return 0;
  out[0] = 0x06;   // NAL header: nal_ref_idc=0, nal_unit_type=6 (SEI)
  std::memcpy(out + 1, ep, ep_len);
  return ep_len + 1;
}

size_t build_capture_timestamp_sei_annexb(uint64_t capture_ns, uint8_t* out,
                                          size_t out_cap) {
  if (out_cap < 4) return 0;
  // Annex-B start code prefix (00 00 00 01): delimits NAL units in the byte
  // stream. The RTP packetizer scans for these to find NAL boundaries, then
  // strips the prefix before emitting a single-NAL-unit RTP packet.
  out[0] = 0x00; out[1] = 0x00; out[2] = 0x00; out[3] = 0x01;
  size_t nal_len = build_capture_timestamp_sei(capture_ns, out + 4, out_cap - 4);
  if (nal_len == 0) return 0;
  return 4 + nal_len;
}
