#pragma once

#include <cstdint>
#include <string>
#include <vector>

// Health/status report a camera Pi sends in reply to a "discover" datagram.
// The central machine broadcasts "discover" on the control port; each Pi
// answers (unicast to the sender) with one JSON object built here.
//
// The parse_* helpers are pure so they can be unit-tested off-Pi
// (tests/pi_status_test.cpp); read_*/collect_* touch the system.

struct ClockStatus {
  bool known = false;      // chronyc answered
  bool synced = false;
  double offset_us = 0.0;  // chrony "System time" (signed)
  std::string source;      // reference name/IP chrony is following
};

struct WifiLink {
  std::string iface;
  double level_dbm = 0.0;
  std::string connection;  // NetworkManager connection name (= SSID here)
};

struct StatusInputs {
  std::string hostname;
  std::string version;
  int camera_id = -1;
  std::string position;
  bool streaming = false;
  bool sensor_ok = true;
  std::string sensor_error;  // why the sensor is unusable (when !sensor_ok)
  double fps = -1.0;  // < 0: unknown (not enough samples yet)
  std::string stream_dest;  // "ip:port" the RTP stream is sent to
  ClockStatus clock;
  std::vector<WifiLink> wifi;
  double temp_c = -1.0;
  double uptime_s = -1.0;
};

// Parse `chronyc -c tracking` (one CSV line).
ClockStatus parse_chrony_tracking_csv(const std::string& csv);

// Parse /proc/net/wireless. Connection names are left empty.
std::vector<WifiLink> parse_proc_net_wireless(const std::string& text);

// Fill WifiLink::connection from `nmcli -t -f DEVICE,CONNECTION device` output.
void apply_nmcli_connections(const std::string& nmcli_out,
                             std::vector<WifiLink>& links);

// Build the JSON reply (single line, no trailing newline).
std::string build_status_json(const StatusInputs& in);

// Gather the system-dependent parts of StatusInputs (hostname, version, clock,
// wifi, temperature, uptime). Takes ~tens of ms (runs chronyc and nmcli).
void collect_system_status(StatusInputs& in);

// Computes fps from successive (frame count, time) samples.
class FpsMeter {
  public:
    // Returns fps over the interval since the previous sample, or -1 if the
    // interval is too short/long to be meaningful.
    double sample(uint64_t frames, double now_s);
    // Forget the baseline (call while not streaming), so the first window
    // after play doesn't include idle time.
    void reset() {
      have_ = false;
      lastFps_ = -1.0;
    }

  private:
    bool have_ = false;
    uint64_t lastFrames_ = 0;
    double lastTime_ = 0.0;
    double lastFps_ = -1.0;
};
