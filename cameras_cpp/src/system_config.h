#pragma once
#include <cstdint>
#include <string>

// Identity of this camera, looked up by hostname in cameras.json (placed in
// $HOME by the deploy script):
//   {"control_port": 6000,
//    "cameras": [{"hostname": "pi-camera-0", "id": 0,
//                 "position": "BASELINE_NEAR", "stream_port": 5000, ...}]}
//
// Optional per camera: "sensor_clock_mhz" (default 24), the crystal on the
// camera module. It belongs to the module, so it moves with the module.
//
// Nothing network-specific lives here: the stream goes to whichever machine
// sent "play", and the clock follows the machine that sent "discover sync".
struct SystemConfig {
  std::string hostname;
  int camera_id = -1;         // -1: hostname not in cameras.json (unassigned)
  std::string position;
  uint16_t stream_port = 0;   // RTP source + destination port; 0 = unassigned
  uint16_t control_port = 6000;
  // Module crystal. The OV9281 driver assumes 24 MHz; a 12 MHz module runs
  // all sensor timing at half speed. See docs/camera-settings.md,
  // "Known issue: 12 MHz modules".
  double sensor_clock_mhz = 24.0;
};

// Pure: the frame rate to request from the sensor so that a module with
// `sensor_clock_mhz` really delivers `target_fps`:
// round(target_fps * 24 / sensor_clock_mhz).
int requested_sensor_fps(int target_fps, double sensor_clock_mhz);

// Pure: resolve `hostname` in the cameras.json text. Returns false (with a
// reason in `error`) if the JSON is unusable. An unknown hostname is not an
// error: the camera stays unassigned (camera_id -1) but still answers
// discovery, so the operator can see it and add it.
bool parse_cameras_json(const std::string& json_text, const std::string& hostname,
                        SystemConfig& out, std::string& error);

// Read ~/cameras.json for this host. Returns false (and logs) if the file is
// missing or unparseable.
bool load_config(SystemConfig& out);
