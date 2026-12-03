// Off-Pi unit test for pi_status parsing and JSON. Build and run:
//   g++ -std=c++17 -Isrc tests/pi_status_test.cpp src/pi_status.cpp $(pkg-config --cflags --libs libcjson) -o /tmp/pi_status_test
//   /tmp/pi_status_test
#include "pi_status.h"

#include <cjson/cJSON.h>

#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <string>

static int failures = 0;
#define CHECK(cond)                                                   \
  do {                                                                \
    if (!(cond)) {                                                    \
      std::fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); \
      ++failures;                                                     \
    }                                                                 \
  } while (0)

static void test_chrony_synced() {
  auto c = parse_chrony_tracking_csv(
      "C0A8122E,192.168.18.46,3,1764770000.123,0.000000075,-0.000000049,"
      "0.000001,-12.3,0.001,0.02,0.0004,0.0001,64.0,Normal\n");
  CHECK(c.known);
  CHECK(c.synced);
  CHECK(c.source == "192.168.18.46");
  CHECK(std::fabs(c.offset_us - 0.075) < 1e-6);
}

static void test_chrony_unsynced() {
  auto c = parse_chrony_tracking_csv(
      "00000000,,0,0.000,0.000000000,0.0,0.0,0.0,0.0,0.0,1.0,1.0,0.0,"
      "Not synchronised\n");
  CHECK(c.known);
  CHECK(!c.synced);
  auto empty = parse_chrony_tracking_csv("");
  CHECK(!empty.known);
}

static void test_wireless_and_nmcli() {
  const char* proc =
      "Inter-| sta-|   Quality        |   Discarded packets               | Missed | WE\n"
      " face | tus | link level noise |  nwid  crypt   frag  retry   misc | beacon | 22\n"
      " wlan0: 0000   58.  -52.  -256        0      0      0      0     11        0\n"
      " wlan1: 0000   70.  -40.  -256        0      0      0      0      0        0\n";
  auto links = parse_proc_net_wireless(proc);
  CHECK(links.size() == 2);
  CHECK(links[0].iface == "wlan0" && links[0].level_dbm == -52);
  CHECK(links[1].iface == "wlan1" && links[1].level_dbm == -40);
  apply_nmcli_connections("wlan0:Rumah-2.4G\nwlan1:Rumah-5G\nlo:lo\n", links);
  CHECK(links[0].connection == "Rumah-2.4G");
  CHECK(links[1].connection == "Rumah-5G");
}

static void test_json_roundtrip() {
  StatusInputs in;
  in.hostname = "pi-camera-1";
  in.version = "e820454";
  in.camera_id = 1;
  in.position = "NET_NEAR_LEFT";
  in.streaming = true;
  in.fps = 59.94;
  in.stream_dest = "192.168.18.46:5001";
  in.clock.known = true;
  in.clock.synced = true;
  in.clock.offset_us = 12.34;
  in.clock.source = "192.168.18.46";
  in.wifi = {{"wlan0", -58, "Rumah-2.4G"}};
  in.temp_c = 43.52;
  in.uptime_s = 5120.7;
  std::string js = build_status_json(in);
  CHECK(js.find('\n') == std::string::npos);
  cJSON* o = cJSON_Parse(js.c_str());
  CHECK(o != nullptr);
  CHECK(std::string(cJSON_GetObjectItem(o, "host")->valuestring) == "pi-camera-1");
  CHECK(std::string(cJSON_GetObjectItem(o, "state")->valuestring) == "streaming");
  CHECK(std::fabs(cJSON_GetObjectItem(o, "fps")->valuedouble - 59.9) < 1e-9);
  CHECK(cJSON_IsTrue(cJSON_GetObjectItem(o, "clock_synced")));
  CHECK(cJSON_GetArraySize(cJSON_GetObjectItem(o, "wifi")) == 1);
  CHECK(cJSON_GetObjectItem(o, "uptime_s")->valueint == 5120);
  cJSON_Delete(o);

  StatusInputs bare;
  cJSON* b = cJSON_Parse(build_status_json(bare).c_str());
  CHECK(cJSON_IsNull(cJSON_GetObjectItem(b, "fps")));
  CHECK(cJSON_IsNull(cJSON_GetObjectItem(b, "clock_synced")));
  cJSON_Delete(b);
}

static void test_fps_meter() {
  FpsMeter m;
  CHECK(m.sample(0, 100.0) < 0);           // first sample: unknown
  CHECK(std::fabs(m.sample(120, 102.0) - 60.0) < 1e-9);
  CHECK(std::fabs(m.sample(121, 102.05) - 60.0) < 1e-9);  // re-poll keeps value
  CHECK(std::fabs(m.sample(240, 104.0) - 60.0) < 1e-9);
  CHECK(m.sample(300, 200.0) < 0);         // stale interval
}

static void test_fps_meter_reset_on_idle() {
  // Idle polls, then play: the first window after play must not average in
  // the idle time (it read 15 fps on a real Pi streaming at 60).
  FpsMeter m;
  m.sample(1000, 100.0);
  m.reset();                                // idle
  CHECK(m.sample(1000, 110.0) < 0);         // first poll after play: unknown
  CHECK(std::fabs(m.sample(1120, 112.0) - 60.0) < 1e-9);
}

int main() {
  test_chrony_synced();
  test_chrony_unsynced();
  test_wireless_and_nmcli();
  test_json_roundtrip();
  test_fps_meter();
  test_fps_meter_reset_on_idle();
  if (failures) {
    std::fprintf(stderr, "%d failure(s)\n", failures);
    return 1;
  }
  std::printf("pi_status_test: all passed\n");
  return 0;
}
