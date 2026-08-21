#include "request_queue.h"
#include "tennis_camera.h"

#include <condition_variable>
#include <mutex>
#include <atomic>
#include <csignal>


std::atomic<bool> g_stop{false};
static std::condition_variable g_cv;

static void onSigInt(int) {
  g_stop.store(true, std::memory_order_release);
  g_cv.notify_all();
}

int main() {
  TennisCamera tennisCamera;
  RequestQueue rq;

  tennisCamera.start();

  std::mutex mtx;
  {
    std::unique_lock<std::mutex> lock(mtx);
    std::signal(SIGINT, onSigInt);
    g_cv.wait(lock, []{ return g_stop.load(); });
  }

  return 0;
}

