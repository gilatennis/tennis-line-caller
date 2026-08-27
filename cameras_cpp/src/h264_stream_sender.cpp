#include "h264_stream_sender.h"
#include "uvgrtp/util.hh"

H264StreamSender::H264StreamSender(const std::string& localAddress, const std::string& remoteHost, uint16_t localPort, uint16_t remotePort) {
  sess_ = ctx_.create_session(std::make_pair(localAddress, remoteHost));
  strm_ = sess_->create_stream(localPort, remotePort, RTP_FORMAT_H264, RCE_SEND_ONLY);
}

H264StreamSender::~H264StreamSender() {
  if (strm_) {
    sess_->destroy_stream(strm_);
    strm_ = nullptr;
  }
  if (sess_) {
    ctx_.destroy_session(sess_);
    sess_ = nullptr;
  }
}

void H264StreamSender::sendFrame(const uint8_t* data, size_t size, uint32_t rtpTs) {
  if (!strm_ || !data || size == 0) return;
  strm_->push_frame(const_cast<uint8_t*>(data), size, rtpTs, RTP_NO_FLAGS);
}
