#include "time_source.h"

#include <arpa/inet.h>

#include <chrono>
#include <cstdlib>
#include <iostream>

namespace {

const char* kHelper = "/usr/local/sbin/tennis-set-time-source";

double now_s() {
  return std::chrono::duration<double>(
             std::chrono::steady_clock::now().time_since_epoch())
      .count();
}

}  // namespace

bool is_ipv4(const std::string& s) {
  in_addr a{};
  return inet_pton(AF_INET, s.c_str(), &a) == 1;
}

void TimeSourceFollower::follow(const std::string& ip) {
  if (ip == current_ || !is_ipv4(ip)) return;
  if (ip == lastFailedIp_ && now_s() - lastFailure_s_ < 30.0) return;

  // ip is a validated dotted quad, so it is safe to put in the command line.
  std::string cmd = std::string("sudo -n ") + kHelper + " " + ip + " 2>&1";
  int rc = std::system(cmd.c_str());
  if (rc == 0) {
    std::cout << "info: clock now follows " << ip << std::endl;
    current_ = ip;
    lastFailedIp_.clear();
  } else {
    std::cerr << "warn: could not switch time source to " << ip
              << " (rc=" << rc << "); redeploy to install " << kHelper
              << std::endl;
    lastFailedIp_ = ip;
    lastFailure_s_ = now_s();
  }
}
