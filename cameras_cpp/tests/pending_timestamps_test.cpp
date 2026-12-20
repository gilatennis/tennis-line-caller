// Off-Pi unit test for PendingTimestamps. Build and run (from cameras_cpp/):
//   g++ -std=c++17 -Isrc tests/pending_timestamps_test.cpp src/pending_timestamps.cpp -o /tmp/pending_timestamps_test
//   /tmp/pending_timestamps_test
#include "pending_timestamps.h"

#include <cstdint>
#include <cstdio>

static int failures = 0;
#define CHECK(cond)                                                   \
  do {                                                                \
    if (!(cond)) {                                                    \
      std::fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); \
      ++failures;                                                     \
    }                                                                 \
  } while (0)

static void test_take_returns_put_value() {
  PendingTimestamps p;
  p.put(900, 123);
  auto v = p.take(900);
  CHECK(v.has_value() && *v == 123);
  CHECK(!p.take(900).has_value());
}

static void test_unknown_pts_is_empty() {
  PendingTimestamps p;
  p.put(900, 123);
  CHECK(!p.take(1800).has_value());
}

static void test_bounded_evicts_oldest() {
  PendingTimestamps p;
  for (int64_t i = 0; i < 65; ++i) p.put(i * 1500, 1000 + i);
  CHECK(!p.take(0).has_value());
  auto last = p.take(64 * 1500);
  CHECK(last.has_value() && *last == 1064);
  auto second = p.take(1500);
  CHECK(second.has_value() && *second == 1001);
}

int main() {
  test_take_returns_put_value();
  test_unknown_pts_is_empty();
  test_bounded_evicts_oldest();
  if (failures == 0) std::puts("pending_timestamps_test: all passed");
  return failures == 0 ? 0 : 1;
}
