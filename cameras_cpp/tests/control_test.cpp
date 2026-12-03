// Off-Pi unit test for the control protocol, cameras.json lookup and IPv4
// validation. Build and run (from cameras_cpp/):
//   g++ -std=c++17 -Isrc tests/control_test.cpp src/command_listener.cpp src/system_config.cpp src/time_source.cpp $(pkg-config --cflags --libs libcjson) -pthread -o /tmp/control_test
//   /tmp/control_test
#include "command_listener.h"
#include "system_config.h"
#include "time_source.h"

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

static void test_parse_control() {
  ControlMessage m;
  CHECK(parse_control_message("play", m) && m.cmd == StreamCommand::Play);
  CHECK(parse_control_message("stop\n", m) && m.cmd == StreamCommand::Stop);
  CHECK(parse_control_message("quit\r\n", m) && m.cmd == StreamCommand::Quit);
  CHECK(parse_control_message("discover", m) &&
        m.cmd == StreamCommand::Discover && !m.claimClock);
  CHECK(parse_control_message("discover sync", m) &&
        m.cmd == StreamCommand::Discover && m.claimClock);
  CHECK(parse_control_message("discover", m) && !m.claimClock);  // reset
  CHECK(!parse_control_message("", m));
  CHECK(!parse_control_message("gain=2.0", m));
  CHECK(!parse_control_message("discover syncx", m));
}

static const char* kCameras = R"({
  "control_port": 6001,
  "cameras": [
    {"hostname": "pi-camera-0", "id": 0, "position": "BASELINE_NEAR", "stream_port": 5000},
    {"hostname": "pi-camera-5", "id": 5, "position": "BASELINE_FAR", "stream_port": 5005,
     "ips": ["192.168.18.205"]}
  ]})";

static void test_cameras_json() {
  SystemConfig c;
  std::string err;
  CHECK(parse_cameras_json(kCameras, "pi-camera-5", c, err));
  CHECK(c.camera_id == 5);
  CHECK(c.position == "BASELINE_FAR");
  CHECK(c.stream_port == 5005);
  CHECK(c.control_port == 6001);
  CHECK(c.hostname == "pi-camera-5");

  SystemConfig u;
  CHECK(parse_cameras_json(kCameras, "pi-camera-9", u, err));  // unassigned
  CHECK(u.camera_id == -1);
  CHECK(u.stream_port == 0);

  SystemConfig d;
  CHECK(parse_cameras_json(R"({"cameras":[]})", "pi-camera-0", d, err));
  CHECK(d.control_port == 6000);

  SystemConfig bad;
  CHECK(!parse_cameras_json("{", "pi-camera-0", bad, err));
  CHECK(!parse_cameras_json(R"({"x":1})", "pi-camera-0", bad, err));
  CHECK(!parse_cameras_json(R"({"cameras":[{"hostname":"pi-camera-0"}]})",
                            "pi-camera-0", bad, err));
}

static void test_ipv4() {
  CHECK(is_ipv4("192.168.18.46"));
  CHECK(!is_ipv4("192.168.18"));
  CHECK(!is_ipv4("192.168.18.256"));
  CHECK(!is_ipv4("1.2.3.4; reboot"));
  CHECK(!is_ipv4(""));
}

int main() {
  test_parse_control();
  test_cameras_json();
  test_ipv4();
  if (failures) {
    std::fprintf(stderr, "control_test: %d failure(s)\n", failures);
    return 1;
  }
  std::printf("control_test: all passed\n");
  return 0;
}
