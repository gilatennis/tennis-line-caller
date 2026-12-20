#include "pending_timestamps.h"

void PendingTimestamps::put(int64_t pts, uint64_t capture_ns) {
  entries_.emplace_back(pts, capture_ns);
  if (entries_.size() > kCapacity) entries_.pop_front();
}

std::optional<uint64_t> PendingTimestamps::take(int64_t pts) {
  for (auto it = entries_.begin(); it != entries_.end(); ++it) {
    if (it->first == pts) {
      uint64_t value = it->second;
      entries_.erase(it);
      return value;
    }
  }
  return std::nullopt;
}
