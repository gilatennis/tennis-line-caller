# Camera Encoder Benchmark

Minimal bench for the tennis line-caller Pi cameras — encoder A/B pick between
software (`x264enc`) and hardware (`v4l2h264enc`) H.264 encoding for the 720p90
camera stream over 2.4 GHz Wi-Fi.

Findings + decision rationale: [`../../docs/history/encoder-ab-benchmark.md`](../../docs/history/encoder-ab-benchmark.md) (legacy C app; `cameras_cpp` now uses the hardware encoder through FFmpeg `h264_v4l2m2m`).

## Key finding: `v4l2h264enc` is broken on this Pi

`v4l2h264enc` fails immediately on Pi Zero 2 W with:

```
bcm2835-codec: bcm2835_codec_start_streaming: Failed enabling i/p port, ret -3
```

Reproduced on:
- kernel `6.12.47+rpt-rpi-v8`
- firmware Aug 2025
- `dtoverlay=vc4-kms-v3d` (also fails after disabling)
- Multiple pipeline variants (with/without `v4l2convert`, with/without `extra-controls`, with/without `output-io-mode=2`)
- All resolutions (640×480@30fps through 1280×720@90fps)

The HW encoder chip (`bcm2835-codec`) itself works via libcamera/MMAL
(`rpicam-vid` succeeds, ~30% CPU). The v4l2 M2M kernel layer is broken.
HW H.264 encoding via gstreamer's `v4l2h264enc` element is **not viable** on
this hardware/OS combo.

Related upstream issues:
- [raspberrypi/linux#3974](https://github.com/raspberrypi/linux/issues/3974) — Pi 4, unresolved
- [raspberrypi/linux#5360](https://github.com/raspberrypi/linux/issues/5360) — Pi Zero 2 W, open

Future HW encoder work must use libcamera's native MMAL encoder API
(C++ rewrite of `cameras/src/streaming/streaming.c`), not gstreamer's
`v4l2h264enc` element.

## What's here

- `quick_pick.sh` — x264 baseline vs optionA A/B bench. Network path
  (Pi encodes → UDP → dev machine decodes). Measures CPU% + temp. PSNR
  optional if `ref.yuv` is present.

## What `quick_pick.sh` does

For each config (baseline, optionA):
1. Pi encodes `DUR` seconds of camera stream → UDP → dev machine
2. Dev decodes + captures raw YUV
3. Pi CPU + temp sampled at 1Hz
4. Optional: ffmpeg PSNR compare vs `ref.yuv`

| Config | bitrate | intra-refresh | config-interval |
|---|---|---|---|
| baseline | 6000 kbps | (off) | 1 |
| optionA | 2500 kbps | true | 10 |

## How to run

Prereqs: SSH access to Pi, dev machine has `gst-launch-1.0` + `ffmpeg`.

```bash
cd cameras/test_bench
./quick_pick.sh
```

Wall time: ~2-3 min per config (~5 min total).

## Outputs (all gitignored)

- `decoded_baseline.yuv`, `decoded_optionA.yuv` — decoded raw YUV streams
- `psnr_baseline.log`, `psnr_optionA.log` — per-frame PSNR (only if `ref.yuv` present)
- `metrics_baseline.csv`, `metrics_optionA.csv` — CPU% + temp, 1Hz
- `encode_*.err`, `decode_*.stderr`, `ffmpeg_psnr_*.err` — diagnostic logs

To enable PSNR: drop a valid `ref.yuv` (raw NV12, 1280×720) into this
directory. Script auto-detects and runs ffmpeg PSNR.

## Findings history

| Date | Finding |
|---|---|
| 2026-08-10 | Bench run: x264 baseline 222% CPU / 61°C; v4l2h264enc broken (driver failure) |
| 2026-08-10 | Verified `intra-refresh=true`, `bitrate`, `config-interval` all supported on x264enc |
| 2026-08-11 | Option A applied to `streaming.c` (artifact fix per doc lines 195-198): bitrate 6000→2500, intra-refresh=true, config-interval 1→10 |
| 2026-08-11 | HW encoder baseline (rpicam-vid): ~30% CPU / 52°C — confirms 7.5× CPU win available via MMAL migration (future work) |

## Notes

- Bench was originally planned to A/B test `x264enc` vs `v4l2h264enc`. The latter
  is broken on this hardware (see above), so the bench pivoted to A/B test
  baseline vs option-A x264 params.
- Option A's changes do **not** significantly reduce CPU on Pi Zero 2 W
  (~5% delta, within noise). They address the doc's *original* artifact
  problem (blocky/mosaic on packet loss), not the CPU bottleneck.
- The CPU bottleneck requires the future MMAL H.264 encoder migration
  (separate effort, ~5 dev days).