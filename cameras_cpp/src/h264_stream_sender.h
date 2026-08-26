#include <cstddef>
#include <cstdint>
#include <string>

#include <uvgrtp/lib.hh>

class H264StreamSender {
  public:
    H264StreamSender(const std::string& host, uint16_t port, uint16_t localPort = 0);
    ~H264StreamSender();
    H264StreamSender(const H264StreamSender&) = delete;
    H264StreamSender& operator=(const H264StreamSender&) = delete;
    void sendNal(const uint8_t* nal, size_t nalSize);
  private:
    uvgrtp::context ctx_;
    uvgrtp::session* sess_ = nullptr;
    uvgrtp::media_stream* strm_ = nullptr;
};
