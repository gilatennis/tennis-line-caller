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

- `q` - Quit the program
- `s` - Stop all cameras
- `p` - Play/start all cameras (if stopped)
- `d` - Toggle discovery status display
- `r` - Force rediscovery of cameras
- `h` - Show help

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

## Grid Layout

The display automatically adjusts based on the number of cameras:

- 1 camera: 1x1 (full screen)
- 2 cameras: 1x2 (side by side)
- 3-4 cameras: 2x2 grid
- 5-6 cameras: 2x3 grid

Offline cameras show a placeholder with "OFFLINE" status.

## Future Enhancements

- [ ] Record streams to files for ML dataset creation
- [ ] Real-time line calling inference on frames
- [ ] Automatic camera enrollment/pairing
- [ ] Configurable stream quality/bitrate
- [ ] Multi-monitor support
