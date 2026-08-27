#include <cstddef>
#include <cstdint>
#include <string>

#include <uvgrtp/lib.hh>

class H264StreamSender {
  public:
    H264StreamSender(const std::string& localAddress, const std::string& remoteHost, uint16_t localPort, uint16_t remotePort);
    ~H264StreamSender();
    H264StreamSender(const H264StreamSender&) = delete;
    H264StreamSender& operator=(const H264StreamSender&) = delete;
    void sendFrame(const uint8_t* data, size_t size, uint32_t rtpTs);
  private:
    uvgrtp::context ctx_;
    uvgrtp::session* sess_ = nullptr;
    uvgrtp::media_stream* strm_ = nullptr;
};
