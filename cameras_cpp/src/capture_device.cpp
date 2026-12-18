#include "capture_device.h"

#include <iostream>
#include <stdexcept>

#include <libcamera/camera_manager.h>
#include <libcamera/camera.h>
#include <libcamera/framebuffer_allocator.h>
#include "libcamera/request.h"
#include "libcamera/controls.h"
#include "libcamera/control_ids.h"
#include "libcamera/stream.h"
#include "libcamera/formats.h"
#include "libcamera/geometry.h"


CaptureDevice::CaptureDevice(int sensor_fps) : sensorFps_(sensor_fps) {
  acquireCamera();
  configureCamera();
  setCameraControls();
  prepareStreamRequests();
}

CaptureDevice::~CaptureDevice() {
  cam_->stop();
  fbAllocator_->free(stream_);
  fbAllocator_.reset();
  cam_->release();
  cam_.reset();
  cm_->stop();
}

void CaptureDevice::start() {
  running_ = true;
  cam_->start(&ctrls_);
  std::cout << "Ok\n";
  for (std::unique_ptr<libcamera::Request> &request : requests_)
    cam_->queueRequest(request.get());
}

void CaptureDevice::stop() {
  running_ = false;
  cam_->stop();
}

void CaptureDevice::setFrameReadyCallback(
    std::function<void(libcamera::Request*)> cb) {
  frameReadyCallback_ = cb;
}

void CaptureDevice::recycle(libcamera::Request* request) {
  request->reuse(libcamera::Request::ReuseBuffers);
  if (running_) {
    cam_->queueRequest(request);
  }
}

void CaptureDevice::acquireCamera() {
  cm_ = std::make_unique<libcamera::CameraManager>();
  if (int rc = cm_->start(); rc != 0) {
    throw std::runtime_error("error: fatal CameraManager failed to start: " + std::to_string(rc));
  }
  auto cameras = cm_->cameras();
  if (cameras.empty()) {
    cm_->stop();
    throw std::runtime_error("error: no cameras found \n");
  }
  cam_ = cameras[0];
  std::cout << "info: camera ID = " << cam_->id() << "\n";

  if (int rc = cam_->acquire(); rc != 0) {
    cm_->stop();
    throw std::runtime_error("error: acquire failed " + std::to_string(rc));
  }
}

void CaptureDevice::configureCamera() {
  camConfig_ = cam_->generateConfiguration({ libcamera::StreamRole::VideoRecording });
  libcamera::StreamConfiguration &streamConfig = camConfig_->at(0);
  streamConfig.pixelFormat = libcamera::formats::YUV420;
  streamConfig.size = libcamera::Size(1280, 720);
  streamConfig.bufferCount = 6;

  int status = camConfig_->validate();
  if (status == libcamera::CameraConfiguration::Status::Invalid) {
    cm_->stop();
    throw std::runtime_error("error: configuration invalid \n");
  }

  cam_->configure(camConfig_.get());

  std::cout << "negotiated pixelFormat: "
          << camConfig_->at(0).pixelFormat.toString()
          << " status=" << status
          << " stride=" << camConfig_->at(0).stride << "\n";
}

void CaptureDevice::setCameraControls() {
  ctrls_ = libcamera::ControlList(cam_->controls());
  int64_t frame_time = 1000000 / sensorFps_; // microseconds; integer division (60 fps -> 16666)
  ctrls_.set(libcamera::controls::FrameDurationLimits, libcamera::Span<const int64_t, 2>({ frame_time, frame_time }));
  ctrls_.set(libcamera::controls::AeEnable, true);
  // Manual exposure: on a 12 MHz module (sensor_clock_mhz) the real exposure is
  // setting × 24 / sensor_clock_mhz; scale the value by sensor_clock_mhz / 24.
  // ctrls_.set(libcamera::controls::ExposureTimeMode, libcamera::controls::ExposureTimeModeManual);
  // ctrls_.set(libcamera::controls::ExposureTime, 1500);
  // ctrls_.set(libcamera::controls::AnalogueGainMode, libcamera::controls::AnalogueGainModeManual);
  // ctrls_.set(libcamera::controls::AnalogueGain, 1.0f);
  // ctrls_.set(libcamera::controls::AwbMode, 0);
  // ctrls_.set(libcamera::controls::ColourGains, libcamera::Span<const float, 2>({ 1.0f, 1.0f }));
  // ctrls_.set(libcamera::controls::AeEnable, false);
}

void CaptureDevice::prepareStreamRequests() {
  fbAllocator_ = std::make_unique<libcamera::FrameBufferAllocator>(cam_);
  stream_ = camConfig_->at(0).stream();
  int ret = fbAllocator_->allocate(stream_);
  if (ret < 1) {
    cam_->stop();
    cam_->release();
    cam_.reset();
    cm_->stop();
    throw std::runtime_error("error: could not allocate buffer for stream\n");
  }

  const std::vector<std::unique_ptr<libcamera::FrameBuffer>> &buffers = fbAllocator_->buffers(stream_);
  for (unsigned int i = 0; i < buffers.size(); i++) {
    std::unique_ptr<libcamera::Request> req = cam_->createRequest();
    if (!req) {
      cam_->stop();
      cam_->release();
      cam_.reset();
      cm_->stop();
      throw std::runtime_error("error: cannot create request for camera \n");
    }

    const std::unique_ptr<libcamera::FrameBuffer> &buffer = buffers[i];
    int ret = req->addBuffer(stream_, buffer.get());
    if (ret < 0) {
      cam_->stop();
      cam_->release();
      cam_.reset();
      cm_->stop();
      throw std::runtime_error("error: cannot allocate buffer to request \n");
    }

    requests_.push_back(std::move(req));
  }

  cam_->requestCompleted.connect(this, &CaptureDevice::onRequestComplete);
}

void CaptureDevice::onRequestComplete(libcamera::Request *request) {
  if (request->status() == libcamera::Request::RequestCancelled) {
    // Cancelled during stop(): reset the request so the next start() can
    // re-queue it. It is not re-queued here (the device is stopped).
    request->reuse(libcamera::Request::ReuseBuffers);
    return;
  }

  if (request->status() == libcamera::Request::RequestComplete) {
    if (frameReadyCallback_ == nullptr) {
      std::cerr << "error: frameReadyCallback_ not set \n";
      return;
    }
    frameReadyCallback_(request);
  }
}
