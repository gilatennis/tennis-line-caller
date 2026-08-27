#pragma once

#include <functional>
#include <libcamera/camera_manager.h>
#include <libcamera/camera.h>
#include <libcamera/framebuffer_allocator.h>
#include "libcamera/request.h"
#include "libcamera/controls.h"
#include "libcamera/stream.h"
#include <memory>
#include <vector>


class TennisCamera {
  public:
    TennisCamera();
    ~TennisCamera();
    void start();
    void setRequestCompleteCallback(std::function<void(libcamera::Request*)>);
    void queueRequest(libcamera::Request* request);
    void stop();

  private:
    std::unique_ptr<libcamera::CameraManager> cm_;
    std::shared_ptr<libcamera::Camera> cam_;
    std::unique_ptr<libcamera::CameraConfiguration> camConfig_;
    std::unique_ptr<libcamera::FrameBufferAllocator> fbAllocator_;
    std::vector<std::unique_ptr<libcamera::Request>> requests_;
    libcamera::ControlList ctrls_;
    libcamera::Stream *stream_;
    std::function<void(libcamera::Request*)> requestCompleteCallback_;

    void acquireCamera();
    void configureCamera();
    void setCameraControls();
    void prepareStreamRequests();
    void onRequestComplete(libcamera::Request* request);
};
