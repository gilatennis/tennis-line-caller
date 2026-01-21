# Installing Dependencies on Raspberry Pi
```bash
# to build c binary
$ sudo apt install cmake ninja-build pkgconf clang

# gstreamer library
$ sudo apt install -y \
  gstreamer1.0-tools \
  gstreamer1.0-plugins-base \
  gstreamer1.0-plugins-good \
  gstreamer1.0-plugins-bad \
  gstreamer1.0-plugins-ugly \
  libgstreamer1.0-dev \
  libgstreamer-plugins-base1.0-dev
```


# Building on Raspberry Pi
build in the ./cameras/build directory using Ninja build system

```bash
$ cmake -S ./cameras -B ./cameras/build -G Ninja
```

make clangd see compile_commands.json

```bash
$ ln -sf ./cameras/build/compile_commands.json compile_commands.json
```

compile the program in the build directory
```bash
$ cmake --build ./cameras/build
```


# TODOs

- [x] camera program loop
  - [x] idle
  - [x] receive start streaming signal via UDP

- [ ] manual camera board identifier : camera_id and udp PORT
- [ ] manual camera board static IP assignment
- [ ] compile_cameras_program script 

- [ ] camera program deploy script
  - [ ] push new code to raspberry pi
  - [ ] build on the pi
  - [ ] restart / run via systemd

- [ ] processing program
  - [ ] detect all cameras
  - [ ] receive all camera streams

- [ ] camera setup program
  - [ ] auto-discover + enrollment (pairing)
  - [ ] automatic ID and PORT assignment
  - [ ] static IP assignment

