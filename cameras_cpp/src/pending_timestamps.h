#pragma once

#include <cstddef>
#include <cstdint>
#include <deque>
#include <optional>
#include <utility>

// Capture timestamps waiting for their encoded frame. The hardware encoder
// can return frame n after frame n+1 has been submitted, so the SEI for a
// frame is sent when its packet comes out (matched by pts), not when the raw
// frame goes in. Bounded: the oldest entry is dropped past kCapacity.
class PendingTimestamps {
  public:
    static constexpr std::size_t kCapacity = 64;

    void put(int64_t pts, uint64_t capture_ns);
    // The capture_ns put for `pts`, removed; empty if unknown.
    std::optional<uint64_t> take(int64_t pts);

  private:
    std::deque<std::pair<int64_t, uint64_t>> entries_;
};
