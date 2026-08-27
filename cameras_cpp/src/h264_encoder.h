#pragma once

#include <string>

extern "C" {
#include <libavcodec/avcodec.h>
#include <libavutil/avutil.h>
#include <libavutil/frame.h>
}

class H264Encoder {
  public:
    H264Encoder(int width, int height, int fps, int bitrate_bps);
    ~H264Encoder();

    H264Encoder(const H264Encoder&) = delete; // copy constructor
    H264Encoder& operator=(const H264Encoder&) = delete; // copy assignment

    int encode(const uint8_t* y, int y_stride,
               const uint8_t* u, int u_stride,
               const uint8_t* v, int v_stride,
               int64_t pts);
    int receivePacket();
    int flush();
    AVPacket* packet() { return packet_; }
    AVCodecContext* codecContext() { return ctx_; }
    const std::string& backendName() const { return backendName_; }

  private:
    AVPacket* packet_ = nullptr;
    AVCodecContext* ctx_ = nullptr;
    AVFrame* frame_ = nullptr;
    const AVCodec* codec_ = nullptr;
    std::string backendName_; // "h264_v4l2m2m" or "libx264"
};
