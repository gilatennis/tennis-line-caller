#include "h264_stream_sender.h"
#include "uvgrtp/util.hh"

#include <iostream>

H264StreamSender::~H264StreamSender() { close(); }

bool H264StreamSender::open(const std::string& remoteHost, uint16_t port) {
  if (strm_ && remoteHost == remote_ && port == port_) return true;
  close();
  // Remote-only session: uvgRTP binds the local socket to any address.
  sess_ = ctx_.create_session(remoteHost);
  if (!sess_) {
    std::cerr << "error: RTP session to " << remoteHost << " failed\n";
    return false;
  }
  strm_ = sess_->create_stream(port, port, RTP_FORMAT_H264, RCE_NO_FLAGS);
  if (!strm_) {
    std::cerr << "error: RTP stream to " << remoteHost << ":" << port
              << " failed\n";
    ctx_.destroy_session(sess_);
    sess_ = nullptr;
    return false;
  }
  remote_ = remoteHost;
  port_ = port;
  std::cout << "info: streaming to " << dest() << std::endl;
  return true;
}

void H264StreamSender::close() {
  if (strm_) {
    sess_->destroy_stream(strm_);
    strm_ = nullptr;
  }
  if (sess_) {
    ctx_.destroy_session(sess_);
    sess_ = nullptr;
  }
  remote_.clear();
  port_ = 0;
}

std::string H264StreamSender::dest() const {
  return strm_ ? remote_ + ":" + std::to_string(port_) : "";
}

void H264StreamSender::sendFrame(const uint8_t* data, size_t size, uint32_t rtpTs) {
  if (!strm_ || !data || size == 0) return;
  strm_->push_frame(const_cast<uint8_t*>(data), size, rtpTs, RTP_NO_FLAGS);
}
