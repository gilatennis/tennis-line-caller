#pragma once
#include <cstddef>
#include <cstdint>

/**
 * SEI: Supplemental Enhancement Information.
 * We package the frame's capture_ns (realtime sensor timestamp) into a
 * user_data_unregistered SEI NAL unit (H.264 NAL type 6) and send it as a
 * standalone RTP packet sharing the frame's RTP timestamp, immediately before
 * the frame's slice packets. A receiver groups them by timestamp and extracts
 * capture_ns to align frames from multiple cameras on an absolute time scale.
 */

// Start code (4 bytes) + worst-case NAL size after emulation prevention.
// The bare NAL is ~30 bytes; EP expansion can add a handful of 0x03 escapes.
constexpr size_t kSeiAnnexBMaxSize = 4 + 64;

/**
 * Build a bare SEI NAL unit (NAL header 0x06 + payload) carrying capture_ns.
 * No Annex-B start code. Returns the NAL length in bytes, or 0 if out_cap is
 * too small.
 */
size_t build_sei_nal(uint64_t capture_ns, uint8_t* out, size_t out_cap);

/**
 * Build a complete Annex-B SEI NAL: a 00 00 00 01 start code followed by the
 * NAL unit. This is the form the RTP packetizer expects (it scans for start
 * codes to locate NAL boundaries). Returns total length, or 0 on failure.
 */
size_t build_sei_annexb(uint64_t capture_ns, uint8_t* out, size_t out_cap);
