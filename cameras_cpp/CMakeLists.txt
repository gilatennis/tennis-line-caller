cmake_minimum_required(VERSION 3.20)
project(cameras_cpp CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

find_package(PkgConfig REQUIRED)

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
# TODO: if we can reliably build libcamera locally, we should remove this if block
# elseif(EXISTS "${LIBCAMERA_LOCAL_SRC}/include/libcamera/camera.h")
#   message(STATUS "using local libcamera headers (src dir, no generated headers) at ${LIBCAMERA_LOCAL_SRC}/include/")
#   add_library(libcamera_headers INTERFACE)
#   target_include_directories(libcamera_headers INTERFACE
#     "${LIBCAMERA_LOCAL_SRC}/include"
#     "${LIBCAMERA_LOCAL_SRC}/src"
#   )
#   set(LIBCAMERA_TARGET libcamera_headers)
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

add_executable(cameras_cpp
  src/main.cpp
  src/tennis_camera.cpp
  src/request_queue.cpp
  src/h264_encoder.cpp
  src/h264_stream_sender.cpp
)

target_link_libraries(cameras_cpp PRIVATE
  ${LIBCAMERA_TARGET}
  PkgConfig::AVCODEC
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
