#pragma once

#include <atomic>
#include <functional>
#include <memory>
#include <vector>

#include <libcamera/camera_manager.h>
#include <libcamera/camera.h>
#include <libcamera/framebuffer_allocator.h>
#include "libcamera/request.h"
#include "libcamera/controls.h"
#include "libcamera/stream.h"


// Adapter over the libcamera device (acquire/configure/controls/requests).
// Owns the hardware pipeline and exposes a minimal start/stop/recycle surface
// so the streaming session never touches libcamera types directly.
class CaptureDevice {
  public:
    // sensor_fps: the rate requested from libcamera. On a 12 MHz module this
    // is twice the real rate (see requested_sensor_fps in system_config.h).
    explicit CaptureDevice(int sensor_fps);
    ~CaptureDevice();

    CaptureDevice(const CaptureDevice&) = delete;
    CaptureDevice& operator=(const CaptureDevice&) = delete;

    // (Re)start the sensor and queue all prepared requests.
    void start();
    // Stop the sensor (saves power). In-flight requests are cancelled and
    // recycled; they are re-queued on the next start().
    void stop();

    // Called for every completed (ready-to-process) frame.
    void setFrameReadyCallback(std::function<void(libcamera::Request*)> cb);

    // Reset a processed request and re-queue it if the device is running.
    // When stopped, this only resets the request (it stays queued for the next
    // start()).
    void recycle(libcamera::Request* request);

  private:
    int sensorFps_;
    std::unique_ptr<libcamera::CameraManager> cm_;
    std::shared_ptr<libcamera::Camera> cam_;
    std::unique_ptr<libcamera::CameraConfiguration> camConfig_;
    std::unique_ptr<libcamera::FrameBufferAllocator> fbAllocator_;
    std::vector<std::unique_ptr<libcamera::Request>> requests_;
    libcamera::ControlList ctrls_;
    libcamera::Stream *stream_;
    std::function<void(libcamera::Request*)> frameReadyCallback_;
    std::atomic<bool> running_{false};

    void acquireCamera();
    void configureCamera();
    void setCameraControls();
    void prepareStreamRequests();
    void onRequestComplete(libcamera::Request* request);
};
