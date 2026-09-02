#include "h264_encoder.h"
#include <iostream>
#include <stdexcept>

extern "C" {
#include <libavutil/opt.h>
}

H264Encoder::H264Encoder(int width, int height, int fps, int bitrate_bps) {
  codec_ = avcodec_find_encoder_by_name("h264_v4l2m2m");
  if (!codec_) codec_ = avcodec_find_encoder_by_name("libx264");
  if (!codec_) throw std::runtime_error("error: H264Encoder encoder not found");

  backendName_ = codec_->name;
  std::cout << "info: H264Encoder backend using " << backendName_ << std::endl;

  ctx_ = avcodec_alloc_context3(codec_);
  if (!ctx_) throw std::runtime_error("error: H264Encoder alloc context failed");

  ctx_->width = width;
  ctx_->height = height;
  ctx_->framerate = {fps, 1};
  ctx_->time_base = {1, 90000}; // 90 kHz clock. Standard clock rate for MPEG-TS and RTP video. Hardcoded in every RTP spec, every MPEG muxer, every decoder.
  ctx_->pix_fmt = AV_PIX_FMT_YUV420P;
  ctx_->bit_rate = bitrate_bps;
  ctx_->gop_size = fps / 2; // 0.5s keyframe interval
  ctx_->max_b_frames = 0; // disable b frames for real-time streaming to minimize latency
  ctx_->profile = FF_PROFILE_H264_BASELINE;
  ctx_->level = 41;
  ctx_->flags |= AV_CODEC_FLAG_LOW_DELAY;
  ctx_->qmax = 35; // stabilize blocky frames in exchange for a bit of higher latency

  if (std::string(codec_->name) == "libx264") {
    av_opt_set(ctx_->priv_data, "preset", "ultrafast", 0);
    av_opt_set(ctx_->priv_data, "tune", "zerolatency", 0);
    av_opt_set(ctx_->priv_data, "intra-refresh", "1", 0);
  }

  if (avcodec_open2(ctx_, codec_, nullptr) < 0) {
    throw std::runtime_error("error: H264Encoder open codec failed");
  }

  frame_ = av_frame_alloc();
  packet_ = av_packet_alloc();

  if (!frame_ || !packet_) throw std::bad_alloc();
}

H264Encoder::~H264Encoder() {
  if (ctx_) avcodec_free_context(&ctx_);
  if (frame_) av_frame_free(&frame_);
  if (packet_) av_packet_free(&packet_);
}

int H264Encoder::encode(const uint8_t* y, int y_stride,
                        const uint8_t* u, int u_stride,
                        const uint8_t* v, int v_stride,
                        int64_t pts)
{
  frame_->format = ctx_->pix_fmt;
  frame_->height = ctx_->height;
  frame_->width = ctx_->width;
  frame_->data[0] = const_cast<uint8_t*>(y);
  frame_->data[1] = const_cast<uint8_t*>(u);
  frame_->data[2] = const_cast<uint8_t*>(v);
  frame_->linesize[0] = y_stride;
  frame_->linesize[1] = u_stride;
  frame_->linesize[2] = v_stride;
  frame_->pts = pts;

  return avcodec_send_frame(ctx_, frame_);
}

int H264Encoder::flush() {
  return avcodec_send_frame(ctx_, nullptr);
}

void H264Encoder::reset() {
  avcodec_flush_buffers(ctx_);
}

int H264Encoder::receivePacket() {
  return avcodec_receive_packet(ctx_, packet_);
}
