#pragma once

#include <cstddef>
#include <cstdint>
#include <map>
#include <sys/mman.h>
#include <utility>
#include <vector>

#include <libcamera/framebuffer.h>

struct MappedPlane {
  uint8_t* data;
  std::size_t length;
};

class MappedBuffer {
 public:
  MappedBuffer() = default;

  MappedBuffer(const MappedBuffer&) = delete;
  MappedBuffer& operator=(const MappedBuffer&) = delete;

  bool map(const libcamera::FrameBuffer* buffer) {
    struct Info {
      uint8_t* addr = nullptr;
      std::size_t mapLength = 0;
    };
    std::map<int, Info> infos;

    for (const auto& p : buffer->planes()) {
      auto& info = infos[p.fd.get()];
      info.mapLength = std::max(info.mapLength,
                                static_cast<std::size_t>(p.offset) + p.length);
    }

    for (const auto& p : buffer->planes()) {
      auto& info = infos[p.fd.get()];
      if (!info.addr) {
        void* addr = mmap(nullptr, info.mapLength, PROT_READ, MAP_SHARED,
                          p.fd.get(), 0);
        if (addr == MAP_FAILED) {
          return false;
        }
        info.addr = static_cast<uint8_t*>(addr);
        maps_.emplace_back(info.addr, info.mapLength);
      }
      planes_.push_back({info.addr + p.offset, p.length});
    }

    return true;
  }

  MappedPlane plane(std::size_t i) const { return planes_[i]; }

  ~MappedBuffer() {
    for (const auto& m : maps_) {
      munmap(m.first, m.second);
    }
  }

 private:
  std::vector<std::pair<uint8_t*, std::size_t>> maps_;
  std::vector<MappedPlane> planes_;
};
