# Raspberry Pi Camera Setup

## Enable OV9281 Cameras

```bash
$ sudo vi /boot/firmware/config.txt

# Add this line to the file
dtoverlay=ov9281

$ reboot
```

test if the camera works by running `rpicam-hello` command.
below is an example output if the camera works.

```bash
$ rpicam-hello
[0:01:45.980943449] [1137]  INFO Camera camera_manager.cpp:340 libcamera v0.6.0+rpt20251202
[0:01:46.094128553] [1142]  INFO IPAProxy ipa_proxy.cpp:180 Using tuning file /usr/share/libcamera/ipa/rpi/vc4/ov9281_mono.json
[0:01:46.098419959] [1142]  INFO Camera camera_manager.cpp:223 Adding camera '/base/soc/i2c0mux/i2c@1/ov9281@60' for pipeline handler rpi/vc4
[0:01:46.098710063] [1142]  INFO RPI vc4.cpp:445 Registered camera /base/soc/i2c0mux/i2c@1/ov9281@60 to Unicam device /dev/media3 and ISP device /dev/media0
[0:01:46.098832771] [1142]  INFO RPI pipeline_base.cpp:1111 Using configuration file '/usr/share/libcamera/pipeline/rpi/vc4/rpi_apps.yaml'
Made DRM preview window
Preview window unavailable
Mode selection for 640:400:12:P
    R8,640x400/0 - Score: 2000
    R8,1280x720/0 - Score: 2306.67
    R8,1280x800/0 - Score: 2260
    R10_CSI2P,640x400/0 - Score: 1000
    R10_CSI2P,1280x720/0 - Score: 1306.67
    R10_CSI2P,1280x800/0 - Score: 1260
Stream configuration adjusted
[0:01:46.123436886] [1137]  INFO Camera camera.cpp:1215 configuring streams: (0) 640x400-YUV420/sYCC (1) 640x400-R10_CSI2P/RAW
[0:01:46.124106990] [1142]  INFO RPI vc4.cpp:620 Sensor: /base/soc/i2c0mux/i2c@1/ov9281@60 - Selected sensor format: 640x400-Y10_1X10/RAW - Selected unicam format: 640x400-Y10P/RAW/Linear/Rec601/Full
[0:01:46.150701261] [1145]  WARN IPARPI ipa_base.cpp:1289 Could not set SHARPNESS - no sharpen algorithm
#7 (0.00 fps) exp 33086.00 ag 8.00 dg 1.00
```

## Installing Dependencies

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

## Building on Raspberry Pi

build in the ./cameras/build directory using Ninja build system

```bash
cmake -S ./cameras -B ./cameras/build -G Ninja
```

make clangd see compile_commands.json

```bash
ln -sf ./cameras/build/compile_commands.json compile_commands.json
```

compile the program in the build directory

```bash
cmake --build ./cameras/build
```

## Raspberry Pi Setup

### Wifi

Use the following repository to easily setup wifi on a headless raspberry pi board
<https://github.com/Woody4618/raspberrypi-bookworm-headless-wifi-setup>

### Static IP Assignment

```sh
# "tennis-line-caller is technically the connection profile,
# almost always the name of the wifi connection"

$ sudo nmcli connection modify "tennis-line-caller" \
  ipv4.method manual \
  ipv4.addresses 192.168.0.200/24 \ # pi-camera-0 -> 200, pi-camera-1 -> 201, etc.. pi-camera-5 -> 205
  ipv4.gateway 192.168.0.1 \
  ipv4.dns "192.168.0.1 8.8.8.8"

$ sudo nmcli connection down "tennis-line-caller" && sudo nmcli connection up "tennis-line-caller"

$ sudo nmcli connection modify "Rumah-2.4G" \
  ipv4.method manual \
  ipv4.addresses 192.168.18.200/24 \ # pi-camera-0 -> 200, pi-camera-1 -> 201, etc.. pi-camera-5 -> 205
  ipv4.gateway 192.168.18.1 \
  ipv4.dns "192.168.18.1 8.8.8.8"

$ sudo nmcli connection down "Rumah-2.4G" && sudo nmcli connection up "Rumah-2.4G"
```

