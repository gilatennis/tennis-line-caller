# cameras_cpp — Pi camera app (current)

Runs on each Raspberry Pi Zero 2 W. Captures the OV9281 with libcamera, encodes H.264 on the
Pi's hardware encoder (FFmpeg `h264_v4l2m2m`, `libx264` fallback) at 1280×720, 60 fps, 5 Mbps,
stamps each frame's sensor capture time (`capture_ns`) in an SEI message, and sends RTP with
uvgRTP to whichever machine sent `play`. Answers `discover` with a JSON status reply.

- Settings: hard-coded in `src/main.cpp` (width, height, fps, bitrate). No gain/exposure
  control yet (see `docs/camera-settings.md`).
- Identity: `~/cameras.json` on the Pi, looked up by hostname.
- Build and install: `./scripts/deploy_cameras_cpp.sh` from the repo root builds on every Pi
  (CMake + Ninja, uvgRTP prebuilt by `scripts/build_uvgrtp.sh`) and installs
  `tennis-camera.service` (systemd, runs `build/cameras_cpp`).
- Tests (off-Pi): `tests/control_test.cpp`, `tests/pi_status_test.cpp`.

Setup, network and deploy details: `docs/pi-setup.md`.
