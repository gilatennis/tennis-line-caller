#include "h264_encoder.h"
#include "h264_stream_sender.h"
#include "libcamera/control_ids.h"
#include "mapped_buffer.h"
#include "libcamera/request.h"
#include "libcamera/framebuffer.h"
#include "request_queue.h"
#include "sei_nal.h"
#include "system_config.h"
#include "tennis_camera.h"

#include <condition_variable>
#include <cstdint>
#include <ctime>
#include <iostream>
#include <mutex>
#include <atomic>
#include <csignal>
#include <string>
#include <thread>

extern "C" {
#include <libavcodec/avcodec.h>
}

std::atomic<bool> g_stop{false};
static std::condition_variable g_cv;

static void onSigInt(int) {
  g_stop.store(true, std::memory_order_release);
  g_cv.notify_all();
}

static inline uint64_t get_realtime_capture_timestamp(libcamera::Request* req) {
  struct timespec rt, mono;
  clock_gettime(CLOCK_REALTIME, &rt);
  clock_gettime(CLOCK_MONOTONIC, &mono);
  int64_t realtime_ns = (int64_t)rt.tv_sec * 1000000000 + rt.tv_nsec;
  int64_t monotonic_ns = (int64_t)mono.tv_sec * 1000000000 + mono.tv_nsec;
  int64_t offset_ns = realtime_ns - monotonic_ns;

  int64_t sensor_ns;
  std::optional<long long> sensor_monotonic_ns = req->metadata().get(libcamera::controls::SensorTimestamp);
  if (!sensor_monotonic_ns.has_value()) {
    std::cerr << "error: failed to get sensor_monotonic_ns \n";
    sensor_ns = monotonic_ns;
  } else {
    sensor_ns = static_cast<int64_t>(sensor_monotonic_ns.value());
  }
  uint64_t capture_ns = sensor_ns + offset_ns;

  return capture_ns;
}

// capture_ns [ns] -> 90 kHz ticks. H.264 over RTP uses a fixed media clock of
// 90,000 ticks/second (RFC 6184), so ticks = capture_ns * 90000 / 1e9.
// Decomposed to avoid 64-bit overflow: each whole 1 ms contributes 90 ticks.
static inline uint64_t ns_to_ticks(uint64_t capture_ns) {
  return (capture_ns / 1000000) * 90               // whole 1 ms units * 90 ticks/ms
       + ((capture_ns % 1000000) * 90) / 1000000;  // fractional remainder, 0..89 ticks
}

// 90 kHz ticks -> ns. Exact inverse of ns_to_ticks (round-trip error < 1 tick
// ≈ 11.1 us). Used to recover capture_ns from the encoder's packet pts.
static inline int64_t ticks_to_ns(uint64_t ticks) {
  return (int64_t)((ticks / 90000) * 1000000000ULL)
       + (int64_t)(((ticks % 90000) * 1000000000ULL) / 90000);
}

// Send the frame's capture_ns as a standalone SEI RTP packet sharing the
// frame's RTP timestamp, so a receiver groups SEI + slice into one access unit.
static void sendSei(H264StreamSender& sender, uint64_t capture_ns, uint64_t pts) {
  uint8_t sei_annex[kSeiAnnexBMaxSize];
  size_t sei_len = build_sei_annexb(capture_ns, sei_annex, sizeof(sei_annex));
  sender.sendFrame(sei_annex, sei_len, (uint32_t)pts);
}

// Send one encoded packet and release it.
static void sendEncodedPacket(H264StreamSender& sender, AVPacket* pkt) {
  sender.sendFrame(pkt->data, pkt->size, (uint32_t)pkt->pts);
  av_packet_unref(pkt);
}

int main() {
  TennisCamera tennisCamera;
  RequestQueue rq;

  // INFO: 90 fps is not supported by hardware encoder in raspberry pi zero 2 w
  int bitrate = 5000000;
  int width = 1280;
  int height = 720;
  int fps = 60;
  H264Encoder encoder{width, height, fps, bitrate};

  std::cout << "info: capture timestamp via SEI NAL enabled (uuid=GILATENNIS)"
            << std::endl;

  // TODO: make configuration visible in 1 place, perhaps in a config file
  SystemConfig config;
  if (!load_config(config)) {
    std::cerr << "error: failed to load config; aborting" << std::endl;
    return 1;
  }
  const std::string& localAddress = config.local_address;
  const std::string& remoteHost = config.remote_host;
  uint16_t localPort = config.stream_port;
  uint16_t remotePort = config.stream_port;
  H264StreamSender sender(localAddress, remoteHost, localPort, remotePort);

  tennisCamera.setRequestCompleteCallback([&](libcamera::Request* request) {
    rq.push(request);
  });

  std::thread requestProcessor([&] {
    while (auto req = rq.pop()) {
      const auto& buffers = (*req)->buffers();
      for (auto bufferPair : buffers) {
        libcamera::FrameBuffer* buffer = bufferPair.second;

        MappedBuffer mb;
        if (!mb.map(buffer)) {
          std::cerr << "error: MappedBuffer MAP_FAILED \n";
          (*req)->reuse(libcamera::Request::ReuseBuffers);
          tennisCamera.queueRequest(*req);
          continue;
        }

        uint8_t* y = mb.plane(0).data;
        uint8_t* u = mb.plane(1).data;
        uint8_t* v = mb.plane(2).data;

        int y_stride = mb.plane(0).length / height;
        int u_stride = mb.plane(1).length / (height / 2);
        int v_stride = mb.plane(2).length / (height / 2);

        // capture_ns == realtime frame capture timestamp required for ball
        // triangulation. Sent as a standalone SEI NAL RTP packet (shared RTP
        // timestamp with the frame's slice packets).
        uint64_t capture_ns = get_realtime_capture_timestamp(*req);
        uint64_t pts = ns_to_ticks(capture_ns);

        sendSei(sender, capture_ns, pts);
        encoder.encode(y, y_stride, u, u_stride, v, v_stride, pts);
        while (encoder.receivePacket() == 0) {
          sendEncodedPacket(sender, encoder.packet());
        }
      }

      if (!g_stop.load()) {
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

  tennisCamera.stop();
  rq.stop();
  requestProcessor.join();
  encoder.flush();

  while (encoder.receivePacket() == 0) {
    AVPacket* pkt = encoder.packet();
    uint64_t pts = (uint64_t)pkt->pts;
    int64_t capture_ns = ticks_to_ns(pts);

    sendSei(sender, capture_ns, pts);
    sendEncodedPacket(sender, pkt);
  }

  return 0;
}

