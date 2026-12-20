#include "stream_session.h"

#include <iostream>
#include <string>
#include <utility>

#include "capture_device.h"
#include "capture_timestamp.h"
#include "libcamera/control_ids.h"
#include "h264_encoder.h"
#include "h264_stream_sender.h"
#include "mapped_buffer.h"
#include "request_queue.h"

extern "C" {
#include <libavcodec/avcodec.h>
}

StreamSession::StreamSession(CaptureDevice& capture, H264Encoder& encoder,
                             H264StreamSender& sender, int height,
                             FrameRateCheck rateCheck)
    : capture_(capture),
      encoder_(encoder),
      sender_(sender),
      height_(height),
      rateCheck_(std::move(rateCheck)) {
  capture_.setFrameReadyCallback(
      [this](libcamera::Request* request) { onFrameReady(request); });
  worker_ = std::thread(&StreamSession::workerLoop, this);
}

StreamSession::~StreamSession() {
  if (worker_.joinable()) {
    shutdown();
  }
}

void StreamSession::play() {
  if (playing_.load()) return;
  // Worker is guaranteed idle here (stop() waits for processing_ == 0, and the
  // initial state has no frames). Reset the encoder so the stream begins on a
  // keyframe.
  encoder_.reset();
  rateCheck_.reset();
  playing_.store(true);
  capture_.start();
}

void StreamSession::stop() {
  if (!playing_.exchange(false)) return;
  capture_.stop();

  // Recycle any completed frames that were queued before the stop. The device
  // is now stopped, so recycle() only resets them (no re-queue).
  while (auto request = queue_.tryPop()) {
    capture_.recycle(*request);
  }

  // Wait for a possibly in-flight frame to finish encoding before returning,
  // so play() can safely reset the encoder.
  std::unique_lock<std::mutex> lock(idleMutex_);
  idleCv_.wait(lock, [this] { return processing_.load() == 0; });
}

void StreamSession::shutdown() {
  playing_.store(false);
  capture_.stop();
  queue_.stop();
  if (worker_.joinable()) {
    worker_.join();
  }
}

void StreamSession::onFrameReady(libcamera::Request* request) {
  queue_.push(request);
}

void StreamSession::workerLoop() {
  while (auto opt = queue_.pop()) {
    libcamera::Request* request = *opt;
    if (!playing_.load()) {
      // Stopped mid-frame: recycle without encoding or re-queueing.
      capture_.recycle(request);
      continue;
    }

    processing_.fetch_add(1);
    processFrame(request);
    processing_.fetch_sub(1);
    idleCv_.notify_all();
    capture_.recycle(request);
  }
}

void StreamSession::processFrame(libcamera::Request* request) {
  // Once per play: compare the real frame rate (sensor timestamps) with the
  // target; a wrong sensor_clock_mhz shows up here and nowhere else.
  const auto& md = request->metadata();
  if (auto ts = md.get(libcamera::controls::SensorTimestamp)) {
    auto fd = md.get(libcamera::controls::FrameDuration);
    std::string line = rateCheck_.feed(*ts, fd ? *fd : -1);
    if (!line.empty()) {
      (line.rfind("warn:", 0) == 0 ? std::cerr : std::cout) << line << std::endl;
    }
  }

  const auto& buffers = request->buffers();
  for (auto bufferPair : buffers) {
    libcamera::FrameBuffer* buffer = bufferPair.second;

    MappedBuffer mb;
    if (!mb.map(buffer)) {
      std::cerr << "error: MappedBuffer MAP_FAILED \n";
      return;
    }

    uint8_t* y = mb.plane(0).data;
    uint8_t* u = mb.plane(1).data;
    uint8_t* v = mb.plane(2).data;

    int y_stride = mb.plane(0).length / height_;
    int u_stride = mb.plane(1).length / (height_ / 2);
    int v_stride = mb.plane(2).length / (height_ / 2);

    // capture_ns is the realtime frame capture timestamp required for ball
    // triangulation; it is sent as a standalone SEI NAL RTP packet sharing the
    // frame's RTP timestamp. The encoder may return a frame's packet one call
    // later, so the SEI goes out with the packet it belongs to (matched by
    // pts), right before it.
    uint64_t capture_ns = capture_timestamp_for_request(request);
    uint64_t pts = ns_to_ticks(capture_ns);

    pending_.put(static_cast<int64_t>(pts), capture_ns);
    encoder_.encode(y, y_stride, u, u_stride, v, v_stride, pts);
    while (encoder_.receivePacket() == 0) {
      AVPacket* pkt = encoder_.packet();
      if (auto ns = pending_.take(pkt->pts)) {
        sendSei(*ns, static_cast<uint64_t>(pkt->pts));
      }
      sendEncodedPacket(pkt);
    }
    framesSent_.fetch_add(1);
  }
}

void StreamSession::sendSei(uint64_t capture_ns, uint64_t pts) {
  uint8_t sei_annex[kSeiAnnexBMaxSize];
  size_t sei_len =
      build_capture_timestamp_sei_annexb(capture_ns, sei_annex, sizeof(sei_annex));
  sender_.sendFrame(sei_annex, sei_len, static_cast<uint32_t>(pts));
}

void StreamSession::sendEncodedPacket(AVPacket* pkt) {
  sender_.sendFrame(pkt->data, pkt->size, static_cast<uint32_t>(pkt->pts));
  av_packet_unref(pkt);
}
