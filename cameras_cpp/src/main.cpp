#include "capture_device.h"
#include "command_listener.h"
#include "h264_encoder.h"
#include "h264_stream_sender.h"
#include "pi_status.h"
#include "stream_session.h"
#include "system_config.h"
#include "time_source.h"

#include <atomic>
#include <chrono>
#include <condition_variable>
#include <csignal>
#include <exception>
#include <iostream>
#include <memory>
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

  int width = 1280;
  int height = 720;
  // INFO: 90 fps is not supported by hardware encoder in raspberry pi zero 2 w
  const int target_fps = 60;  // delivered frame rate, also the encoder's
  int bitrate = 5000000;

  // A 12 MHz module runs at half speed: ask the sensor for more so it really
  // delivers target_fps. The encoder always gets target_fps.
  const int sensor_fps =
      requested_sensor_fps(target_fps, config.sensor_clock_mhz);
  if (config.sensor_clock_mhz != 24.0) {
    std::cout << "info: sensor clock " << config.sensor_clock_mhz
              << " MHz: requesting " << sensor_fps
              << " fps from the sensor for a real " << target_fps << std::endl;
  }
  if (sensor_fps > 120) {
    std::cerr << "warn: requested sensor fps " << sensor_fps
              << " is above the OV9281 limit (120); the real rate will be lower than "
              << target_fps << std::endl;
  }

  // A missing/broken sensor must not crash-loop the service: keep answering
  // discovery so the operator sees "sensor missing" instead of "offline".
  std::unique_ptr<CaptureDevice> capture;
  std::string sensorError;
  try {
    capture = std::make_unique<CaptureDevice>(sensor_fps);
  } catch (const std::exception& e) {
    sensorError = e.what();
    while (!sensorError.empty() &&
           (sensorError.back() == '\n' || sensorError.back() == ' ')) {
      sensorError.pop_back();
    }
    std::cerr << "error: camera sensor unavailable: " << sensorError
              << "; running without streaming" << std::endl;
  }

  H264Encoder encoder{width, height, target_fps, bitrate};
  H264StreamSender sender;
  std::unique_ptr<StreamSession> session;
  if (capture) {
    session = std::make_unique<StreamSession>(
        *capture, encoder, sender, height,
        FrameRateCheck(target_fps, config.sensor_clock_mhz));
    std::cout << "info: capture timestamp via SEI NAL enabled (uuid=GILATENNIS)"
              << std::endl;
  }

  // Everything below runs on the listener thread only (status replies and
  // commands), so the meter, sender destination and time source need no locks.
  FpsMeter fpsMeter;
  TimeSourceFollower timeSource;
  auto statusProvider = [&]() {
    StatusInputs in;
    in.camera_id = config.camera_id;
    in.position = config.position;
    in.streaming = session && session->isPlaying();
    in.sensor_ok = capture != nullptr;
    in.sensor_error = sensorError;
    double now = std::chrono::duration<double>(
                     std::chrono::steady_clock::now().time_since_epoch())
                     .count();
    if (in.streaming) {
      in.fps = fpsMeter.sample(session->framesSent(), now);
    } else {
      fpsMeter.reset();
      in.fps = 0.0;
    }
    in.stream_dest = sender.dest();
    collect_system_status(in);
    return build_status_json(in);
  };

  auto onCommand = [&](const ControlMessage& msg) {
    switch (msg.cmd) {
      case StreamCommand::Play: {
        if (!session) {
          std::cerr << "warn: play from " << msg.peer
                    << " ignored: no camera sensor" << std::endl;
          break;
        }
        if (config.stream_port == 0) {
          std::cerr << "warn: play from " << msg.peer << " ignored: "
                    << config.hostname << " not in cameras.json" << std::endl;
          break;
        }
        // Stream to whoever pressed play. A play from a different machine
        // while streaming moves the stream there.
        std::string dest = msg.peer + ":" + std::to_string(config.stream_port);
        if (session->isPlaying() && sender.dest() == dest) break;
        if (session->isPlaying()) session->stop();  // sender idle after this
        if (!sender.open(msg.peer, config.stream_port)) break;
        session->play();
        break;
      }
      case StreamCommand::Stop:
        if (session) session->stop();
        break;
      case StreamCommand::Quit:
        g_quit.store(true, std::memory_order_release);
        g_cv.notify_all();
        break;
      case StreamCommand::Discover:
        if (msg.claimClock) timeSource.follow(msg.peer);
        break;
    }
  };

  CommandListener listener(config.control_port, onCommand, statusProvider);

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
  if (session) session->shutdown();
  return 0;
}
