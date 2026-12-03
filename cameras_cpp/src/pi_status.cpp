#include "pi_status.h"

#include <cjson/cJSON.h>
#include <unistd.h>

#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <sstream>

namespace {

const char* kVersionPath = "/home/kevin/cameras_cpp/VERSION";
const char* kThermalPath = "/sys/class/thermal/thermal_zone0/temp";

std::vector<std::string> split(const std::string& s, char sep) {
  std::vector<std::string> out;
  std::string cur;
  std::istringstream in(s);
  while (std::getline(in, cur, sep)) out.push_back(cur);
  return out;
}

std::string trim(const std::string& s) {
  size_t b = s.find_first_not_of(" \t\r\n");
  if (b == std::string::npos) return "";
  size_t e = s.find_last_not_of(" \t\r\n");
  return s.substr(b, e - b + 1);
}

std::string read_text(const char* path) {
  std::ifstream f(path);
  if (!f) return "";
  std::stringstream ss;
  ss << f.rdbuf();
  return ss.str();
}

// Run a command and capture stdout (stderr discarded). Empty on failure.
std::string run(const char* cmd) {
  std::string out;
  FILE* p = popen(cmd, "r");
  if (!p) return out;
  char buf[512];
  size_t n;
  while ((n = fread(buf, 1, sizeof(buf), p)) > 0) out.append(buf, n);
  pclose(p);
  return out;
}

}  // namespace

ClockStatus parse_chrony_tracking_csv(const std::string& csv) {
  // Fields: refid, name, stratum, ref time, system time, last offset,
  // rms offset, freq, resid freq, skew, root delay, root dispersion,
  // update interval, leap status.
  ClockStatus c;
  std::string line = trim(csv);
  if (line.empty()) return c;
  auto f = split(line, ',');
  if (f.size() < 14) return c;
  c.known = true;
  c.source = f[1];
  c.offset_us = std::atof(f[4].c_str()) * 1e6;
  int stratum = std::atoi(f[2].c_str());
  const std::string& leap = f[13];
  c.synced = f[0] != "00000000" && stratum > 0 && stratum < 16 &&
             leap != "Not synchronised";
  return c;
}

std::vector<WifiLink> parse_proc_net_wireless(const std::string& text) {
  // Inter-| sta-|   Quality        |   Discarded packets ...
  //  face | tus | link level noise |  nwid  crypt ...
  //  wlan0: 0000   58.  -52.  -256        0 ...
  std::vector<WifiLink> links;
  std::istringstream in(text);
  std::string line;
  while (std::getline(in, line)) {
    size_t colon = line.find(':');
    if (colon == std::string::npos) continue;
    std::string iface = trim(line.substr(0, colon));
    if (iface.empty() || iface.find('|') != std::string::npos) continue;
    std::istringstream rest(line.substr(colon + 1));
    std::string status, link, level;
    if (!(rest >> status >> link >> level)) continue;
    WifiLink w;
    w.iface = iface;
    w.level_dbm = std::atof(level.c_str());
    links.push_back(w);
  }
  return links;
}

void apply_nmcli_connections(const std::string& nmcli_out,
                             std::vector<WifiLink>& links) {
  std::istringstream in(nmcli_out);
  std::string line;
  while (std::getline(in, line)) {
    size_t colon = line.find(':');
    if (colon == std::string::npos) continue;
    std::string dev = line.substr(0, colon);
    std::string conn = trim(line.substr(colon + 1));
    for (auto& w : links) {
      if (w.iface == dev) w.connection = conn;
    }
  }
}

std::string build_status_json(const StatusInputs& in) {
  cJSON* o = cJSON_CreateObject();
  cJSON_AddStringToObject(o, "type", "status");
  // proto 2: stream goes to whoever sent "play"; identity from cameras.json by
  // hostname; "sensor" field.
  cJSON_AddNumberToObject(o, "proto", 2);
  cJSON_AddStringToObject(o, "host", in.hostname.c_str());
  cJSON_AddStringToObject(o, "ver", in.version.c_str());
  cJSON_AddNumberToObject(o, "camera_id", in.camera_id);
  cJSON_AddStringToObject(o, "position", in.position.c_str());
  cJSON_AddStringToObject(o, "state", in.streaming ? "streaming" : "idle");
  cJSON_AddStringToObject(o, "sensor", in.sensor_ok ? "ok" : "missing");
  if (!in.sensor_ok) {
    cJSON_AddStringToObject(o, "sensor_error", in.sensor_error.c_str());
  }
  if (in.fps >= 0) {
    cJSON_AddNumberToObject(o, "fps", std::round(in.fps * 10) / 10);
  } else {
    cJSON_AddNullToObject(o, "fps");
  }
  cJSON_AddStringToObject(o, "stream_dest", in.stream_dest.c_str());

  if (in.clock.known) {
    cJSON_AddBoolToObject(o, "clock_synced", in.clock.synced);
    cJSON_AddNumberToObject(o, "clock_offset_us",
                            std::round(in.clock.offset_us * 10) / 10);
    cJSON_AddStringToObject(o, "clock_source", in.clock.source.c_str());
  } else {
    cJSON_AddNullToObject(o, "clock_synced");
  }

  cJSON* wifi = cJSON_AddArrayToObject(o, "wifi");
  for (const auto& w : in.wifi) {
    cJSON* e = cJSON_CreateObject();
    cJSON_AddStringToObject(e, "iface", w.iface.c_str());
    cJSON_AddNumberToObject(e, "dbm", w.level_dbm);
    cJSON_AddStringToObject(e, "conn", w.connection.c_str());
    cJSON_AddItemToArray(wifi, e);
  }

  if (in.temp_c >= 0) cJSON_AddNumberToObject(o, "temp_c", std::round(in.temp_c * 10) / 10);
  if (in.uptime_s >= 0) cJSON_AddNumberToObject(o, "uptime_s", std::floor(in.uptime_s));

  char* s = cJSON_PrintUnformatted(o);
  std::string out = s ? s : "{}";
  cJSON_free(s);
  cJSON_Delete(o);
  return out;
}

void collect_system_status(StatusInputs& in) {
  char host[256] = {0};
  if (gethostname(host, sizeof(host) - 1) == 0) in.hostname = host;

  in.version = trim(read_text(kVersionPath));
  if (in.version.empty()) in.version = "unknown";

  in.clock = parse_chrony_tracking_csv(run("chronyc -c tracking 2>/dev/null"));

  in.wifi = parse_proc_net_wireless(read_text("/proc/net/wireless"));
  if (!in.wifi.empty()) {
    apply_nmcli_connections(
        run("nmcli -t -f DEVICE,CONNECTION device 2>/dev/null"), in.wifi);
  }

  std::string t = trim(read_text(kThermalPath));
  if (!t.empty()) in.temp_c = std::atof(t.c_str()) / 1000.0;

  std::string up = trim(read_text("/proc/uptime"));
  if (!up.empty()) in.uptime_s = std::atof(up.c_str());
}

double FpsMeter::sample(uint64_t frames, double now_s) {
  if (have_) {
    double dt = now_s - lastTime_;
    // Polled again too quickly (e.g. two discover bursts): keep the baseline
    // and report the previous value.
    if (dt >= 0 && dt < 0.2) return lastFps_;
    lastFps_ = (dt <= 30.0 && frames >= lastFrames_)
                   ? static_cast<double>(frames - lastFrames_) / dt
                   : -1.0;
  }
  have_ = true;
  lastFrames_ = frames;
  lastTime_ = now_s;
  return lastFps_;
}
