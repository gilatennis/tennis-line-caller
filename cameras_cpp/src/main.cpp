#include "capture_device.h"
#include "command_listener.h"
#include "h264_encoder.h"
#include "h264_stream_sender.h"
#include "stream_session.h"
#include "system_config.h"

#include <atomic>
#include <condition_variable>
#include <csignal>
#include <iostream>
#include <mutex>

std::atomic<bool> g_quit{false};
static std::mutex g_mutex;
static std::condition_variable g_cv;

static void onSigInt(int) {
  g_quit.store(true, std::memory_order_release);
  g_cv.notify_all();
}

int main() {
  SystemConfig config;
  if (!load_config(config)) {
    std::cerr << "error: failed to load config; aborting" << std::endl;
    return 1;
  }

  // INFO: 90 fps is not supported by hardware encoder in raspberry pi zero 2 w
  int width = 1280;
  int height = 720;
  int fps = 60;
  int bitrate = 5000000;

  CaptureDevice capture;
  H264Encoder encoder{width, height, fps, bitrate};
  H264StreamSender sender(config.local_address, config.remote_host,
                          config.stream_port, config.stream_port);
  StreamSession session(capture, encoder, sender, height);

  std::cout << "info: capture timestamp via SEI NAL enabled (uuid=GILATENNIS)"
            << std::endl;

  CommandListener listener(config.control_port, [&](StreamCommand cmd) {
    switch (cmd) {
      case StreamCommand::Play:
        session.play();
        break;
      case StreamCommand::Stop:
        session.stop();
        break;
      case StreamCommand::Quit:
        g_quit.store(true, std::memory_order_release);
        g_cv.notify_all();
        break;
    }
  });

  if (!listener.ok()) {
    std::cerr << "error: failed to start control listener; aborting"
              << std::endl;
    return 1;
  }

  std::signal(SIGINT, onSigInt);

  {
    std::unique_lock<std::mutex> lock(g_mutex);
    g_cv.wait(lock, [] { return g_quit.load(); });
  }

  listener.shutdown();
  session.shutdown();
  return 0;
}
