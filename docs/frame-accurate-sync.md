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

The timestamp comes from `libcamera` sensor metadata at the moment of exposure,
which is more precise than network-side timing. It is written with the Pi's own
clock, so the Pis' clocks must agree: they follow the central machine's SNTP
server (`linecaller/live/ntp_server.py`, port 4123). How closely they agree has
not been measured yet (flash test, `docs/roadmap.md`).

### Producer side — cameras_cpp (done)

Per frame, `StreamSession` computes `capture_ns` (realtime wall-clock ns,
derived from the sensor's monotonic timestamp offset against
`CLOCK_REALTIME`) and:

- embeds it in a `user_data_unregistered` SEI NAL unit:
  - NAL header `0x06`, payload type `0x05`, size `0x18`
  - UUID `"GILATENNIS\0\0\0\0\0\1"` (16 bytes) + `capture_ns` (uint64, big-endian)
  - H.264 emulation-prevention applied (see `cameras_cpp/src/capture_timestamp.cpp`)
- sends it as a **standalone RTP packet just before its own encoded frame, sharing
  the frame's RTP timestamp** (`PendingTimestamps` matches the two by pts)

### Receiver side — processing (implemented)

| Stage | Mechanism | File |
|-------|-----------|------|
| Extract | Buffer probe on `rtph264depay` src pad; scan each NAL for the SEI UUID; record `pts -> capture_ns` | `sei_timestamp.py` (`CaptureTimestampExtractor`) |
| Stamp | On decode, `buffer.pts` → `capture_ns`; falls back to the camera's last SEI value, then to arrival time | `stream_receiver.py` (`Frame.capture_ns`) |
| Record | Exact pts match only; no match leaves the value empty, never a guess | `raw_recorder.py` |
| Group | A sync strategy turns the frames into groups, one frame per camera | `synchronizer.py` |

Alignment between cameras is as good as the agreement between the Pi clocks. The
cameras also free-run: two frames in the same slot can be up to one slot apart.

### Sync strategies

| Strategy | What it does | Used by |
|---|---|---|
| `grid` | Fixed 1/60 s slots over capture time | Live calling; `main.py --sync-strategy grid` |
| `median` | Nearest frame to the median capture time, within 50 ms | `main.py --sync-strategy median` |
| `eager` | Latest frame of each camera, no sync | `main.py` default (live view only) |

**Grid** (`TimestampGridSynchronizer`): each camera gives a slot the frame nearest its
midpoint, at most half a slot away. A frame is used once. A camera with no frame for a
slot reports `None`. A slot is finalized 400 ms after it starts (the jitter buffer's
latency), so late packets still count.

**Clock guard** (`ClockGuard` in `app/server/lineapp/camera_link.py`, live calling only):
a camera whose Pi reports its clock unsynced or more than 5 ms off, and any frame more than
2 s from this machine's clock, stay out of the grid, and the app names the camera. The Pis are
asked every 5 s. The 5 ms limit has not been tried on the real Pis yet. Without it, one Pi with an old clock would make the grid build a huge run of empty slots.

**Recording** does not use these strategies: it saves the raw streams, and
`linecaller/tools/align_take.py` places the frames on a 1/60 s grid afterwards.

### Simulation mode

`VideoFileStreamReceiver` derives `capture_ns` from `CAP_PROP_POS_MSEC`
(frame position in the file), so synchronized retrieval works identically on
recorded sessions.

## Verification

- `tests/test_capture_timestamp.py` — end-to-end wire test: listens on the
  RTP port, parses the SEI, verifies monotonicity and that `capture_ns` agrees
  with the RTP timestamp and arrival wall-clock.
- `tests/test_sei_sync.py` — unit tests for SEI parsing (against a byte
  layout mirrored from `cameras_cpp`) and `FrameSynchronizer` selection.

## Risks & mitigations

| Risk | Mitigation |
|------|-----------|
| Decoder re-times the frame (pts mismatch) | Live: the camera's most recent SEI value. Recording: left empty |
| First frames before SPS/PPS/SEI | Live: arrival time |
| Frame drops on one camera | That camera's slot is `None`; the others are unaffected |
| Variable network latency per camera | Timestamps come from the sensor, not arrival; the 400 ms wait absorbs jitter |
| Pi clock skew | Pis follow the central SNTP server; the clock guard leaves out a camera whose Pi reports more than 5 ms. An error chrony does not see is not detected |

## Not covered here

- Court-coordinate triangulation from synchronized groups (roadmap Phase 3).
