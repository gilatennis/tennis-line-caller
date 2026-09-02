#pragma once
#include <cstdint>
#include <string>

// Resolved networking + identity config for this camera, loaded from the two
// files the deploy script places in $HOME:
//   camera.conf        -> "CAMERA_ID=<id>"
//   system_config.json -> central_node.ip + cameras[] (id, ip, position, stream_port)
struct SystemConfig {
  int camera_id = -1;
  std::string local_address;  // this camera's own ip
  std::string remote_host;    // central_node.ip (stream target)
  std::string position;
  uint16_t stream_port = 0;   // per-camera port; used for both RTP bind & remote
  uint16_t control_port = 0;  // per-camera UDP command port (play/stop/quit)
};

// Load identity + networking config. Returns false (and logs) on any failure:
// missing/unparseable camera.conf, missing/unparseable system_config.json, or
// no camera entry matching CAMERA_ID.
bool load_config(SystemConfig& out);
