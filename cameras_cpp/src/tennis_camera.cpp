#include "tennis_camera.h"

#include <csignal>  // for std::signal, SIGINT
#include <iomanip>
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


TennisCamera::TennisCamera() {
  acquireCamera();
  configureCamera();
  setCameraControls();
  prepareStreamRequests();
}

TennisCamera::~TennisCamera() {
  cam_->requestCompleted.disconnect(this);
  cam_->stop();
  cam_->release();
  fbAllocator_->free(stream_);   // 2. release DMA-BUF fds
  cm_->stop();                // 6. shutdown camera manager
}

void TennisCamera::start() {
  cam_->start(&ctrls_);
  std::cout << "Ok\n";
  for (std::unique_ptr<libcamera::Request> &request : requests_)
    cam_->queueRequest(request.get());
}

void TennisCamera::acquireCamera() {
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

void TennisCamera::configureCamera() {
  camConfig_ = cam_->generateConfiguration({ libcamera::StreamRole::VideoRecording });
  libcamera::StreamConfiguration &streamConfig = camConfig_->at(0);
  streamConfig.pixelFormat = libcamera::formats::YUV420;
  streamConfig.size = libcamera::Size(1280, 720);
  streamConfig.bufferCount = 6;

  if (camConfig_->validate() == libcamera::CameraConfiguration::Status::Invalid) {
    cm_->stop();
    throw std::runtime_error("error: configuration invalid \n");
  }

  cam_->configure(camConfig_.get());
}

void TennisCamera::setCameraControls() {
  ctrls_ = libcamera::ControlList(cam_->controls());
  int64_t frame_time = 1000000 / 90; // 90fps | 1000000 is microseconds
  ctrls_.set(libcamera::controls::FrameDurationLimits, libcamera::Span<const int64_t, 2>({ frame_time, frame_time }));
  ctrls_.set(libcamera::controls::ExposureTimeMode, libcamera::controls::ExposureTimeModeManual);
  ctrls_.set(libcamera::controls::ExposureTime, 1500);
  ctrls_.set(libcamera::controls::AnalogueGainMode, libcamera::controls::AnalogueGainModeManual);
  ctrls_.set(libcamera::controls::AnalogueGain, 1.0f);
  ctrls_.set(libcamera::controls::AwbMode, 0);
  ctrls_.set(libcamera::controls::ColourGains, libcamera::Span<const float, 2>({ 1.0f, 1.0f }));
  ctrls_.set(libcamera::controls::AeEnable, false);
}

void TennisCamera::prepareStreamRequests() {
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

  cam_->requestCompleted.connect(this, &TennisCamera::onRequestComplete);
}

void TennisCamera::onRequestComplete(libcamera::Request* request) {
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
      cam_->queueRequest(request);
    }
  }
}

