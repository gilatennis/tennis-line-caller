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
  gstreamer1.0-libcamera \
  libgstreamer1.0-dev \
  libgstreamer-plugins-base1.0-dev \
  libcjson1 libcjson-dev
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

# Raspberry Pi Setup

## Wifi :
Use the following repository to easily setup wifi on a headless raspberry pi board
https://github.com/Woody4618/raspberrypi-bookworm-headless-wifi-setup


## Static IP Assignment:
```sh
# "tennis-line-caller is technically the connection profile,
# almost always the name of the wifi connection"
$ sudo nmcli connection modify "tennis-line-caller" \
  ipv4.method manual \
  ipv4.addresses 192.168.0.200/24 \ # pi-camera-0 -> 200, pi-camera-1 -> 201, etc.. pi-camera-5 -> 205
  ipv4.gateway 192.168.0.1 \
  ipv4.dns "192.168.0.1 8.8.8.8"
```


# TODOs

- [x] camera program loop
  - [x] idle
  - [x] receive start streaming signal via UDP

- [ ] manual camera board setup :
  - [x] static IP assignment via nmcli
  - [x] camera_id and udp PORT
    - [x] pi-camera-0
    - [x] pi-camera-1
    - [x] pi-camera-2
    - [ ] pi-camera-3
    - [ ] pi-camera-4
    - [ ] pi-camera-5

- [ ] deploy_cameras.sh
  - [x] push new code to raspberry pi
  - [x] setup config file on each camera
  - [x] build on the pi
  - [ ] restart / run via systemd

- [ ] processing program
  - [ ] detect all cameras
  - [ ] receive all camera streams

- [ ] camera setup program
  - [ ] auto-discover + enrollment (pairing)
  - [ ] automatic ID and PORT assignment
  - [ ] static IP assignment

