#include "libcamera/base/span.h"
#include "libcamera/controls.h"
#include "libcamera/formats.h"
#include "libcamera/control_ids.h"
#include "libcamera/geometry.h"
#include "libcamera/stream.h"
#include <libcamera/camera_manager.h>
#include <libcamera/camera.h>
#include <iostream>
#include <memory>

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

  cam->start(&ctrls);

  std::cout << "Ok\n";

  // stop active frame streaming
  cam->stop();
  // release camera hardware handle
  cam->release();

  return 0;
}

