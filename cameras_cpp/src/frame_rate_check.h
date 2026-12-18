#pragma once
#include <cstdint>
#include <string>
#include <vector>

// Checks, once per play, that the sensor really delivers the target frame
// rate. A camera module whose crystal does not match sensor_clock_mhz in
// cameras.json runs at the wrong rate while every libcamera setting looks
// normal (docs/camera-settings.md, "Known issue: 12 MHz modules"); only the
// sensor timestamps show it.
//
// Pure (no libcamera): the caller feeds each frame's SensorTimestamp and the
// FrameDuration libcamera reports for it.
class FrameRateCheck {
  public:
    // `intervals`: how many frame intervals to measure before reporting
    // (120 = 2 s at 60 fps).
    FrameRateCheck(int target_fps, double sensor_clock_mhz, int intervals = 120);

    // Start a new measurement (call on every play).
    void reset();

    // Feed one frame. `sensor_ns` is the sensor timestamp; non-increasing
    // timestamps are skipped. `frame_duration_us` < 0 means libcamera gave
    // none. Returns a log line exactly once, after `intervals` intervals:
    // "info: ..." when the median rate is within 10% of the target,
    // "warn: ..." otherwise. Returns "" before and after.
    std::string feed(int64_t sensor_ns, int64_t frame_duration_us);

  private:
    int targetFps_;
    double sensorClockMhz_;
    int intervals_;
    int64_t lastNs_ = -1;
    bool reported_ = false;
    std::vector<int64_t> gaps_;
};
