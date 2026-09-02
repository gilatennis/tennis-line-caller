#include "system_config.h"

#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iostream>
#include <sstream>

#include <cjson/cJSON.h>

namespace {

const char* kCameraConfPath = "camera.conf";
const char* kSystemConfigPath = "system_config.json";

// Read a whole file into a std::string. Returns false on failure.
bool read_file(const char* path, std::string& out) {
  std::ifstream in(path, std::ios::binary);
  if (!in) return false;
  std::ostringstream ss;
  ss << in.rdbuf();
  out = ss.str();
  return true;
}

// Parse "CAMERA_ID=<id>" from camera.conf. Returns false if not found/invalid.
bool read_camera_id(const char* path, int& id) {
  std::string text;
  if (!read_file(path, text)) return false;

  std::istringstream ss(text);
  std::string line;
  while (std::getline(ss, line)) {
    const char* k = "CAMERA_ID=";
    if (line.rfind(k, 0) == 0) {
      id = std::atoi(line.c_str() + std::strlen(k));
      return true;
    }
  }
  return false;
}

}  // namespace

bool load_config(SystemConfig& out) {
  int camera_id = -1;
  if (!read_camera_id(kCameraConfPath, camera_id)) {
    std::cerr << "error: failed to read " << kCameraConfPath
              << " (expected CAMERA_ID=<id>)" << std::endl;
    return false;
  }

  std::string json_text;
  if (!read_file(kSystemConfigPath, json_text)) {
    std::cerr << "error: failed to open " << kSystemConfigPath << std::endl;
    return false;
  }

  cJSON* json = cJSON_Parse(json_text.c_str());
  if (!json) {
    std::cerr << "error: failed to parse " << kSystemConfigPath << std::endl;
    return false;
  }

  const cJSON* central = cJSON_GetObjectItemCaseSensitive(json, "central_node");
  const cJSON* central_ip =
      central ? cJSON_GetObjectItemCaseSensitive(central, "ip") : nullptr;
  if (!cJSON_IsString(central_ip)) {
    std::cerr << "error: central_node.ip missing in " << kSystemConfigPath
              << std::endl;
    cJSON_Delete(json);
    return false;
  }
  out.remote_host = central_ip->valuestring;

  bool found = false;
  const cJSON* cameras = cJSON_GetObjectItemCaseSensitive(json, "cameras");
  if (cJSON_IsArray(cameras)) {
    const cJSON* cam = nullptr;
    cJSON_ArrayForEach(cam, cameras) {
      const cJSON* id = cJSON_GetObjectItemCaseSensitive(cam, "id");
      if (!cJSON_IsNumber(id) || id->valueint != camera_id) continue;

      const cJSON* ip = cJSON_GetObjectItemCaseSensitive(cam, "ip");
      const cJSON* position = cJSON_GetObjectItemCaseSensitive(cam, "position");
      const cJSON* stream_port =
          cJSON_GetObjectItemCaseSensitive(cam, "stream_port");
      const cJSON* control_port =
          cJSON_GetObjectItemCaseSensitive(cam, "control_port");
      if (!cJSON_IsString(ip) || !cJSON_IsNumber(stream_port)) {
        std::cerr << "error: camera " << camera_id
                  << " missing ip/stream_port in " << kSystemConfigPath
                  << std::endl;
        cJSON_Delete(json);
        return false;
      }

      out.camera_id = camera_id;
      out.local_address = ip->valuestring;
      out.position = cJSON_IsString(position) ? position->valuestring : "";
      out.stream_port = static_cast<uint16_t>(stream_port->valueint);
      out.control_port = cJSON_IsNumber(control_port)
                             ? static_cast<uint16_t>(control_port->valueint)
                             : 0;
      found = true;
      break;
    }
  }

  cJSON_Delete(json);

  if (!found) {
    std::cerr << "error: no camera with id " << camera_id << " in "
              << kSystemConfigPath << std::endl;
    return false;
  }

  return true;
}
