#pragma once

#include <string>

// Points chrony at the central machine's SNTP server (port 4123) when it
// changes, via a root helper installed by the deploy script:
//   /usr/local/sbin/tennis-set-time-source <ipv4>   (sudoers NOPASSWD)
// The helper rewrites /etc/chrony/sources.d/tennis-central.sources and runs
// `chronyc reload sources`. Not thread-safe: call from one thread.
class TimeSourceFollower {
  public:
    // Follow `ip` (no-op if already following it; a failed attempt is retried
    // at most every 30 s).
    void follow(const std::string& ip);
    const std::string& current() const { return current_; }

  private:
    std::string current_;
    std::string lastFailedIp_;
    double lastFailure_s_ = -1e9;
};

// True for a dotted-quad IPv4 address. Pure, for tests.
bool is_ipv4(const std::string& s);
