#include "system_config.h"

#include <unistd.h>

#include <cmath>
#include <fstream>
#include <iostream>
#include <sstream>

#include <cjson/cJSON.h>

namespace {

const char* kCamerasJsonPath = "cameras.json";  // relative to WorkingDirectory

bool read_file(const char* path, std::string& out) {
  std::ifstream in(path, std::ios::binary);
  if (!in) return false;
  std::ostringstream ss;
  ss << in.rdbuf();
  out = ss.str();
  return true;
}

}  // namespace

bool parse_cameras_json(const std::string& json_text, const std::string& hostname,
                        SystemConfig& out, std::string& error) {
  out.hostname = hostname;
  cJSON* json = cJSON_Parse(json_text.c_str());
  if (!json) {
    error = "not valid JSON";
    return false;
  }

  const cJSON* control = cJSON_GetObjectItemCaseSensitive(json, "control_port");
  if (cJSON_IsNumber(control)) {
    out.control_port = static_cast<uint16_t>(control->valueint);
  }

  const cJSON* cameras = cJSON_GetObjectItemCaseSensitive(json, "cameras");
  if (!cJSON_IsArray(cameras)) {
    error = "missing \"cameras\" array";
    cJSON_Delete(json);
    return false;
  }

  const cJSON* cam = nullptr;
  cJSON_ArrayForEach(cam, cameras) {
    const cJSON* host = cJSON_GetObjectItemCaseSensitive(cam, "hostname");
    if (!cJSON_IsString(host) || hostname != host->valuestring) continue;

    const cJSON* id = cJSON_GetObjectItemCaseSensitive(cam, "id");
    const cJSON* position = cJSON_GetObjectItemCaseSensitive(cam, "position");
    const cJSON* stream_port = cJSON_GetObjectItemCaseSensitive(cam, "stream_port");
    if (!cJSON_IsNumber(id) || !cJSON_IsNumber(stream_port)) {
      error = "entry for " + hostname + " lacks id/stream_port";
      cJSON_Delete(json);
      return false;
    }
    out.camera_id = id->valueint;
    out.position = cJSON_IsString(position) ? position->valuestring : "";
    out.stream_port = static_cast<uint16_t>(stream_port->valueint);

    const cJSON* clock = cJSON_GetObjectItemCaseSensitive(cam, "sensor_clock_mhz");
    if (clock) {
      // Bounded: a value in Hz (24000000) would round the sensor fps to 0 and
      // divide by zero in CaptureDevice; a tiny one would overflow.
      if (!cJSON_IsNumber(clock) || !(clock->valuedouble >= 1.0) ||
          !(clock->valuedouble <= 100.0)) {
        error = "entry for " + hostname +
                ": sensor_clock_mhz must be a number from 1 to 100 (MHz)";
        cJSON_Delete(json);
        return false;
      }
      out.sensor_clock_mhz = clock->valuedouble;
    }
    break;
  }

  cJSON_Delete(json);
  return true;
}

int requested_sensor_fps(int target_fps, double sensor_clock_mhz) {
  return static_cast<int>(std::lround(target_fps * 24.0 / sensor_clock_mhz));
}

bool load_config(SystemConfig& out) {
  char host[256] = {0};
  if (gethostname(host, sizeof(host) - 1) != 0) {
    std::cerr << "error: gethostname failed" << std::endl;
    return false;
  }

  std::string text;
  if (!read_file(kCamerasJsonPath, text)) {
    std::cerr << "error: failed to open " << kCamerasJsonPath << std::endl;
    return false;
  }

  std::string error;
  if (!parse_cameras_json(text, host, out, error)) {
    std::cerr << "error: " << kCamerasJsonPath << ": " << error << std::endl;
    return false;
  }
  if (out.camera_id < 0) {
    std::cerr << "warn: " << host << " is not in " << kCamerasJsonPath
              << "; running unassigned (discovery only)" << std::endl;
  }
  return true;
}
