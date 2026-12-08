# Frame-Accurate Multi-Camera Synchronization

## Problem

Pi cameras stream independently. No shared reference clock is assumed between
their sensors and the central node, yet line-calling analysis must see the
tennis ball's position from all cameras at the **same real-world moment**
(within ~1 frame, ~17 ms at 60 fps).

## Approach: SEI-embedded capture timestamp (implemented)

The camera program (`cameras_cpp`) stamps every encoded frame with a realtime
capture timestamp **at the sensor** and carries it on the wire. The receiver
extracts that timestamp and retrieves synchronized frame groups keyed on it.

This supersedes the earlier plan of deriving wall-clock time from GStreamer
RTP/NTP timestamps (`do-timestamp`, `rtpjitterbuffer`, NTP sync). The capture
timestamp is stamped from `libcamera` sensor metadata at the moment of
exposure, which is more precise than network-side timing and needs no NTP.

### Producer side — cameras_cpp (done)

Per frame, `StreamSession` computes `capture_ns` (realtime wall-clock ns,
derived from the sensor's monotonic timestamp offset against
`CLOCK_REALTIME`) and:

- embeds it in a `user_data_unregistered` SEI NAL unit:
  - NAL header `0x06`, payload type `0x05`, size `0x18`
  - UUID `"GILATENNIS\0\0\0\0\0\1"` (16 bytes) + `capture_ns` (uint64, big-endian)
  - H.264 emulation-prevention applied (see `cameras_cpp/src/capture_timestamp.cpp`)
- sends it as a **standalone RTP packet sharing the frame's RTP timestamp**
  (90 kHz, derived from `capture_ns`)

### Receiver side — processing (implemented)

| Stage | Mechanism | File |
|-------|-----------|------|
| Extract | Buffer probe on `rtph264depay` src pad; scan each NAL for the SEI UUID; record `pts -> capture_ns` | `sei_timestamp.py` (`CaptureTimestampExtractor`) |
| Stamp | On decode, resolve `buffer.pts` → `capture_ns`; fall back to arrival time | `stream_receiver.py` (`Frame.capture_ns`) |
| Buffer | Per-camera deque, ~1 s window keyed on `capture_ns` | `synchronizer.py` (`FrameSynchronizer`) |
| Retrieve | `get_synchronized_frames()`: target = median of latest `capture_ns`; nearest frame within tolerance | `synchronizer.py` |
| Integrate | `StreamPipeline.tick()` uses synchronized groups for detection/record/display | `stream_pipeline.py` |

`Frame.capture_ns` is a realtime nanosecond timestamp shared by all cameras
(realtime timebase on every Pi), so cross-camera alignment is exact.

### Tolerances

- Window: 1.0 s of buffered frames per camera.
- `max_delta_ns`: frames farther than **50 ms** from the target moment are
  reported as `None` (offline placeholder is shown) — see
  `DEFAULT_MAX_DELTA_NS` in `synchronizer.py`.
- A sync-quality metric (`last_delta_ns`) is tracked on the synchronizer for a
  future overlay.

### Simulation mode

`VideoFileStreamReceiver` derives `capture_ns` from `CAP_PROP_POS_MSEC`
(frame position in the file), so synchronized retrieval works identically on
recorded sessions.

## Verification

- `processing/test_capture_timestamp.py` — end-to-end wire test: listens on the
  RTP port, parses the SEI, verifies monotonicity and that `capture_ns` agrees
  with the RTP timestamp and arrival wall-clock.
- `processing/test_sei_sync.py` — unit tests for SEI parsing (against a byte
  layout mirrored from `cameras_cpp`) and `FrameSynchronizer` selection.

## Risks & mitigations

| Risk | Mitigation |
|------|-----------|
| Decoder re-times the frame (pts mismatch) | `CaptureTimestampExtractor` falls back to the most recent SEI capture_ns |
| First frames before SPS/PPS/SEI | Fallback to arrival wall-clock time |
| Frame drops (one camera drops, others don't) | Per-camera window; cameras >50 ms off report None → placeholder |
| Variable network latency per camera | Timestamps are sensor-stamped, not arrival-based; per-camera buffering absorbs jitter |
| Camera NTP/realtime clock skew | Both `capture_ns` and arrival fallback use the same realtime clock, so cross-camera skew is bounded by Pi clock accuracy |

## Implementation order (as executed)

1. SEI parser + `CaptureTimestampExtractor` probe (`sei_timestamp.py`)
2. `Frame.capture_ns` stamping in the live receiver
3. `FrameSynchronizer` per-camera buffering + synchronized retrieval
4. Pipeline integration + simulation `capture_ns` from file PTS
5. Tests + verification

## Not covered here

- Recording sidecar `.timestamps.json` per camera (post-analysis use).
- Court-coordinate triangulation from synchronized groups (downstream analysis).