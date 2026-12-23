# Camera Settings

The cameras are **OmniVision OV9281** sensors on Raspberry Pi Zero 2 W. The current camera app is
`cameras_cpp/`. The older C + GStreamer app (`cameras/`) is legacy; its settings are at the end.

See also: [camera-positions.md](camera-positions.md) for court geometry and physical
camera placement.


## Current settings (`cameras_cpp/`)

| Setting | Value | Where |
|---|---|---|
| Resolution | 1280×720 (native 1280×800, cropped by 40 lines) | `src/main.cpp` |
| Frame rate | 60 fps | `src/main.cpp` |
| Bitrate | 5 Mbps per camera (about 30 Mbps for six) | `src/main.cpp` |
| Encoder | Pi hardware H.264 (`h264_v4l2m2m`, `libx264` fallback), no B-frames, a keyframe every 0.5 s | `src/h264_encoder.cpp` |
| Exposure and gain | **Automatic** | `src/capture_device.cpp` |

All are fixed in the code: there is no gain or exposure command yet. Manual exposure is written but
commented out. Restoring it is open work (`docs/roadmap.md`), with 1500 µs and gain 1 as the target:
short enough to freeze the ball, and bright enough on the indoor court with outside light.

**Why 60 fps:** the sensor can do more, but the Pi Zero 2 W's hardware encoder cannot stream 90 fps.
See the roadmap, "Frame rate".


## OV9281 Sensor

### Specifications

| Spec                | Value                                      |
|---------------------|--------------------------------------------|
| Sensor              | OmniVision OV9281                          |
| Resolution          | 1MP (1280 x 800 native)                   |
| Pixel Size          | 3.0 um x 3.0 um                           |
| Shutter Type        | Global shutter                             |
| Color               | Monochrome (no color filter array)         |
| Max FPS             | 120 fps @ 1280x800, 180 fps @ 640x400     |
| Interface           | 2-lane MIPI CSI-2                          |

### Available Modes

(check with `libcamera-hello --list-cameras`)

| Mode | Resolution | Max FPS | Notes                              |
|------|------------|---------|-------------------------------------|
| 0    | 1280x800   | 120     | Full resolution -- **not working** |
| 1    | 1280x720   | 120     | Works but choppy with artifacts |
| 2    | 640x400    | 180+    | 2x2 binning, full FOV, better noise |
| 3    | 640x480    | 180+    | 2x2 binning, cropped               |

### Known issue: 12 MHz modules on pi-camera-2 and pi-camera-3

**Workaround: `"sensor_clock_mhz": 12` on the pi-camera-2 and pi-camera-3 entries in
`cameras.json`.** `cameras_cpp` then asks those sensors for 120 fps (a real 60) and keeps the
encoder at 60. All other Pis are unchanged.

Found 2026-12-18. The camera modules now on **pi-camera-2** and **pi-camera-3** carry a
**12.000 MHz** crystal. The good modules (e.g. pi-camera-1) carry 24.000 MHz, which is the clock
the driver assumes. With half the input clock the sensor runs all of its timing at half speed:

- It delivers exactly **half the requested frame rate** (60 → 30, 90 → 45, 120 → 60).
- The **real exposure is twice the setting** (2 ms set = 4 ms real). libcamera still reports the
  setting, so `ExposureTime` metadata is wrong by 2× on these modules.
- Nothing on the Pi can detect this: settings, reported `FrameDuration` and dmesg all look normal.
  Only the `SensorTimestamp` gaps (33.33 ms instead of 16.67 ms) show it.

How it was proven: `fps_probe` and raw unicam sequence numbers (no dropped frames, the sensor
itself is slow); the fault followed the module when it was swapped between Pis; at the same fixed
exposure the slow cameras came out about 2× brighter; finally the crystal markings (12.000 vs 24.000).

Workaround details:

- `cameras_cpp` requests round(60 × 24 / `sensor_clock_mhz`) fps from the sensor: 120 for a
  12 MHz module, 60 when the key is absent (24 MHz). The H.264 encoder always runs at 60.
  On start it logs `info: sensor clock 12 MHz: requesting 120 fps ...` on these two Pis, and a
  `warn:` line if a request would exceed the sensor's 120 fps limit.
- Timestamps (`capture_ns`) come from the sensor, so the timing maths downstream stays correct.
- With a fixed shutter (not used yet; auto-exposure corrects itself), set **half** the exposure
  you want. A comment in `capture_device.cpp` says so.
- The key belongs to the **module**, not the Pi. If a module is moved, move the key with it in
  `cameras.json` and redeploy. Check the crystal marking (small silver can on the module board)
  on any new or swapped module, and run `linecaller/tools/fps_probe.py` after any swap.
