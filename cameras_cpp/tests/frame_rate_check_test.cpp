// Off-Pi unit test for FrameRateCheck. Build and run (from cameras_cpp/):
//   g++ -std=c++17 -Isrc tests/frame_rate_check_test.cpp src/frame_rate_check.cpp -o /tmp/frame_rate_check_test
//   /tmp/frame_rate_check_test
#include "frame_rate_check.h"

#include <cstdint>
#include <cstdio>
#include <string>

static int failures = 0;
#define CHECK(cond)                                                   \
  do {                                                                \
    if (!(cond)) {                                                    \
      std::fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); \
      ++failures;                                                     \
    }                                                                 \
  } while (0)

static bool has(const std::string& s, const char* part) {
  return s.find(part) != std::string::npos;
}

// Feed `n` frames spaced `interval_ns` apart; return the first non-empty
// report (or "" if none came).
static std::string run(FrameRateCheck& c, int n, int64_t interval_ns,
                       int64_t duration_us, int64_t start_ns = 1000000000) {
  std::string report;
  for (int i = 0; i < n; ++i) {
    std::string r = c.feed(start_ns + i * interval_ns, duration_us);
    if (!r.empty() && report.empty()) report = r;
  }
  return report;
}

static void test_good_60() {
  FrameRateCheck c(60, 24.0, 120);
  CHECK(run(c, 120, 16666667, 16666).empty());  // 119 intervals: not yet
  std::string r = c.feed(1000000000 + 120LL * 16666667, 16666);
  CHECK(has(r, "info: frame rate check: measured 60.0 fps"));
  CHECK(has(r, "FrameDuration 16666 us"));
  CHECK(!has(r, "warn"));
  // Reports once per play.
  CHECK(run(c, 300, 16666667, 16666, 5000000000).empty());
}

static void test_12mhz_without_key() {
  FrameRateCheck c(60, 24.0, 120);
  std::string r = run(c, 200, 33333333, 16666);
  CHECK(has(r, "warn: frame rate check: measured 30.0 fps, expected 60"));
  CHECK(has(r, "sensor_clock_mhz 24"));
  CHECK(has(r, "docs/camera-settings.md"));
}

static void test_24mhz_module_keyed_12() {
  FrameRateCheck c(60, 12.0, 120);
  std::string r = run(c, 200, 8333333, 8333);
  CHECK(has(r, "warn: frame rate check: measured 120.0 fps, expected 60"));
  CHECK(has(r, "sensor_clock_mhz 12"));
}

static void test_12mhz_keyed_12_is_fine() {
  FrameRateCheck c(60, 12.0, 120);
  std::string r = run(c, 200, 16666667, 8333);
  CHECK(has(r, "info: frame rate check: measured 60.0 fps"));
  CHECK(has(r, "FrameDuration 8333 us"));
}

static void test_dropped_frames_do_not_warn() {
  FrameRateCheck c(60, 24.0, 120);
  std::string report;
  int64_t t = 1000000000;
  for (int i = 0; i < 200 && report.empty(); ++i) {
    t += (i % 10 == 9) ? 2 * 16666667 : 16666667;  // every 10th frame dropped
    report = c.feed(t, 16666);
  }
  CHECK(has(report, "info: frame rate check: measured 60.0 fps"));
}

static void test_within_tolerance_and_beyond() {
  FrameRateCheck ok(60, 24.0, 120);
  CHECK(has(run(ok, 200, 18000000, 16666), "info:"));    // 55.6 fps, -7%
  FrameRateCheck bad(60, 24.0, 120);
  CHECK(has(run(bad, 200, 19000000, 16666), "warn:"));   // 52.6 fps, -12%
}

static void test_missing_duration_and_bad_timestamps() {
  FrameRateCheck c(60, 24.0, 120);
  std::string report;
  for (int i = 0; i < 300 && report.empty(); ++i) {
    // Every other timestamp repeats: zero intervals are ignored, not counted.
    report = c.feed(1000000000 + static_cast<int64_t>(i / 2) * 16666667, -1);
  }
  CHECK(has(report, "measured 60.0 fps"));
  CHECK(has(report, "FrameDuration n/a"));
}

static void test_reset_reports_again() {
  FrameRateCheck c(60, 24.0, 120);
  CHECK(!run(c, 200, 16666667, 16666).empty());
  c.reset();
  CHECK(!run(c, 200, 16666667, 16666, 9000000000).empty());
}

int main() {
  test_good_60();
  test_12mhz_without_key();
  test_24mhz_module_keyed_12();
  test_12mhz_keyed_12_is_fine();
  test_dropped_frames_do_not_warn();
  test_within_tolerance_and_beyond();
  test_missing_duration_and_bad_timestamps();
  test_reset_reports_again();
  if (failures) {
    std::fprintf(stderr, "frame_rate_check_test: %d failure(s)\n", failures);
    return 1;
  }
  std::printf("frame_rate_check_test: all passed\n");
  return 0;
}
