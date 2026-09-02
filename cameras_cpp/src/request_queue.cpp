#include "request_queue.h"

#include "libcamera/request.h"
#include <queue>
#include <mutex>
#include <condition_variable>
#include <optional>

RequestQueue::~RequestQueue() {
  stop();
}

void RequestQueue::push(libcamera::Request *request) {
  std::lock_guard<std::mutex> lock(m_);
  q_.push(request);
  cv_.notify_one();
}

std::optional<libcamera::Request*> RequestQueue::pop() {
  std::unique_lock<std::mutex> lock(m_);
  cv_.wait(lock, [&]{return stopped_ || !q_.empty(); });
  if (stopped_ && q_.empty()) return std::nullopt;
  libcamera::Request *req = q_.front();
  q_.pop();
  return req;
}

std::optional<libcamera::Request*> RequestQueue::tryPop() {
  std::lock_guard<std::mutex> lock(m_);
  if (q_.empty()) return std::nullopt;
  libcamera::Request *req = q_.front();
  q_.pop();
  return req;
}

void RequestQueue::stop() {
  std::lock_guard<std::mutex> lock(m_);
  stopped_ = true;
  cv_.notify_all();
}
