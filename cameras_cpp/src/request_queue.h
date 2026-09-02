#pragma once

#include "libcamera/request.h"
#include <queue>
#include <mutex>
#include <condition_variable>
#include <optional>

class RequestQueue {
public:
  ~RequestQueue();
  void push(libcamera::Request*);
  std::optional<libcamera::Request*> pop();
  // Non-blocking: returns the front request, or nullopt if empty.
  std::optional<libcamera::Request*> tryPop();
  void stop();

private:
  std::queue<libcamera::Request*> q_;
  std::mutex m_;
  std::condition_variable cv_;
  bool stopped_ = false;
};
