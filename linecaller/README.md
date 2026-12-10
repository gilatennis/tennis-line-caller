# Processing (central computer)

Receives the six camera streams, synchronizes them, records, and runs ball detection and
tracking live. The offline line-calling pipeline lives in `tools/`; how to use it:
[`docs/line-calling.md`](../docs/line-calling.md).

## Installation

```bash
# Install Python dependencies
pip install -r requirements.txt

# Install GStreamer (if not already installed)
# Ubuntu/Debian:
sudo apt-get install -y \
  gstreamer1.0-tools \
  gstreamer1.0-plugins-base \
  gstreamer1.0-plugins-good \
  gstreamer1.0-plugins-bad \
  gstreamer1.0-plugins-ugly \
  libgstreamer1.0-dev \
  libgstreamer-plugins-base1.0-dev \
  gir1.2-gstreamer-1.0
```

## Live program

```bash
python -m linecaller.live.main --sync-strategy grid          # discover, stream, display
python -m linecaller.live.main --sync-strategy grid --track  # plus YOLO + Kalman tracking
python -m linecaller.live.main --simulate --session-date 2026-09-15 --session-time 11-05-57 --track
```

Other flags: `--stream-fps` (default 60), `--status-port` (status page, default 8080),
`--config` (default `cameras.json`), `--sync-debug`. Use `--sync-strategy grid` when recording:
frame N in every file is the same instant, and each camera gets a `.capture_ns.csv` sidecar.

Keys (click the video window first): `q` quit, `p` play, `s` stop, `c` start/stop recording,
`v` detection on/off, `d` discovery display, `r` rediscover, `h` help; in playback `Space`
pause, `.` / `,` step one frame, `>` / `<` step ten.

Cameras are listed in `../cameras.json` by Pi hostname (id, position, stream port 5000–5005,
optional `ips` hints). No IP of this machine is configured: the Pis stream to whoever sends
`play`, and their clocks follow this machine's SNTP server (:4123). Discovery and the status
page: [`docs/pi-setup.md`](../docs/pi-setup.md).

## Modules

| Subpackage | Modules |
|---|---|
| `core/` | `court.py`, `calibration.py`, `calib_session.py`, `court_draw.py`, `rig.py` (cameras.json), `timebase.py` (frame-rate scaling), `schema.py`, `match_settings.py` (`take.json`), `eval_labels.py` |
| `detect/` | `ball_detector.py` (YOLO), `ball_tracker.py` (per-camera Kalman), `detection_types.py`, `offline_detect.py` |
| `calls/` | `clean_rallies.py`, `bounce_2d.py`, `line_judge.py`, `call_lines.py`, `replay.py`, `replay_session.py`, `stream_motion.py`, `stream_rallies.py` |
| `live/` | Live program: `main.py`, `app_state.py`, `command_handler.py`, `stream_pipeline.py`, `display_manager.py`; cameras: `camera_discovery.py`, `camera_status.py` (health table), `status_server.py` (status page), `camera_controller.py`, `bandwidth_monitor.py`; streams and sync: `stream_receiver.py` (GStreamer per camera), `sei_timestamp.py`, `synchronizer.py`, `ntp_server.py`, `recorder.py`, `simulation.py` |
| `tools/` | `process_take.py` runs `offline_detect` → `clean_rallies` → `call_lines` → `render_demo.py`; also `calibrate_court.py`, `review_calls.py`, `replay_take.py`, `run_eval.py`, `fps_probe.py`, and diagnostics (`timeline.py`, `find_bounces.py`, `label_bounces.py`, `ball_count_scan.py`, `compare_calls.py`) |

Also: `paths.py` (where `recordings/`, `cameras.json`, the model weights live) and `testing.py`
(synthetic takes shared by `tests/` and the app's tests).

Tests live in [`../tests/`](../tests/); run `pytest` from the repo root.

## Pyright

`pyrightconfig.json` is gitignored because the `venvPath` differs between machines (e.g. `/Users/...` on macOS vs `/home/...` on Linux). Create a local `linecaller/pyrightconfig.json` with your correct path:
```json
{
  "venvPath": "/path/to/.pyenv/versions",
  "venv": "tennis-analysis-env",
  "pythonVersion": "3.11"
}
```
Also install the type stubs for PyGObject:
```bash
pip install PyGObject-stubs
```

## Troubleshooting

### Keyboard commands not working
Click on the video window to give it focus before using keyboard commands. A hint message appears at the bottom of the window for the first 5 seconds.

### A camera is missing or shows a problem
Run `python -m linecaller.live.camera_status` (or open the status page): every problem comes with a one-line fix.

### Qt platform plugin errors
If you see errors about "Could not find the Qt platform plugin", the program should automatically handle this by forcing the X11 backend. If issues persist, try setting the environment variable manually:
```bash
export QT_QPA_PLATFORM=xcb
python main.py
```

### PyGObject `libffi` error on macOS
If you see an `ImportError` about `libffi.7.dylib` not found when importing `gi`, this is caused by `pkg-config` resolving `libffi` from the GStreamer framework (`/Library/Frameworks/GStreamer.framework`) instead of Homebrew's version. The bundled GStreamer `libffi` is outdated (version 7) while Homebrew provides version 8.

Fix by reinstalling PyGObject with Homebrew's `libffi` taking priority:
```bash
PKG_CONFIG_PATH="/opt/homebrew/Cellar/libffi/$(brew list --versions libffi | awk '{print $2}')/lib/pkgconfig:$PKG_CONFIG_PATH" \
  pip install --force-reinstall --no-cache-dir PyGObject
```

You can verify the fix by checking that `libffi.8` is linked:
```bash
otool -L $(python -c "import gi; print(gi._gi.__file__)") | grep ffi
# Should show: /opt/homebrew/opt/libffi/lib/libffi.8.dylib
```
