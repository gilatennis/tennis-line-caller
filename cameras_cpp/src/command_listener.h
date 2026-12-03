#pragma once

#include <atomic>
#include <cstdint>
#include <functional>
#include <string>
#include <thread>

// Command received on the camera control plane.
enum class StreamCommand { Play, Stop, Quit };

// UDP transport for the camera control plane. Binds a datagram socket to
// INADDR_ANY:port and parses the ASCII protocol ("play"/"stop"/"quit") into
// StreamCommand, dispatching each to the provided callback on the listener
// thread. "discover" (usually broadcast by the central machine) is answered
// with statusProvider()'s JSON, sent unicast back to the sender.
class CommandListener {
  public:
    CommandListener(uint16_t port, std::function<void(StreamCommand)> onCommand,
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

    std::function<void(StreamCommand)> onCommand_;
    std::function<std::string()> statusProvider_;
    int fd_ = -1;
    std::thread thread_;
    std::atomic<bool> stop_{false};
    bool ok_ = false;
};
