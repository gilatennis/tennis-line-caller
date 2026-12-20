cmake_minimum_required(VERSION 3.20)
project(cameras_cpp CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

find_package(PkgConfig REQUIRED)

find_package(Threads REQUIRED)

# uvgRTP: prefer a prebuilt copy (scripts/build_uvgrtp.sh, run once per Pi by
# the deploy script). Building it inside this tree means any CMakeLists.txt
# change regenerates its definitions.hh and recompiles all of uvgRTP (~4 min on
# a Pi Zero 2 W). Fall back to FetchContent when no prebuilt copy exists
# (macOS dev, first deploy).
set(UVGRTP_ROOT "$ENV{HOME}/uvgrtp-v4.0.1" CACHE PATH "Prebuilt uvgRTP (src/ + build/)")
if(EXISTS "${UVGRTP_ROOT}/build/libuvgrtp.a" AND EXISTS "${UVGRTP_ROOT}/.built")
  message(STATUS "uvgRTP: using prebuilt ${UVGRTP_ROOT}")
  add_library(uvgrtp STATIC IMPORTED)
  set_target_properties(uvgrtp PROPERTIES
    IMPORTED_LOCATION "${UVGRTP_ROOT}/build/libuvgrtp.a"
  )
  target_link_libraries(uvgrtp INTERFACE Threads::Threads)
  add_library(uvgrtp_headers INTERFACE)
  target_include_directories(uvgrtp_headers INTERFACE
    "${UVGRTP_ROOT}/src/include"
    "${UVGRTP_ROOT}/build/include"
  )
else()
  message(STATUS "uvgRTP: no prebuilt copy, building from source (FetchContent)")
  include(FetchContent)
  FetchContent_Declare(
    uvgrtp
    GIT_REPOSITORY https://github.com/ultravideo/uvgRTP.git
    GIT_TAG v4.0.1
    GIT_SHALLOW true
  )
  FetchContent_MakeAvailable(uvgrtp)

  # Force-include <algorithm> for every uvgRTP translation unit.
  # uvgRTP v4.0.1 uses std::find_if without including <algorithm>.
  # GCC 14.2.0 libstdc++ fails on this; libc++ works by accident.
  target_compile_options(uvgrtp PRIVATE -include "algorithm")

  add_library(uvgrtp_headers INTERFACE)
  target_include_directories(uvgrtp_headers INTERFACE
    "${uvgrtp_SOURCE_DIR}/include"
    "${uvgrtp_BINARY_DIR}/include"
  )
endif()

set(LIBCAMERA_LOCAL_SRC "$ENV{HOME}/libcamera-src")
# Prefer build dir (has generated headers: formats.h, control_ids.h, property_ids.h)
# TODO: add documentation on how to build libcamera locally
if(EXISTS "${LIBCAMERA_LOCAL_SRC}/build/include/libcamera/formats.h")
  message(STATUS "using local libcamera headers (build dir) at ${LIBCAMERA_LOCAL_SRC}/build/include/")
  add_library(libcamera_headers INTERFACE)
  target_include_directories(libcamera_headers INTERFACE
    "${LIBCAMERA_LOCAL_SRC}/build/include"
    "${LIBCAMERA_LOCAL_SRC}/include"
    "${LIBCAMERA_LOCAL_SRC}/src"
  )
  set(LIBCAMERA_TARGET libcamera_headers)
else()
  message(STATUS "libcamera: using system pkg-config")
  pkg_check_modules(LIBCAMERA REQUIRED libcamera)
  add_library(libcamera_headers INTERFACE)
  target_include_directories(libcamera_headers INTERFACE ${LIBCAMERA_INCLUDE_DIRS})
  target_link_libraries(libcamera_headers INTERFACE ${LIBCAMERA_LIBRARIES})
  set(LIBCAMERA_TARGET libcamera_headers)
endif()

pkg_check_modules(AVCODEC REQUIRED IMPORTED_TARGET
  libavcodec libavutil libswscale libavformat
)

pkg_check_modules(CJSON REQUIRED IMPORTED_TARGET libcjson)

add_executable(cameras_cpp
  src/main.cpp
  src/capture_device.cpp
  src/capture_timestamp.cpp
  src/command_listener.cpp
  src/frame_rate_check.cpp
  src/h264_encoder.cpp
  src/h264_stream_sender.cpp
  src/pending_timestamps.cpp
  src/pi_status.cpp
  src/request_queue.cpp
  src/stream_session.cpp
  src/system_config.cpp
  src/time_source.cpp
)

target_link_libraries(cameras_cpp PRIVATE
  ${LIBCAMERA_TARGET}
  PkgConfig::AVCODEC
  PkgConfig::CJSON
  uvgrtp_headers
  uvgrtp
)

target_compile_options(cameras_cpp PRIVATE -Wall -Wextra -Wpedantic)

# Dev on macOS: libcamera .dylib not built (Linux-only).
# Allow unresolved symbols at link time for compile-checking.
# Runtime linking on Pi via system libcamera.so will resolve them.
if(APPLE)
  target_link_options(cameras_cpp PRIVATE -Wl,-undefined,dynamic_lookup)
endif()
