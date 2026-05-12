# Frame-Accurate Multi-Camera Synchronization Plan

## Problem

Pi cameras stream independently. No shared wall-clock timestamp. `Frame.timestamp` is `Gst.CLOCK_TIME_NONE` (live) or `time.monotonic()` (simulated). `MultiStreamReceiver` grabs whatever frame is latest -- no cross-camera alignment.

## Goal

Retrieve frames from all cameras that correspond to the **same real-world moment**, within ~1 frame (~11ms at 90fps). Line-calling analysis then sees the tennis ball's position from all angles simultaneously.

## Approach: Gstreamer Pipeline Timestamps + PTS Alignment

### Phase 1 -- Producer side (Pi cameras)

| Step | What | How |
|------|------|-----|
| 1a | Sync Pi system clocks | NTP via `systemd-timesyncd` -- all Pis within ~1ms of each other |
| 1b | Embed capture time in Gstreamer RTP packets | Add `do-timestamp=true` on `appsrc` in the camera streaming pipeline. RTP header gets NTP timestamp. |
| 1c | (Optional fallback) Burn timestamp into frame | Use `clockoverlay time="%F %T"` or `textoverlay` in Gstreamer pipeline. Visually verifiable, but intrusive. |
| 1d | (Alternative) GPIO frame-counter | Wire a GPIO sync pulse to all Pis. Record frame index at each pulse rise in a sidecar file. Post-hoc alignment. |

### Phase 2 -- Pipe side (receiver)

| Step | What | How |
|------|------|-----|
| 2a | Extract timestamp from Gstreamer buffer | In `CameraStreamReceiver._on_new_sample`, read `buffer.pts` (running-time) and convert to wall-clock using pipeline's base time |
| 2b | Populate `Frame.timestamp` with wall-clock time | `Frame.timestamp` becomes `float` (Unix epoch seconds). Use `Gst.util_get_timestamp()` or `time.time()` with base-time offset |
| 2c | Add per-camera frame buffer to `MultiStreamReceiver` | `Dict[int, Deque[Frame]]` with ~1 second window (90 frames @ 90fps). Oldest frames evicted |
| 2d | Synchronized frame retrieval | New method: `get_synchronized_frames(target_time=None) -> Dict[int, Frame]`. For each camera, find frame whose timestamp is closest to `target_time`. Default `target_time`: median of latest frame timestamps across all cameras |

### Phase 3 -- Pipeline integration

| Step | What | How |
|------|------|-----|
| 3a | `StreamPipeline.tick()` calls synchronized retrieval | Replace `update_frames()` + `get_all_frames()` with `get_synchronized_frames()` |
| 3b | Fallback for missing frames | If a camera's frame is >50ms off the target time, mark it as `None` and show placeholder. Log warning. |
| 3c | State tracking | Add `synchronization_quality` metric (max time delta across cameras for current frame group). Display as overlay ("Sync: Δ 3ms") |

### Phase 4 -- Recording

| Step | What | How |
|------|------|-----|
| 4a | Embed wall-clock timestamp in recorded files | Add `creation-time` tag to mp4 muxer via `qtmux`. Or write sidecar `.timestamps.json` per camera with `(frame_idx, wall_clock_ts)` pairs |
| 4b | Preserve per-camera temporal offset | Record the NTP offset of each Pi at session start. Useful for post-analysis |

### Phase 5 -- Simulation mode (video file playback)

| Step | What | How |
|------|------|-----|
| 5a | Extract PTS from video file | `cv2.CAP_PROP_POS_MSEC` gives per-frame offset in ms from start. If `creation-time` tag exists, add offset to get wall-clock |
| 5b | Fallback: use file mtime as session start | If no `creation-time` tag, derive session start from file modification time or directory name (`13-06-41` -> 13:06:41 on `2026-02-23`) |
| 5c | Cross-camera PTS matching | Same `get_synchronized_frames()` logic works -- PTS offsets from each camera's start are comparable if recordings started simultaneously |

## Changed Files

| File | Changes |
|------|---------|
| `stream_receiver.py` -- `Frame` | Add `pts: float` (presentation timestamp in seconds from stream start) and `wall_clock: float` fields |
| `stream_receiver.py` -- `CameraStreamReceiver` | Extract `buffer.pts` in `_on_new_sample`, compute wall-clock from pipeline base time |
| `stream_receiver.py` -- `VideoFileStreamReceiver` | Set `pts` from `cap.get(CAP_PROP_POS_MSEC) / 1000.0` |
| `stream_receiver.py` -- `MultiStreamReceiver` | Add per-camera `deque[Frame]` buffers. Add `get_synchronized_frames(target_time: Optional[float])` |
| `stream_pipeline.py` | Update `tick()` to use synchronized retrieval |
| `display_manager.py` | Add sync quality overlay (optional UI polish) |
| `recorder.py` | Add sidecar `.timestamps.json` writing |
| Camera-side streaming script | Add NTP timestamps to Gstreamer pipeline |

## Risks

| Risk | Mitigation |
|------|-----------|
| NTP drift between Pis | Accept <1ms; within 1 frame at 90fps (11ms) |
| Variable network latency (different per camera) | Buffer ~1 second; use PTS from sender, not arrival time |
| Gstreamer `buffer.pts` is `CLOCK_TIME_NONE` if `appsrc` not configured for timestamps | Add `do-timestamp=true` to `appsrc` property on sender side |
| Frame drops (one camera drops, others don't) | `get_synchronized_frames()` returns `None` for cameras >50ms off; placeholder shown |
| OpenCV `CAP_PROP_POS_MSEC` imprecise for h264 | Accept ~5ms error; alternative: extract PTS via `ffprobe` frame-by-frame |

## Implementation Order (Recommended)

1. **Canonical**: `Frame` + `MultiStreamReceiver` buffer + `get_synchronized_frames()` with mock timestamps
2. **Live**: Camera-side pipeline timestamp embedding -> receiver extraction
3. **Simulation**: Video file PTS extraction + `creation-time` tag
4. **Recording**: Sidecar timestamp file
5. **UI**: Sync quality overlay

## Estimate

~3-4 days total. Core plumbing (steps 1 + 2): ~1 day. Camera-side changes depend on Pi access.