## TODOs

- [x] camera program loop
  - [x] idle
  - [x] receive start streaming signal via UDP

- [ ] manual camera board setup :
  - [x] static IP assignment via nmcli
  - [x] camera_id and udp PORT
    - [x] pi-camera-0
    - [x] pi-camera-1
    - [x] pi-camera-2
    - [x] pi-camera-3
    - [x] pi-camera-4
    - [x] pi-camera-5

  - [x] connect 135 deg fov camera hardware to pi-camera-4 and pi-camera-5
  - [x] connect 90 deg fov camera hardware to pi-camera-3
  - [x] swap hostname of pi-camera-0 (90 deg fov) with pi-camera-4 135 deg fov
  - [x] test

## Preprocessing Findings

Test tool: `processing/scripts/test_preprocessing.py`. Tested on session `2026-05-19/14-57-54` camera 0 (BASELINE_NEAR, 135° FOV, OV9281 mono sensor).

Goal: improve ball detection recall on wide-FOV cameras where ball is only ~2 pixels.

### Results

| Variant | Effect | Verdict |
|----------|--------|--------|
| **none** (raw) | Baseline | — |
| **clahe** | Zero detections. CLAHE contrast equalization creates patterns the model was never trained on. | Dead end |
| **unsharp** | +2 true positive frames vs raw at same conf. No false positives added. Small (~0.02) confidence boost. | Ship |
| **clahe+unsharp** | Most detections overall, but also most false positives. | Reject |

### Mechanism

Unsharp mask boosts edge contrast (ball vs court Δ goes from ~2 to ~20), making model's conv filters activate stronger on the same 2-pixel blob. It does NOT overcome the resolution limitation — the model still works with ~2 pixels. It exploits contrast to get stronger signal from those same pixels.

### Planned Implementation (TODO)

- [ ] Per-camera confidence threshold in `ball_detector.py`:
  - Cameras 0, 5 (wide-FOV BASELINE): `conf=0.25`
  - Other cameras: `conf=0.45` (default)
  - Tracker's `confirmation_frames=3` and `min_track_conf=0.3` suppress false positives from lower conf
- [ ] Unsharp mask preprocessing in `ball_detector.py`:
  - `--preprocess unsharp` CLI flag in `main.py`
  - Apply `cv2.GaussianBlur` + `cv2.addWeighted` before YOLO inference
  - Configurable sigma (default 3.0) and strength (default 1.5)
- [ ] Evaluate on 500+ frames across multiple sessions before considering model retraining

## Deployment

`scripts/deploy_cameras.sh` pushes code + config to all Pis, builds, and installs systemd service.

```bash
# Deploy with default config
./scripts/deploy_cameras.sh

# Deploy with alternate config
./scripts/deploy_cameras.sh system_config.dev.json
```

Config file copies to remote as `system_config.json`. Remote C binary always reads that path.

- [x] processing program
  - [x] detect all cameras
  - [x] receive all camera streams

- [x] camera setup program
  - [x] auto-discover + enrollment (pairing)
  - [x] automatic ID and PORT assignment
  - [x] static IP assignment

- [ ] camera gain adjustment while streaming

- [ ] bounce detection development loop
  - [ ] line caller engine consume video streams
    - [x] video streams from file (for testing and development workflow)
    - [ ] video streams from udp over the network
  - [ ] line caller engine detect ball bounces
    - [ ] detect ball using YOLO model
    - [ ] kalman filter position estimation and prediction
    - [ ] detect bounce (change in velocity)
  - [ ] line caller engine detect tennis court lines
  - [ ] line caller engine detect bounce in or out.
    - [ ] detect in/out singles play
    - [ ] detect in/out doubles play
    - [ ] detect serve faults
