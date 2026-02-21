# Camera Settings

The cameras use the **OmniVision OV9281** sensor on Raspberry Pi, captured via
`libcamerasrc` in a GStreamer pipeline. This document covers the sensor capabilities,
all configurable parameters, and the current/optimal settings.

See also: [camera-positions.md](camera-positions.md) for court geometry and physical
camera placement.

Reference: `cameras/src/streaming/streaming.c`


## OV9281 Sensor Specifications

| Spec                | Value                                      |
|---------------------|--------------------------------------------|
| Sensor              | OmniVision OV9281                          |
| Resolution          | 1MP (1280 x 800 native)                   |
| Pixel Size          | 3.0 um x 3.0 um                           |
| Optical Format      | 1/4"                                       |
| Shutter Type        | Global shutter (OmniPixel 3-GS)           |
| Color               | Monochrome (no color filter array)         |
| Max FPS (full res)  | 120 fps @ 1280x800                         |
| Max FPS (VGA)       | 180 fps @ 640x400                          |
| Output Format       | 8/10-bit RAW                               |
| Interface           | 2-lane MIPI CSI-2                          |
| Binning             | 2x2 monochrome binning supported           |
| Special Features    | ROI selection, context switching, LED PWM, strobe control |


## Available Sensor Modes

Modes available on Raspberry Pi (check with `libcamera-hello --list-cameras`):

| Mode | Resolution | Max FPS | Bit Depth | Notes                              |
|------|------------|---------|-----------|-------------------------------------|
| 0    | 1280x800   | 120     | 10-bit    | Full resolution, full FOV           |
| 1    | 1280x720   | 120     | 10-bit    | Cropped (40 lines removed top/bottom) |
| 2    | 640x400    | 180+    | 10-bit    | 2x2 binning, full FOV, better noise |
| 3    | 640x480    | 180+    | 10-bit    | 2x2 binning, cropped               |


## Current GStreamer Pipeline

As defined in `cameras/src/streaming/streaming.c`:

```
libcamerasrc awb-enable=false !
video/x-raw,format=NV12,width=1280,height=720,framerate=60/1 !
tee name=t
  t. ! queue leaky=downstream max-size-buffers=1 !
       appsink name=sink emit-signals=true sync=false max-buffers=1 drop=true
  t. ! queue ! videoconvert !
       x264enc tune=zerolatency speed-preset=ultrafast
         key-int-max=30 bframes=0 bitrate=2000 !
       rtph264pay config-interval=1 pt=96 !
       udpsink name=udp_out host=<central_ip> port=<stream_port> sync=false
```


## Capture Settings

These are negotiated in the `video/x-raw` caps filter between `libcamerasrc` and the
rest of the pipeline.

| Parameter   | Current Value | Available Options           | Notes                                    |
|-------------|---------------|-----------------------------|------------------------------------------|
| `format`    | NV12          | NV12, YUV420                | NV12 is standard for Pi ISP output       |
| `width`     | 1280          | 1280, 640                   |                                          |
| `height`    | 720           | 800, 720, 480, 400          | 720 crops 40 lines vs native 800         |
| `framerate` | 60/1          | 120/1, 60/1, 30/1           | Up to 120fps at 1280px, 180fps at 640px  |


## Exposure & Gain Controls

The OV9281 has a global shutter, so all pixels in a frame are exposed simultaneously.
For tennis ball tracking, consistent exposure and gain prevents frame-to-frame brightness
fluctuation and timing jitter.

These controls are set via `libcamerasrc` properties or the libcamera API.

### libcamerasrc Element Properties

Set directly in the pipeline string (e.g., `libcamerasrc property=value`):

| Property         | Type  | Current | Description                              |
|------------------|-------|---------|------------------------------------------|
| `awb-enable`     | bool  | false   | Auto White Balance -- **disable for OV9281** (monochrome sensor) |
| `ae-enable`      | bool  | (auto)  | Auto Exposure + Auto Gain -- set `false` for manual control |
| `exposure-value` | float | (auto)  | EV compensation (log2). Only effective when AE is enabled. 0.0 = no change, +1.0 = 2x brighter |
| `camera-name`    | string| (auto)  | Select camera by name when multiple cameras are connected |

### libcamera API Controls

These require programmatic access (libcamera C++ API, `cam` tool, or picamera2).
They cannot be set directly as `libcamerasrc` pipeline string properties.

| Control              | Type       | Range / Values                  | Description                              |
|----------------------|------------|---------------------------------|------------------------------------------|
| `AeEnable`           | bool       | true / false                    | Master toggle for auto exposure + gain   |
| `ExposureTime`       | int32 (us) | ~29 to ~8333 (at 120fps)       | Manual exposure time in microseconds. Max depends on framerate |
| `AnalogueGain`       | float      | 1.0 to ~15.5                   | Analogue gain multiplier (linear). 1.0 = no gain |
| `FrameDurationLimits`| int64[2] (us) | e.g. [8333, 8333] for 120fps | Lock min/max frame duration to prevent timing jitter |
| `AeExposureMode`     | enum       | Normal(0), Short(1), Long(2), Custom(3) | AE strategy when AE is enabled |
| `AeMeteringMode`     | enum       | CentreWeighted(0), Spot(1), Matrix(2), Custom(3) | AE metering region |
| `AeConstraintMode`   | enum       | Normal(0), Highlight(1), Shadows(2), Custom(3) | AE constraint strategy |
| `AeFlickerMode`      | enum       | Off(0), Manual(1), Auto(2)     | Flicker avoidance -- **Off** for outdoor courts |
| `AeFlickerPeriod`    | int32 (us) | 10000 (50Hz), 8333 (60Hz)      | Only used when flicker mode is Manual    |


