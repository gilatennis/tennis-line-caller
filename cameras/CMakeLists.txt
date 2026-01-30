cmake_minimum_required(VERSION 3.20)

project(tennis_line_caller C)

# ask cmake to export compile_commands.json
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

# Use pkg-config to find GStreamer flags (include dirs + libs)
find_package(PkgConfig REQUIRED)

# GStreamer core + app library (appsink/appsrc)
pkg_check_modules(GST REQUIRED gstreamer-1.0 gstreamer-app-1.0 glib-2.0 gio-2.0 libconfig libcjson)

# Build your executable from C file
add_executable(main
  src/main.c
  src/app/app.c
  src/config/config.c
  src/streaming/streaming.c
  src/input/keyboard.c
  src/input/udp.c
  src/debug/latency.c
)

# Tell the compiler where headers are
target_include_directories(main PRIVATE ${GST_INCLUDE_DIRS})

# Tell the linker what libs to link
target_link_libraries(main PRIVATE ${GST_LIBRARIES})

# Some pkg-config setups require extra flags (rare but safe)
target_compile_options(main PRIVATE ${GST_CFLAGS_OTHER})
target_link_options(main PRIVATE ${GST_LDFLAGS_OTHER})