- A wrong key fails both ways: a 12 MHz module **without** the key runs at 30 fps, and a
  24 MHz module **with** `sensor_clock_mhz: 12` really runs at 120 fps into an encoder set up
  for 60 (the Pi Zero 2 W encoder can't keep up above 60, so expect dropped or late frames).
- **Built-in check:** about 2 s after every `play`, `cameras_cpp` measures the real frame rate
  from the sensor timestamps and logs one line: `info: frame rate check: measured 60.0 fps ...,
  libcamera FrameDuration <n> us`. If the measured rate is more than 10% off 60, it is a
  `warn: frame rate check: ...` line naming `sensor_clock_mhz` instead. See it with
  `journalctl -u tennis-camera.service | grep 'frame rate check'`.

Verified 2026-12-18 after deploying `cameras_cpp` with the key: `fps_probe` on-Pi fps
pi-camera-0 59.9, 1 59.9, **2 59.9**, **3 60.1**, 4 59.9, 5 59.4 (2 and 3 were 30 before). Only 2 and 3
log the `sensor clock 12 MHz` line; no `warn:` lines.
Frame rate check verified the same day: `info: ... measured 60.0 fps` on all six (FrameDuration
8328 us on 2 and 3, 16657 us on the others). With the key removed on pi-camera-2 it logged
`warn: frame rate check: measured 30.0 fps, expected 60 ... sensor_clock_mhz 24`.

Permanent fix: replace both modules with 24 MHz versions (check the crystal marking on arrival:
sellers may sell 12 MHz and 24 MHz versions under the same name), or swap the crystal for a
24.000 MHz part in the same package (hot-air surface-mount rework). Then delete the
`sensor_clock_mhz` keys.


## libcamera API Controls (Advanced)

`cameras_cpp` sets these through the libcamera C++ API (`src/capture_device.cpp`); the legacy app sets them as
`libcamerasrc` properties (e.g. `exposure-time=2000`).

| Control              | Type       | Range / Values                  | Description                              |
|----------------------|------------|---------------------------------|------------------------------------------|
| `AeEnable`           | bool       | true / false                    | Master toggle for auto exposure + gain   |
| `ExposureTime`       | int32 (us) | ~29 to ~8333 (at 120fps)       | Manual exposure time in microseconds     |
| `AnalogueGain`       | float      | 1.0 to ~15.5                   | Analogue gain multiplier                 |
| `FrameDurationLimits`| int64[2] (us) | e.g. [8333, 8333] for 120fps | Lock frame duration to prevent jitter   |
| `AeFlickerMode`      | enum       | Off(0), Manual(1), Auto(2)     | Flicker avoidance -- **Off** for outdoor  |

**Irrelevant for OV9281 (monochrome, fixed-focus):**
- `AwbEnable`, `AwbMode`, `ColourGains`, `Saturation`, `AfMode`, `AfRange`, `LensPosition`


## Legacy C app (`cameras/`)

Everything below describes the old GStreamer app: 90 fps, software encoding, 2 Mbps. "Current" in these
tables means that app's last settings, not today's cameras. Code: `cameras/src/streaming/streaming.c`.

### Hardware Limitations

**Pi Zero 2W is not capable of 1280x800@120fps.**

The Pi Zero 2W's VideoCore IV GPU only supports H.264 encode up to **1080p30** (30 fps at 1080p). 1280x800@120fps is ~2.7x more demanding than 1080p30.

The current pipeline uses `x264enc` (software encoding) with `ultrafast` preset, which is even more demanding than hardware encoding. Benchmarks show Pi Zero 2W can only manage ~19 fps for 1080p with hardware encoding - software would be much worse.

**Realistic options for Pi Zero 2W:**
- 1280x720@60fps should work reliably
- 1280x720@90fps is the practical maximum (the legacy app's config; `cameras_cpp` streams 60 fps)
- 640x400@120fps would also work if you need higher framerate

If you need 120fps capture, use a Pi 3B+ or Pi 4.

### Current Chosen Settings

Indoor court with natural lighting from outside:

```
# GStreamer pipeline (as defined in cameras/src/streaming/streaming.c)
libcamerasrc awb-enable=false ae-enable=false exposure-time=1500 analogue-gain=1 !
video/x-raw,format=NV12,width=1280,height=720,framerate=90/1 !
tee name=t
  t. ! queue leaky=downstream max-size-buffers=1 !
       appsink name=sink emit-signals=true sync=false max-buffers=1 drop=true
  t. ! queue leaky=downstream max-size-buffers=2 !
       videoconvert !
       x264enc tune=zerolatency speed-preset=ultrafast
         key-int-max=45 bframes=0 bitrate=2000 !
       rtph264pay config-interval=1 pt=96 !
       udpsink name=udp_out host=<central_ip> port=<stream_port> sync=false
```

**Tuning notes:**
- If images are too dark or noisy, increase `exposure-time` (up to ~11000 us at 90fps,
  but motion blur increases) or increase `analogue-gain` (up to ~15.5, adds noise)
- If images are too bright, decrease `exposure-time` or `analogue-gain`
- Indoor court with outside lighting is bright enough for gain=1 (no amplification needed)
- Global shutter eliminates rolling shutter distortion but does NOT eliminate
  motion blur -- short `exposure-time` is what prevents motion blur

### Tweakable Parameters

#### Capture Settings

| Parameter   | Current Value | Available Options           | Notes                                    |
|-------------|---------------|-----------------------------|------------------------------------------|
| `format`    | NV12          | NV12, YUV420                | NV12 is standard for Pi ISP output       |
| `width`     | 1280          | 1280, 640                   |                                          |
| `height`    | 720           | 800, 720, 480, 400          | 720 crops 40 lines vs native 800         |
| `framerate` | 90/1          | 120/1, 90/1, 60/1, 30/1     | Up to 120fps at 1280px, 180fps at 640px  |


#### Exposure & Gain

The OV9281 has a global shutter, so all pixels in a frame are exposed simultaneously.
For tennis ball tracking, consistent exposure and gain prevents frame-to-frame brightness
fluctuation and timing jitter.

| Property         | Type  | Current | Description                              |
|------------------|-------|---------|------------------------------------------|
| `awb-enable`     | bool  | false   | Auto White Balance -- **disable for OV9281** (monochrome sensor) |
| `ae-enable`      | bool  | false   | Auto Exposure + Auto Gain -- disabled for manual control |
| `exposure-time`  | int   | 1500    | Exposure time in microseconds. 1500 us = 1/667s -- short enough to freeze tennis ball motion |
| `analogue-gain`  | float | 1       | Analogue gain multiplier (1.0-15.5). Minimum gain sufficient for indoor court with outside lighting |


#### Image Processing

| Control      | Type  | Default | Range        | Notes                                    |
|--------------|-------|---------|--------------|------------------------------------------|
| `Brightness` | float | 0.0     | -1.0 to 1.0  | Fixed brightness offset                  |
| `Contrast`   | float | 1.0     | 0.0+         | >1.0 increases contrast. Useful for line detection |
| `Sharpness`  | float | 1.0     | 0.0+         | 0.0 disables sharpening. Consider disabling for CV-based processing to avoid edge artifacts |


#### Encoder Settings

H.264 encoding via `x264enc`, then packetized for RTP/UDP streaming to the central node.

| Parameter        | Current Value  | Description                              | Notes                  |
|------------------|----------------|------------------------------------------|------------------------|
| `tune`           | zerolatency    | Disables B-frames, reduces lookahead. Minimizes encode latency | Keep for real-time     |
| `speed-preset`   | ultrafast      | Fastest encoding, lowest CPU. Trades compression efficiency for speed | Needed for Pi's limited CPU |
| `bitrate`        | 2000 (kbps)    | Target bitrate. Higher = better quality, more network bandwidth | 2000 kbps for 1280x720@90fps |
| `key-int-max`    | 45             | Max frames between keyframes. Lower = faster seek/recovery, larger stream | 45 = one keyframe per 0.5s at 90fps |
| `bframes`        | 0              | No B-frames. Reduces latency (no reordering needed) | Keep at 0 for real-time |


#### Streaming Settings

| Parameter          | Current Value | Description                              |
|--------------------|---------------|------------------------------------------|
| `config-interval`  | 1             | Send SPS/PPS with every keyframe. Allows late-joiners to start decoding immediately |
| `pt`               | 96            | RTP payload type for H.264 (dynamic range 96-127) |
| `sync`             | false         | Disable clock-based pacing on udpsink -- send packets as fast as they're produced |

### Settings to Experiment With

Key variables to test (resolution/framerate covered in Hardware Limitations above):

1. **Exposure time** -- shorter exposure reduces motion blur on the ball but needs more
   gain (noise). Start with auto, then lock to a fixed value.

2. **Analogue gain** -- higher gain brightens the image but adds noise. Find the minimum
   gain that gives adequate brightness for the court lighting conditions.

3. **Contrast & sharpness** -- may improve or degrade line detection depending on the
   processing pipeline. Test with sharpness disabled (0.0) vs default (1.0).

4. **Bitrate** -- test 1500, 2000, 3000, 4000 kbps. Higher bitrate preserves detail
   but may cause network congestion with 6 cameras streaming simultaneously.
   Total bandwidth at 2000 kbps x 6 cameras = 12 Mbps.

5. **Keyframe interval** -- shorter interval (15) gives faster error recovery but
   increases bandwidth. Longer interval (60) is more efficient but slower recovery.

#### Test Results

| Test | Resolution | FPS | Exposure (us) | Gain | Bitrate (kbps) | Notes / Result |
|------|-----------|-----|---------------|------|----------------|----------------|
| 1    | 1280x800  | 120 | 2000          | 15   | 2000           | Camera does not run |
| 2    | 1280x720  | 120 | 2000          | 15   | 2000           | Works but choppy |
| 3    | 1280x720  | 90  | 1500          | 1    | 2000           | Best brightness for indoor court with outside lighting |

### Runtime gain and exposure (legacy C app)

Changed via UDP or keyboard without restarting the pipeline; the OV9281 applies both at once.

| Command | Range | Example |
|---|---|---|
| `gain=<float>` | 1.0–15.5 | `gain=4.0` |
| `exposure=<int>` | 29–11000 µs | `exposure=800` |

Code: `cameras/src/app/app.c` (setters), `cameras/src/input/udp.c`, `cameras/src/input/keyboard.c`.
