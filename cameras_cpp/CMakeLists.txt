cmake_minimum_required(VERSION 3.16)
project(cameras_cpp CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

set(LIBCAMERA_LOCAL_SRC "$ENV{HOME}/libcamera-src")
# Prefer build dir (has generated headers: formats.h, control_ids.h, property_ids.h)
if(EXISTS "${LIBCAMERA_LOCAL_SRC}/build/include/libcamera/formats.h")
  message(STATUS "using local libcamera headers (build dir) at ${LIBCAMERA_LOCAL_SRC}/build/include/")
  add_library(libcamera_headers INTERFACE)
  target_include_directories(libcamera_headers INTERFACE
    "${LIBCAMERA_LOCAL_SRC}/build/include"
    "${LIBCAMERA_LOCAL_SRC}/include"
    "${LIBCAMERA_LOCAL_SRC}/src"
  )
  set(LIBCAMERA_TARGET libcamera_headers)
elseif(EXISTS "${LIBCAMERA_LOCAL_SRC}/include/libcamera/camera.h")
  message(STATUS "using local libcamera headers (src dir, no generated headers) at ${LIBCAMERA_LOCAL_SRC}/include/")
  add_library(libcamera_headers INTERFACE)
  target_include_directories(libcamera_headers INTERFACE
    "${LIBCAMERA_LOCAL_SRC}/include"
    "${LIBCAMERA_LOCAL_SRC}/src"
  )
  set(LIBCAMERA_TARGET libcamera_headers)
else()
  message(STATUS "libcamera: using system pkg-config")
  find_package(PkgConfig REQUIRED)
  pkg_check_modules(LIBCAMERA REQUIRED libcamera)
  add_library(libcamera_headers INTERFACE)
  target_include_directories(libcamera_headers INTERFACE ${LIBCAMERA_INCLUDE_DIRS})
  target_link_libraries(libcamera_headers INTERFACE ${LIBCAMERA_LIBRARIES})
  set(LIBCAMERA_TARGET libcamera_headers)
endif()

add_executable(cameras_cpp
  src/main.cpp
  src/tennis_camera.cpp
  src/request_queue.cpp
)
target_link_libraries(cameras_cpp PRIVATE ${LIBCAMERA_TARGET})
target_compile_options(cameras_cpp PRIVATE -Wall -Wextra -Wpedantic)

# Dev on macOS: libcamera .dylib not built (Linux-only).
# Allow unresolved symbols at link time for compile-checking.
# Runtime linking on Pi via system libcamera.so will resolve them.
if(APPLE)
  target_link_options(cameras_cpp PRIVATE -Wl,-undefined,dynamic_lookup)
endif()

