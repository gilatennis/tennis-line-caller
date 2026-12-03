# Raspberry Pi Camera Setup

Setup for each Pi camera node (pi-camera-0 … pi-camera-5).

## Enable OV9281 Cameras

```bash
$ sudo vi /boot/firmware/config.txt

# Add this line to the file
dtoverlay=ov9281

$ reboot
```

Test that the camera works with `rpicam-hello`. A working camera prints something like:

```bash
$ rpicam-hello
[0:01:45.980943449] [1137]  INFO Camera camera_manager.cpp:340 libcamera v0.6.0+rpt20251202
[0:01:46.094128553] [1142]  INFO IPAProxy ipa_proxy.cpp:180 Using tuning file /usr/share/libcamera/ipa/rpi/vc4/ov9281_mono.json
[0:01:46.098419959] [1142]  INFO Camera camera_manager.cpp:223 Adding camera '/base/soc/i2c0mux/i2c@1/ov9281@60' for pipeline handler rpi/vc4
...
Mode selection for 640:400:12:P
    R8,640x400/0 - Score: 2000
    R8,1280x720/0 - Score: 2306.67
    R8,1280x800/0 - Score: 2260
    R10_CSI2P,640x400/0 - Score: 1000
    R10_CSI2P,1280x720/0 - Score: 1306.67
    R10_CSI2P,1280x800/0 - Score: 1260
...
#7 (0.00 fps) exp 33086.00 ag 8.00 dg 1.00
```

## Installing Dependencies

```bash
# to build the camera binary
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

The C++ camera app (`cameras_cpp/`) additionally fetches uvgRTP via CMake and
expects a local libcamera build at `~/libcamera-src` (see `cameras_cpp/CMakeLists.txt`).

## Building on the Pi (C app, `cameras/`)

```bash
cmake -S ./cameras -B ./cameras/build -G Ninja
ln -sf ./cameras/build/compile_commands.json compile_commands.json   # for clangd
cmake --build ./cameras/build
```

## Network

### Wifi

See [`pi-wifi-setup.md`](pi-wifi-setup.md) — T2U Nano driver install, stable
interface names, 5 GHz boot init, per-SSID interface binding.

### Static IP Assignment

pi-camera-0 → `.200`, pi-camera-1 → `.201`, … pi-camera-5 → `.205`.

```sh
# "tennis-line-caller" is the connection profile name,
# almost always the name of the wifi connection

$ sudo nmcli connection modify "tennis-line-caller" \
  ipv4.method manual \
  ipv4.addresses 192.168.0.200/24 \
  ipv4.gateway 192.168.0.1 \
  ipv4.dns "192.168.0.1 8.8.8.8"

$ sudo nmcli connection down "tennis-line-caller" && sudo nmcli connection up "tennis-line-caller"

# dev network
$ sudo nmcli connection modify "Rumah-2.4G" \
  ipv4.method manual \
  ipv4.addresses 192.168.18.200/24 \
  ipv4.gateway 192.168.18.1 \
  ipv4.dns "192.168.18.1 8.8.8.8"

$ sudo nmcli connection down "Rumah-2.4G" && sudo nmcli connection up "Rumah-2.4G"
```

## Hardware Assignment

- 135° FOV lenses: pi-camera-0, pi-camera-4, pi-camera-5
  (pi-camera-0's hostname was swapped with the original pi-camera-4)
- 90° FOV lens: pi-camera-3

## Deployment

Both scripts push code + config to all Pis, build, and install the systemd service.

```bash
# C++ app (current): finds the Pis by discovery, works on any network
./scripts/deploy_cameras_cpp.sh [--skip-install-packages] [--skip-build] [--target=<id>] [cameras.json]

# C app (legacy, still uses system_config*.json with fixed IPs)
./scripts/deploy_cameras.sh
./scripts/deploy_cameras.sh system_config.dev.json
```

`cameras.json` (repo root) is the single camera identity map: hostname → id,
position, stream_port, plus `ips` hints (the static addresses a Pi may have on
the court/home routers, used for unicast and ssh). It is copied to the Pi as
`~/cameras.json`; the Pi looks itself up by hostname. Nothing network-specific
is deployed:

- the Pi streams to whichever machine sent `play`;
- its clock follows the processing program, which sends `discover sync`.
  cameras_cpp runs `/usr/local/sbin/tennis-set-time-source <ip>` (sudoers rule
  installed by the deploy), which writes
  `/etc/chrony/sources.d/tennis-central.sources`. Plain `discover`
  (`camera_status.py`, the standalone status page) never moves the clock;
  `camera_status.py --claim-clock` does, if something serves SNTP on :4123
  (`python processing/ntp_server.py`).

The Pis have no RTC. With no time server their clock is wrong after a reboot
(seen: 89 days behind); the deploy clamps future-dated sources so the build
still works.
