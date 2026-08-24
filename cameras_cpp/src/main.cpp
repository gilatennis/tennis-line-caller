#include "libcamera/request.h"
#include "request_queue.h"
#include "tennis_camera.h"

#include <condition_variable>
#include <iomanip>
#include <mutex>
#include <atomic>
#include <csignal>
#include <thread>


std::atomic<bool> g_stop{false};
static std::condition_variable g_cv;

static void onSigInt(int) {
  g_stop.store(true, std::memory_order_release);
  g_cv.notify_all();
}

int main() {
  TennisCamera tennisCamera;
  RequestQueue rq;

  tennisCamera.setRequestCompleteCallback([&](libcamera::Request* request) {
    rq.push(request);
  });

  std::thread requestProcessor([&] {
    while (auto req = rq.pop()) {
      const std::map<const libcamera::Stream*, libcamera::FrameBuffer*> &buffers = (*req)->buffers();
      for (auto bufferPair : buffers) {
        libcamera::FrameBuffer *buffer = bufferPair.second;
        const libcamera::FrameMetadata &metadata = buffer->metadata();
        std::cout << " seq: " << std::setw(6) << std::setfill('0') << metadata.sequence << " bytesused: ";
        unsigned int nplane = 0;
        for (const libcamera::FrameMetadata::Plane &plane : metadata.planes())
        {
            std::cout << plane.bytesused;
            if (++nplane < metadata.planes().size()) std::cout << "/";
        }

        std::cout << std::endl;

        (*req)->reuse(libcamera::Request::ReuseBuffers);
        tennisCamera.queueRequest(*req);
      }
    }
  });

  tennisCamera.start();

  std::mutex mtx;
  {
    std::unique_lock<std::mutex> lock(mtx);
    std::signal(SIGINT, onSigInt);
    g_cv.wait(lock, []{ return g_stop.load(); });
  }

  return 0;
}

