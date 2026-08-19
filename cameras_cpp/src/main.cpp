#include "libcamera/base/span.h"
#include "libcamera/controls.h"
#include "libcamera/formats.h"
#include "libcamera/control_ids.h"
#include "libcamera/geometry.h"
#include "libcamera/request.h"
#include "libcamera/stream.h"
#include <cerrno>
#include <condition_variable>
#include <iomanip>
#include <libcamera/camera_manager.h>
#include <libcamera/camera.h>
#include <libcamera/framebuffer_allocator.h>
#include <iostream>
#include <memory>
#include <mutex>
#include <atomic>   // for std::atomic<bool> (line 22)
#include <csignal>  // for std::signal, SIGINT

static std::shared_ptr<libcamera::Camera> g_camera;

std::atomic<bool> g_stop{false};
static std::condition_variable g_cv;

static void onSigInt(int) {
  g_stop.store(true, std::memory_order_release);
  g_cv.notify_all();
}

static void onRequestComplete(libcamera::Request* request) {
  if (request->status() == libcamera::Request::RequestCancelled) {
    return;
  }

  if (request->status() == libcamera::Request::RequestComplete) {
    const std::map<const libcamera::Stream*, libcamera::FrameBuffer*> &buffers = request->buffers();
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

      request->reuse(libcamera::Request::ReuseBuffers);
      g_camera->queueRequest(request);
    }
  }
}

int main() {
  auto cm = std::make_unique<libcamera::CameraManager>();
  if (int rc = cm->start(); rc != 0) {
    std::cerr << "error: CameraManager failed to start" << rc << "\n";
    return 1;
  }

  auto cameras = cm->cameras();
  if (cameras.empty()) {
    std::cerr << "error: no cameras found \n";
    cm->stop();
    return 1;
  }

  auto& cam = cameras[0];
  std::cerr << "info: camera ID = " << cam->id() << "\n";

  if (int rc = cam->acquire(); rc != 0) {
    std::cerr << "error: acquire failed " << rc << "\n";
    cm->stop();
    return 1;
  }

  std::unique_ptr<libcamera::CameraConfiguration> config = cam->generateConfiguration({
    libcamera::StreamRole::VideoRecording
  });

  libcamera::StreamConfiguration &streamConfig = config->at(0);
  streamConfig.pixelFormat = libcamera::formats::YUV420;
  streamConfig.size = libcamera::Size(1280, 720);
  streamConfig.bufferCount = 6;

  if (config->validate() == libcamera::CameraConfiguration::Status::Invalid) {
    std::cerr << "error: configuration invalid \n";
    cm->stop();
    return 1;
  }

  cam->configure(config.get());

  libcamera::ControlList ctrls(cam->controls());
  int64_t frame_time = 1000000 / 90; // 90fps | 1000000 is microseconds
  ctrls.set(libcamera::controls::FrameDurationLimits, libcamera::Span<const int64_t, 2>({ frame_time, frame_time }));
  ctrls.set(libcamera::controls::ExposureTimeMode, libcamera::controls::ExposureTimeModeManual);
  ctrls.set(libcamera::controls::ExposureTime, 1500);
  ctrls.set(libcamera::controls::AnalogueGainMode, libcamera::controls::AnalogueGainModeManual);
  ctrls.set(libcamera::controls::AnalogueGain, 1.0f);
  ctrls.set(libcamera::controls::AwbMode, 0);
  ctrls.set(libcamera::controls::ColourGains, libcamera::Span<const float, 2>({ 1.0f, 1.0f }));
  ctrls.set(libcamera::controls::AeEnable, false);

  auto allocator = std::make_unique<libcamera::FrameBufferAllocator>(cam);

  libcamera::Stream* stream = streamConfig.stream();
  int ret = allocator->allocate(stream);
  if (ret < 0) {
    std::cerr << "error: cannot allocate buffers \n";
    return -ENOMEM;
  }
  const std::vector<std::unique_ptr<libcamera::FrameBuffer>> &buffers = allocator->buffers(stream);
  std::vector<std::unique_ptr<libcamera::Request>> requests;

  for (unsigned int i = 0; i < buffers.size(); i++) {
    std::unique_ptr<libcamera::Request> req = cam->createRequest();
    if (!req) {
      std::cerr << "error: cannot create request for camera \n";
      return -ENOMEM;
    }
    const std::unique_ptr<libcamera::FrameBuffer> &buffer = buffers[i];
    int ret = req->addBuffer(stream, buffer.get());
    if (ret < 0) {
      std::cerr << "error: cannot allocate buffer to request \n";
      return ret;
    }
    requests.push_back(std::move(req));
  }

  g_camera = cam;
  cam->requestCompleted.connect(onRequestComplete);

  cam->start(&ctrls);
  std::cout << "Ok\n";

  for (std::unique_ptr<libcamera::Request> &request : requests)
    cam->queueRequest(request.get());

  std::mutex mtx;
  {
    std::unique_lock<std::mutex> lock(mtx);
    std::signal(SIGINT, onSigInt);
    g_cv.wait(lock, []{ return g_stop.load(); });
  }

  cam->stop();               // 1. stop active frame streaming
  allocator->free(stream);   // 2. release DMA-BUF fds
  allocator.reset();         // 3. destroy allocator
  cam->release();            // 4. release camera hardware handle
  cam.reset();               // 5. drops shared pointer to camera
  g_camera.reset();          // 5. drops shared pointer to camera
  cm->stop();                // 6. shutdown camera manager

  return 0;
}

