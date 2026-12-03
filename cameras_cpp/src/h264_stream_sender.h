#pragma once

#include <cstddef>
#include <cstdint>
#include <string>

#include <uvgrtp/lib.hh>

// RTP/H.264 sender. Opened on "play" towards the machine that sent it (bound
// to 0.0.0.0, so it works on whichever interface/network the Pi is on).
// open()/close() must not race sendFrame(): call them only while the stream
// session is stopped.
class H264StreamSender {
  public:
    H264StreamSender() = default;
    ~H264StreamSender();
    H264StreamSender(const H264StreamSender&) = delete;
    H264StreamSender& operator=(const H264StreamSender&) = delete;

    // (Re)open towards remoteHost:port (also used as the local source port).
    // No-op if already open to the same destination.
    bool open(const std::string& remoteHost, uint16_t port);
    void close();
    bool isOpen() const { return strm_ != nullptr; }
    // "ip:port" of the current destination, "" when closed.
    std::string dest() const;

    void sendFrame(const uint8_t* data, size_t size, uint32_t rtpTs);

  private:
    uvgrtp::context ctx_;
    uvgrtp::session* sess_ = nullptr;
    uvgrtp::media_stream* strm_ = nullptr;
    std::string remote_;
    uint16_t port_ = 0;
};
