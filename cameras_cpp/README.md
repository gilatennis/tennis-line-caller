# cameras_cpp — Pi camera app (current)

Runs on each Raspberry Pi Zero 2 W. Captures the OV9281 with libcamera, encodes H.264 on the
Pi's hardware encoder (FFmpeg `h264_v4l2m2m`, `libx264` fallback) at 1280×720, 60 fps, 5 Mbps,
stamps each frame's sensor capture time (`capture_ns`) in an SEI message, and sends RTP with
uvgRTP to whichever machine sent `play`. Answers `discover` with a JSON status reply.

- Settings: hard-coded in `src/main.cpp` (width, height, fps, bitrate). No gain/exposure
  control yet (see `docs/camera-settings.md`).
- **Known issue:** the modules on pi-camera-2 and pi-camera-3 have 12 MHz crystals and run at
  half the requested fps. Fixed in config: `"sensor_clock_mhz": 12` on their `cameras.json`
  entries makes the app ask those sensors for 120 fps (a real 60); the encoder stays at 60.
  Details: `docs/camera-settings.md`, "Known issue: 12 MHz modules".
- Identity: `~/cameras.json` on the Pi, looked up by hostname.
- Build and install: `./scripts/deploy_cameras_cpp.sh` from the repo root builds on every Pi
  (CMake + Ninja, uvgRTP prebuilt by `scripts/build_uvgrtp.sh`) and installs
  `tennis-camera.service` (systemd, runs `build/cameras_cpp`).
- Tests (off-Pi, build command at the top of each file): `tests/control_test.cpp`,
  `tests/pi_status_test.cpp`, `tests/frame_rate_check_test.cpp`, `tests/pending_timestamps_test.cpp`.

Setup, network and deploy details: `docs/pi-setup.md`.
