# Encoder A/B Benchmark — Findings

> Historical (frozen 2026-12-08). Measured on the legacy C app (GStreamer x264enc). Superseded by `cameras_cpp`, which uses the hardware encoder (`h264_v4l2m2m`); heatsinks and the 5 GHz adapters on cams 0 and 5 are installed. Lenses: cams 0 and 5 are 135°, not 120° as written below.

**Date:** 2026-08-11
**Goal:** pick x264enc vs v4l2h264enc for 720p90 stream; fix blocky/mosaic artifact.

## TL;DR

- `v4l2h264enc` is broken on this Pi (kernel regression); HW encoder chip itself works via `rpicam-vid` MMAL (~30% CPU vs x264 222%, 7.5× win).
- **Stay with x264enc.** Applied optionA params (`bitrate=2500`, `intra-refresh=true`, `config-interval=10`).
- optionA doesn't reduce CPU (~5% delta, within noise) — addresses IDR burst corruption, not the CPU bottleneck.
- **Production diagnostics** (2.5h sustained stream): thermal throttling confirmed (`vcgencmd get_throttled=0x20000`, 80.1°C). Power bank delivers clean voltage — brown-out hypothesis retracted.
- **Revised root cause ranking:** thermal throttle (30-70%) + 2.4 GHz contention (30-50%). Cameras 0/5 (120° FOV, at baselines) hit hardest.

## What we tested

### Setup
- Pi Zero 2 W on tripod ~1m from dev monitor showing test pattern (`bbb_sunflower_1080p_60fps_normal.mp4`).
- 2.4 GHz Wi-Fi, same SSID as production.
- Dev machine: macOS (en0, 192.168.18.70), runs `gst-launch-1.0` + `ffmpeg`.
- Single 30s run per config (no `tc qdisc` loss injection, no repetition).

### Configs

| Config | Bitrate | intra-refresh | config-interval | CPU avg | Temp avg |
|---|---|---|---|---|---|
| baseline | 6000 kbps | off | 1 | 222.0% | 61.5°C |
| optionA | 2500 kbps | true | 10 | 217.2% | 64.2°C |

### Pipeline (x264 baseline / optionA)
```bash
gst-launch-1.0 \
  libcamerasrc awb-enable=false ae-enable=false exposure-time=1500 analogue-gain=1 \
  ! video/x-raw,format=NV12,width=1280,height=720,framerate=90/1 \
  ! videoconvert \
  ! x264enc tune=zerolatency speed-preset=ultrafast \
    key-int-max=45 bframes=0 bitrate=$BITRATE intra-refresh=$IR \
  ! rtph264pay config-interval=$CI pt=96 \
  ! udpsink host=$CENTRAL_IP port=5000 sync=false
```

### HW encoder reference
`rpicam-vid` tested as reference for HW H.264 (libcamera + MMAL): 29.7% CPU avg, 52.1°C temp.

