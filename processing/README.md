# Tennis Line Caller - Processing Program

Python-based central processing node that receives video streams from multiple Raspberry Pi cameras and displays them in a grid layout.

## Features

- **Camera Discovery**: Periodically pings cameras from `system_config.json` to check availability
- **Stream Control**: Sends UDP commands (play/stop/quit) to cameras
- **Stream Reception**: Receives RTP/H264 streams via GStreamer
- **Grid Display**: Shows all camera feeds in a configurable grid layout (1x1, 1x2, 2x2, 2x3)
- **Real-time Processing**: Extracts frames as numpy arrays ready for ML inference

## Architecture

```
main.py                    # Entry point & orchestration
camera_discovery.py        # Ping-based camera discovery
camera_controller.py       # UDP command sender (play/stop/quit)
stream_receiver.py         # GStreamer pipeline per camera
display_manager.py         # OpenCV multi-stream display
requirements.txt           # Python dependencies
```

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

## Usage

```bash
# Run the processing program
python main.py
```

### Controls

**Important**: Click on the video window first to give it keyboard focus before using these commands.

- `q` - Quit the program
- `s` - Stop all cameras
- `p` - Play/start all cameras (if stopped)
- `d` - Toggle discovery status display
- `r` - Force rediscovery of cameras
- `h` - Show help

### Wayland Compatibility

If you're running on a Wayland display server and encounter Qt platform plugin errors, the program automatically forces the X11 backend. No manual configuration is needed.

## How It Works

1. **Discovery Phase**: When not streaming, the program periodically pings all cameras listed in `system_config.json` (every 5 seconds by default)

2. **Streaming Phase**: When cameras are available:
   - Sends "play" command via UDP to each camera
   - Starts GStreamer pipeline for each camera to receive RTP/H264 streams
   - Displays streams in a grid layout using OpenCV
   - Pauses discovery to avoid network interference

3. **Shutdown**: Sends "stop" command to all cameras and cleans up resources

## Stream Pipeline

```
Camera → RTP/H264 → UDP Port → udpsrc → rtph264depay → avdec_h264 → videoconvert → appsink → OpenCV
```

Each camera streams to a unique port (5000-5005) as configured in `system_config.json`.

## Configuration

Cameras are configured in `../system_config.json`:

```json
{
  "central_node": {
    "ip": "192.168.18.63",
    "name": "central-processing"
  },
  "cameras": [
    {
      "id": 0,
      "position": "BASELINE_NEAR",
      "stream_port": 5000,
      "control_port": 6000,
      "ip": "192.168.18.200",
      "hostname": "pi-camera-0"
    }
  ]
}
```

**Note**: The program validates that the `central_node.ip` matches this machine's actual IP address on startup. If there's a mismatch, the program will exit with an error to prevent camera configuration issues.

## Grid Layout

The display automatically adjusts based on the number of cameras:

- 1 camera: 1x1 (full screen)
- 2 cameras: 1x2 (side by side)
- 3-4 cameras: 2x2 grid
- 5-6 cameras: 2x3 grid

Offline cameras show a placeholder with "OFFLINE" status.

## Pyright Setup

`pyrightconfig.json` is gitignored because the `venvPath` differs between machines (e.g. `/Users/...` on macOS vs `/home/...` on Linux). Create a local `processing/pyrightconfig.json` with your correct path:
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

### "IP mismatch" error on startup
The `central_node.ip` in `system_config.json` must match this machine's actual IP address. Update the config file with the correct IP or use a tool like `hostname -I` to find your current IP.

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

### Window is unresponsive
If the display window freezes or doesn't respond:
1. Click on the window to ensure it has focus
2. Try pressing 'q' to quit gracefully
3. If still stuck, use Ctrl+C in the terminal or `kill -9 <pid>` to force quit

## Future Enhancements

- [ ] Record streams to files for ML dataset creation
- [ ] Real-time line calling inference on frames
- [ ] Automatic camera enrollment/pairing
- [ ] Configurable stream quality/bitrate
- [ ] Multi-monitor support
