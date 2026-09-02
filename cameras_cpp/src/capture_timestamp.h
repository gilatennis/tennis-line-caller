#pragma once
#include <cstddef>
#include <cstdint>

#include "libcamera/request.h"

/**
 * Frame capture timestamping: maps a libcamera request's sensor timestamp onto
 * the realtime (wall-clock) domain and packages it into a H.264 SEI NAL unit
 * carried on the wire so receivers can align frames across cameras.
 *
 * The H.264 over RTP media clock is a fixed 90 kHz (RFC 6184), so we carry the
 * capture timestamp two ways:
 *   - capture_ns (realtime nanoseconds) embedded in a user_data_unregistered
 *     SEI NAL (type 6), sent as a standalone RTP packet sharing the frame's RTP
 *     timestamp.
 *   - the frame's RTP timestamp itself, expressed in 90 kHz ticks derived from
 *     capture_ns (see ns_to_ticks / ticks_to_ns).
 */

// Start code (4 bytes) + worst-case NAL size after emulation prevention.
// The bare NAL is ~30 bytes; EP expansion can add a handful of 0x03 escapes.
constexpr size_t kSeiAnnexBMaxSize = 4 + 64;

/**
 * Realtime capture timestamp (nanoseconds) for a completed request, derived
 * from the sensor's monotonic timestamp offset to CLOCK_REALTIME. Falls back
 * to the current monotonic time (with the same offset) if the sensor timestamp
 * is missing.
 */
uint64_t capture_timestamp_for_request(const libcamera::Request* req);

/**
 * capture_ns [ns] -> 90 kHz ticks. Decomposed to avoid 64-bit overflow: each
 * whole 1 ms contributes 90 ticks.
 */
uint64_t ns_to_ticks(uint64_t capture_ns);

/**
 * 90 kHz ticks -> ns. Exact inverse of ns_to_ticks (round-trip error < 1 tick
 * ≈ 11.1 us).
 */
int64_t ticks_to_ns(uint64_t ticks);

/**
 * Build a bare SEI NAL unit (NAL header 0x06 + payload) carrying capture_ns.
 * No Annex-B start code. Returns the NAL length in bytes, or 0 if out_cap is
 * too small.
 */
size_t build_capture_timestamp_sei(uint64_t capture_ns, uint8_t* out,
                                   size_t out_cap);

/**
 * Build a complete Annex-B SEI NAL: a 00 00 00 01 start code followed by the
 * NAL unit. This is the form the RTP packetizer expects (it scans for start
 * codes to locate NAL boundaries). Returns total length, or 0 on failure.
 */
size_t build_capture_timestamp_sei_annexb(uint64_t capture_ns, uint8_t* out,
                                          size_t out_cap);