### v4l2h264enc (also tested)
Same pipeline with `v4l2h264enc` substituting `x264enc` — **failed** (see [What we found](#v4l2h264enc--negative-finding)).

### Test harness
```
cameras/test_bench/
├── README.md                       # How to run
├── quick_pick.sh                   # Orchestrator
└── (gitignored: *.yuv *.csv *.err *.stderr *.log)
```

## What we found

### Decision (applied)
Stay with `x264enc`. Diff in `cameras/src/streaming/streaming.c:23-25`:

```diff
- "x264enc tune=zerolatency speed-preset=ultrafast "
- "key-int-max=45 bframes=0 bitrate=6000 ! "
- "rtph264pay config-interval=1 pt=96 ! "
+ "x264enc tune=zerolatency speed-preset=ultrafast "
+ "key-int-max=45 bframes=0 bitrate=2500 intra-refresh=true ! "
+ "rtph264pay config-interval=10 pt=96 ! "
```

### v4l2h264enc — negative finding
`v4l2h264enc` fails immediately on Pi Zero 2 W (kernel 6.12.47+rpt-rpi-v8, firmware Aug 2025) with:
```
bcm2835-codec: bcm2835_codec_start_streaming: Failed enabling i/p port, ret -3
```
Reproduced across 4 pipeline variants + `dtoverlay=vc4-kms-v3d` disable + reboot, all resolutions (640×480@30fps through 1280×720@90fps). HW chip works (`rpicam-vid` succeeds with same `bcm2835-codec`) — v4l2 M2M kernel layer is broken. Upstream: [raspberrypi/linux#3974](https://github.com/raspberrypi/linux/issues/3974) (Pi 4), [#5360](https://github.com/raspberrypi/linux/issues/5360) (Pi Zero 2 W).

### optionA — modest effect on CPU
~5% CPU delta (222% → 217%), within noise. optionA addresses the original IDR burst problem via `intra-refresh=true` (spreads intra blocks across P-frames), not the CPU bottleneck. CPU win requires the MMAL HW encoder (7.5× via `rpicam-vid`).

### Production diagnostics (2.5h sustained stream)

| Check | Result | Meaning |
|---|---|---|
| `vcgencmd get_throttled` | `0x20000` | `arm_freq_capped_occurred` set — thermal throttle happened |
| Current temp | 80.1°C | Right at throttle threshold (80°C) |
| Historical under-voltage | None | Power bank clean — **brown-out hypothesis retracted** |
| Core voltage | 1.2563V | Normal |
| Load average | 2.66 / 2.92 / 2.95 | High, consistent with x264enc at 222% |

### Revised root cause

| Cause | Confidence | Contribution | Fix |
|---|---|---|---|
| Thermal throttling | High | 30-70% | Heatsink, MMAL migration |
| 2.4 GHz contention (cameras 0/5 at baseline distance from middle AP) | High | 30-50% | 5 GHz adapter on cameras 0/5 |
| Power bank brown-out | Ruled out | 0% | None |
| FOV complexity (120° vs 90°) | Low | <10% | Per-camera bitrate (optional) |

**Why thermal matters as much as network:** when CPU caps from thermal throttle, x264enc misses encoder deadlines → dropped frames at sender → receiver sees missing data → blocky/mosaic indistinguishable from network packet loss.

### Per-camera impact
- Camera 0 (`BASELINE_NEAR`): 120° FOV, near baseline
- Camera 5 (`BASELINE_FAR`): 120° FOV, far baseline
- Cameras 1-4: 90° FOV, near net/sides
- Wi-Fi AP: TP-Link Archer AX12 (dual-band), middle/left of court, between cameras 0/5

All Pis likely thermal-throttle similarly, but cameras 0/5 add network contention on top → more frequent artifacts. Observed: 2-5 events/min, <1s-3s duration, mostly cameras 0/5.

## Our next steps

### 1. Heatsink on all 6 Pis (highest priority)
- [x] $2-3 self-adhesive SoC heatsink × 6 = ~$15-20 total. ~5 min per Pi. Predicted: 80.1°C → ~55-60°C under load.

### 2. Court validation of optionA
- [ ] Deploy + run on-court. Check central node for blocky/mosaic reduction. Run in parallel with heatsink install for cleaner A/B.

### 3. 5 GHz USB adapter for cameras 0/5 (~1-2 days)
- [ ] TP-Link Archer T2U Nano (~$15, RTL8821AU, ~200 mA peak). Disable onboard `wlan0` (`dtoverlay=disable-wifi`). Update `wpa_supplicant.conf` for 5 GHz SSID. AP supports 5 GHz (Archer AX12 dual-band). Predicted: addresses 30-50% of remaining artifacts on cameras 0/5.

### 4. MMAL H.264 encoder migration (~5 dev days)
- [ ] Rewrite `streaming.c` from `gst_parse_launch` to libcamera C++ API + libcamera_app's MMAL encoder backend. Keep `x264enc` as fallback behind runtime flag. Target: 30% CPU vs 222%. Eliminates thermal as a concern.

### 5. Conditional (only if 1-4 insufficient)
- **RTCP NACK + RTX** (~2-3 days): single-packet recovery only; can't recover 1-3s bursts.
- **WebRTC** (~7-10 days): adaptive bitrate; overkill for intermittent artifacts unless network is highly variable.

## Equipment used

- **Bench:** 1× Pi Zero 2 W, 1× macOS dev, `gst-launch-1.0` + `ffmpeg`, 2.4 GHz same SSID as prod.
- **Production (6 Pis):** Pi Zero 2 W each; Xiaomi 10000mAh 22.5W power banks (5V/3A); TP-Link Archer AX12 (dual-band); cameras 0/5 = 120° FOV, cameras 1-4 = 90° FOV.

## References

- [`cameras/test_bench/README.md`](../cameras/test_bench/README.md) — bench script + usage
- [`cameras/src/streaming/streaming.c`](../cameras/src/streaming/streaming.c) — production pipeline
- [raspberrypi/linux#3974](https://github.com/raspberrypi/linux/issues/3974) — v4l2h264enc Pi 4
- [raspberrypi/linux#5360](https://github.com/raspberrypi/linux/issues/5360) — v4l2h264enc Pi Zero 2 W
- [TP-Link Archer AX12](https://www.tp-link.com/en/home-networking/wifi-router/archer-ax12/) — dual-band Wi-Fi 6 router
