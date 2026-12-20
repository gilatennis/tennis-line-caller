#pragma once

#include <atomic>
#include <condition_variable>
#include <cstdint>
#include <mutex>
#include <thread>

#include "frame_rate_check.h"
#include "pending_timestamps.h"
#include "libcamera/request.h"
#include "request_queue.h"

class CaptureDevice;
class H264Encoder;
class H264StreamSender;

// The streaming session: the domain object that owns the "camera streams
// frames" behavior and its Playing/Stopped lifecycle. It coordinates the
// capture device, encoder, and RTP sender, and exposes play/stop/shutdown to
// the control plane. A single worker thread consumes completed frames off a
// queue, encodes them, and sends them; it is producer-paced, so it parks on an
// empty queue while the device is stopped.
class StreamSession {
  public:
    StreamSession(CaptureDevice& capture, H264Encoder& encoder,
                  H264StreamSender& sender, int height,
                  FrameRateCheck rateCheck);
    ~StreamSession();

    StreamSession(const StreamSession&) = delete;
    StreamSession& operator=(const StreamSession&) = delete;

    // Start streaming (Stopped -> Playing). Resets the encoder so the first
    // emitted frame is a keyframe.
    void play();
    // Stop streaming (Playing -> Stopped). Halts the sensor to save power.
    void stop();
    // Permanently stop and join the worker thread (call before destruction).
    void shutdown();

    bool isPlaying() const { return playing_.load(); }
    // Frames encoded and sent since startup (monotonic).
    uint64_t framesSent() const { return framesSent_.load(); }

  private:
    void onFrameReady(libcamera::Request* request);
    void workerLoop();
    void processFrame(libcamera::Request* request);
    void sendSei(uint64_t capture_ns, uint64_t pts);
    void sendEncodedPacket(struct AVPacket* pkt);

    CaptureDevice& capture_;
    H264Encoder& encoder_;
    H264StreamSender& sender_;
    int height_;
    // Worker thread only (reset in play(), when the worker is idle).
    FrameRateCheck rateCheck_;
    PendingTimestamps pending_;

    RequestQueue queue_;
    std::thread worker_;

    std::atomic<bool> playing_{false};
    std::atomic<int> processing_{0};
    std::atomic<uint64_t> framesSent_{0};
    std::mutex idleMutex_;
    std::condition_variable idleCv_;
};
