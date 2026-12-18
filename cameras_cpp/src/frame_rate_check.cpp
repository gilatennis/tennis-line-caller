#include "frame_rate_check.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <sstream>

FrameRateCheck::FrameRateCheck(int target_fps, double sensor_clock_mhz,
                               int intervals)
    : targetFps_(target_fps),
      sensorClockMhz_(sensor_clock_mhz),
      intervals_(intervals) {
  gaps_.reserve(intervals_);
}

void FrameRateCheck::reset() {
  lastNs_ = -1;
  reported_ = false;
  gaps_.clear();
}

std::string FrameRateCheck::feed(int64_t sensor_ns, int64_t frame_duration_us) {
  if (reported_) return "";
  if (lastNs_ >= 0 && sensor_ns > lastNs_) gaps_.push_back(sensor_ns - lastNs_);
  if (lastNs_ < 0 || sensor_ns > lastNs_) lastNs_ = sensor_ns;
  if (static_cast<int>(gaps_.size()) < intervals_) return "";

  reported_ = true;
  // Median: an occasional dropped frame (a doubled gap) does not move it.
  std::nth_element(gaps_.begin(), gaps_.begin() + gaps_.size() / 2, gaps_.end());
  const int64_t median_ns = gaps_[gaps_.size() / 2];
  const double fps = 1e9 / static_cast<double>(median_ns);
  const bool ok = std::fabs(fps - targetFps_) <= 0.10 * targetFps_;

  char fpsText[32];
  std::snprintf(fpsText, sizeof(fpsText), "%.1f", fps);
  const std::string duration = frame_duration_us < 0
                                   ? std::string("n/a")
                                   : std::to_string(frame_duration_us) + " us";
  const int64_t median_us = (median_ns + 500) / 1000;

  std::ostringstream out;
  if (ok) {
    out << "info: frame rate check: measured " << fpsText
        << " fps (median interval " << median_us
        << " us), libcamera FrameDuration " << duration << ", target "
        << targetFps_;
  } else {
    out << "warn: frame rate check: measured " << fpsText << " fps, expected "
        << targetFps_ << " (median interval " << median_us
        << " us, libcamera FrameDuration " << duration << ", sensor_clock_mhz "
        << sensorClockMhz_
        << "). The module's crystal may not match sensor_clock_mhz in "
           "cameras.json: check its marking (12.000 or 24.000); see "
           "docs/camera-settings.md, \"Known issue: 12 MHz modules\"";
  }
  return out.str();
}
