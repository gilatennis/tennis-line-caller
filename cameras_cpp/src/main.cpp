#include "h264_encoder.h"
#include "h264_stream_sender.h"
#include "mapped_buffer.h"
#include "libcamera/request.h"
#include "libcamera/framebuffer.h"
#include "request_queue.h"
#include "tennis_camera.h"

#include <condition_variable>
#include <cstdint>
#include <ctime>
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

int main() {
  TennisCamera tennisCamera;
  RequestQueue rq;

  // TODO: make configuration visible in 1 place, perhaps in a config file

  // INFO: 90 fps is not supported by hardware encoder in raspberry pi zero 2 w
  int bitrate = 5000000;
  int width = 1280;
  int height = 720;
  int fps = 60;
  H264Encoder encoder{width, height, fps, bitrate};

  // TODO: host and port should read from config file, or the environment
  const std::string& localAddress = "192.168.18.200";
  const std::string& remoteHost = "192.168.18.134";
  uint16_t localPort = 5000;
  uint16_t remotePort = 5000;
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
          (*req)->reuse(libcamera::Request::ReuseBuffers);
          tennisCamera.queueRequest(*req);
          continue;
        }

        uint8_t* y = mb.plane(0).data;
        uint8_t* u = mb.plane(1).data;
        uint8_t* v = mb.plane(2).data;

        const int h = 720;
        int y_stride = mb.plane(0).length / h;
        int u_stride = mb.plane(1).length / (h / 2);
        int v_stride = mb.plane(2).length / (h / 2);

        struct timespec ts;
        clock_gettime(CLOCK_REALTIME, &ts);
        int64_t pts = (int64_t)ts.tv_sec * 90000 + (int64_t)ts.tv_nsec / 11111;

        // DEBUG
        // static int frameN = 0;
        // if (frameN++ < 5) {
        //   auto sum = [](uint8_t* p, size_t n){ uint64_t s=0; for(size_t i=0;i<n;i++) s+=p[i]; return s; };
        //   std::cout << "frame " << frameN
        //             << " Yavg=" << sum(y, mb.plane(0).length) / mb.plane(0).length
        //             << " Uavg=" << sum(u, mb.plane(1).length) / mb.plane(1).length
        //             << " Vavg=" << sum(v, mb.plane(2).length) / mb.plane(2).length << "\n";
        // }

        encoder.encode(y, y_stride, u, u_stride, v, v_stride, pts);
        while (encoder.receivePacket() == 0) {
          AVPacket* pkt = encoder.packet();
          sender.sendFrame(pkt->data, pkt->size, (uint32_t)pkt->pts);
          av_packet_unref(pkt);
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
    sender.sendFrame(pkt->data, pkt->size, (uint32_t)pkt->pts);
    av_packet_unref(pkt);
  }

  return 0;
}

