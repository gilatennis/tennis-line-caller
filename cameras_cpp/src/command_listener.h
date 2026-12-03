#pragma once

#include <atomic>
#include <cstdint>
#include <functional>
#include <string>
#include <thread>

// Command received on the camera control plane.
enum class StreamCommand { Play, Stop, Quit, Discover };

struct ControlMessage {
  StreamCommand cmd;
  std::string peer;         // sender IPv4 address
  bool claimClock = false;  // "discover sync": follow the sender's time server
};

// Parse one control datagram (trailing CR/LF ignored). Returns false for
// unknown/empty input. Pure, for off-Pi tests.
bool parse_control_message(const std::string& text, ControlMessage& out);

// UDP transport for the camera control plane. Binds INADDR_ANY:port.
// Protocol (ASCII):
//   play           start streaming to the sender (its address, our stream_port)
//   stop / quit
//   discover       reply (unicast to the sender) with statusProvider()'s JSON
//   discover sync  same, and the sender becomes our time server (sent by the
//                  processing program, which serves SNTP; read-only status
//                  tools send plain "discover" so they don't steal the clock)
// Each message is dispatched to onCommand on the listener thread; for
// discover the reply is sent first.
class CommandListener {
  public:
    CommandListener(uint16_t port,
                    std::function<void(const ControlMessage&)> onCommand,
                    std::function<std::string()> statusProvider = nullptr);
    ~CommandListener();

    CommandListener(const CommandListener&) = delete;
    CommandListener& operator=(const CommandListener&) = delete;

    // Whether the socket was created and bound successfully.
    bool ok() const { return ok_; }

    // Stop and join the listener thread.
    void shutdown();

  private:
    void loop();

    std::function<void(const ControlMessage&)> onCommand_;
    std::function<std::string()> statusProvider_;
    int fd_ = -1;
    std::thread thread_;
    std::atomic<bool> stop_{false};
    bool ok_ = false;
};