## Image Processing Controls

Set via the libcamera API. These are applied by the Pi's ISP after sensor readout.

| Control      | Type  | Default | Range        | Notes                                    |
|--------------|-------|---------|--------------|------------------------------------------|
| `Brightness` | float | 0.0     | -1.0 to 1.0  | Fixed brightness offset                  |
| `Contrast`   | float | 1.0     | 0.0+         | >1.0 increases contrast. Useful for line detection |
| `Sharpness`  | float | 1.0     | 0.0+         | 0.0 disables sharpening. Consider disabling for CV-based processing to avoid edge artifacts |
| `Gamma`      | float | (auto)  | 0.0+         | Fixed gamma correction curve              |
| `ScalerCrop` | Rect  | (full)  | sensor-dependent | Region of interest crop               |

**Irrelevant controls for OV9281 (monochrome sensor):**
- `AwbEnable`, `AwbMode`, `ColourGains`, `ColourTemperature`, `ColourCorrectionMatrix` -- no color filter array
- `Saturation` -- no color to saturate
- `AfMode`, `AfRange`, `AfSpeed`, `LensPosition` -- OV9281 uses a fixed-focus lens


## Encoder Settings

H.264 encoding via `x264enc`, then packetized for RTP/UDP streaming to the central node.

| Parameter        | Current Value  | Description                              | Notes                  |
|------------------|----------------|------------------------------------------|------------------------|
| `tune`           | zerolatency    | Disables B-frames, reduces lookahead. Minimizes encode latency | Keep for real-time     |
| `speed-preset`   | ultrafast      | Fastest encoding, lowest CPU. Trades compression efficiency for speed | Needed for Pi's limited CPU |
| `bitrate`        | 2000 (kbps)    | Target bitrate. Higher = better quality, more network bandwidth | 2000 kbps for 1280x720@60fps |
| `key-int-max`    | 30             | Max frames between keyframes. Lower = faster seek/recovery, larger stream | 30 = one keyframe per 0.5s at 60fps |
| `bframes`        | 0              | No B-frames. Reduces latency (no reordering needed) | Keep at 0 for real-time |


## RTP / UDP Streaming Settings

| Parameter          | Current Value | Description                              |
|--------------------|---------------|------------------------------------------|
| `config-interval`  | 1             | Send SPS/PPS with every keyframe. Allows late-joiners to start decoding immediately |
| `pt`               | 96            | RTP payload type for H.264 (dynamic range 96-127) |
| `sync`             | false         | Disable clock-based pacing on udpsink -- send packets as fast as they're produced |


## Optimal Settings

TODO: Record the optimal settings after experimentation. Use the table below to track
what was tested and what worked best.

### Settings to Experiment With

Key variables to test:

1. **Resolution & framerate** -- 1280x800@120fps vs 1280x720@60fps vs 640x400@120fps.
   Higher resolution helps line detection accuracy; higher framerate helps ball tracking.

2. **Exposure time** -- shorter exposure reduces motion blur on the ball but needs more
   gain (noise). Start with auto, then lock to a fixed value.

3. **Analogue gain** -- higher gain brightens the image but adds noise. Find the minimum
   gain that gives adequate brightness for the court lighting conditions.

4. **Contrast & sharpness** -- may improve or degrade line detection depending on the
   processing pipeline. Test with sharpness disabled (0.0) vs default (1.0).

5. **Bitrate** -- test 1500, 2000, 3000, 4000 kbps. Higher bitrate preserves detail
   but may cause network congestion with 6 cameras streaming simultaneously.
   Total bandwidth at 2000 kbps x 6 cameras = 12 Mbps.

6. **Keyframe interval** -- shorter interval (15) gives faster error recovery but
   increases bandwidth. Longer interval (60) is more efficient but slower recovery.

### Test Results

| Test | Resolution | FPS | Exposure (us) | Gain | Bitrate (kbps) | Sharpness | Notes / Result |
|------|-----------|-----|---------------|------|----------------|-----------|----------------|
|      |           |     |               |      |                |           |                |
|      |           |     |               |      |                |           |                |
|      |           |     |               |      |                |           |                |

### Chosen Settings

Once testing is complete, record the final chosen settings here:

```
# libcamerasrc settings
awb-enable=false
ae-enable=TODO
# exposure-time=TODO (us, via libcamera API)
# analogue-gain=TODO (via libcamera API)

# Capture caps
format=TODO
width=TODO
height=TODO
framerate=TODO

# Encoder
tune=zerolatency
speed-preset=ultrafast
bitrate=TODO
key-int-max=TODO
bframes=0

# RTP
config-interval=1
pt=96
```
