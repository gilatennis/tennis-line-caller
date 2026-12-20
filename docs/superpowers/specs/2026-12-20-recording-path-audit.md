# Audit 2026-12-20: the recording path, camera to MP4

Read-only audit of the path a frame takes when recording with `--sync-strategy grid`,
plus two measurements on the GPU box. Traced with codegraph; master @ ad0c31f.

```
Pi (cameras_cpp)                         central (linecaller/live)
libcamera request (6 buffers, AE on)     udpsrc → rtpjitterbuffer 400ms → rtph264depay ─probe→ SEI pts→capture_ns
 → capture_ns = SensorTimestamp+offset     → avdec_h264 → videoconvert BGR → appsink (max 2, drop)
 → SEI RTP pkt (same RTP ts)              → Frame(capture_ns) → frame_queue (5, drop oldest)
 → h264_v4l2m2m (GOP 30, 5 Mbps)          → consume thread → TimestampGridSynchronizer (slot 1/60 s, wm 400ms)
 → uvgRTP                                 → main tick (~30 Hz) → RecordingManager queue (600, drop oldest)
                                          → ONE writer thread: 6 × cv2.VideoWriter mp4v + sidecar csv
```

## What broke the 2026-12-06 take (confirmed from its own files)

`recordings/2026-12-06/08-46-05`: cams 2–5 MP4s unreadable (no moov), sidecars of cams 1–5
empty. The surviving cam 0 sidecar and file times give the sequence:

1. **The writer thread is too slow.** One thread encodes 6 × 720p `mp4v`. Measured on this
   machine with frames from that take: **32 groups/s** with nothing else running; the take
   reached ~25/s (686 groups written in ~27 s wall). Live needs 60.
2. **The queue silently drops frames.** The queue (600 groups) fills, and `_enqueue` drops the
   oldest group (`recorder.py:159-168`). Cam 0's sidecar has 0 "missing" rows but capture-time
   jumps of 50–400 ms at rows 395–411 (≈ 0.9 s of footage lost). So frame *i* stops being the
   same instant in every file, and the gap report shows 0%.
3. **The stop races the writer.** `stop_recording` joins the writer with `timeout=10.0`
   (`recorder.py:205`); the backlog takes longer, so `release()` runs on the main thread
   while the writer thread is still writing (cams 2–5 mtimes 32.46–33.01 s, still being
   written at release time). OpenCV releases the GIL, so `write` and `release` on the same
   `VideoWriter` run concurrently. The process died right after cam 1's `writer.release()`,
   before its sidecar `close()`.

Also: the take is ~17 s of recording, not the "11 s" in the roadmap (that was the frame count
after drops).

## Findings, by severity

**Recording (blocks the session)**
- R1: one writer thread for all cameras, too slow at 60 fps (`recorder.py:175-195`).
  Measured: one thread per camera → **125 groups/s** (12 cores). Fix: one writer thread
  and queue per camera (or remux H.264 without re-encoding, a bigger change that loses
  the black-frame alignment).
- R2: queue overflow drops groups silently and breaks alignment (`recorder.py:159-168`).
  Fix: never drop silently; if a drop is unavoidable, write a black frame + empty sidecar
  row so indices stay aligned, and count it in the summary.
- R3: `release()` can run while the writer is still writing (`recorder.py:204-212`).
  Fix: drain fully (no timeout, or report "still writing N groups") and release only after
  the thread exits; release from the writer thread itself.
- R4: Ctrl-C/SIGTERM handler calls `sys.exit(0)` immediately (`main.py:384-388`); a second
  Ctrl-C during the drain kills the stop. Fix: set QUIT and let `run()`'s `finally` stop
  cleanly; ignore repeats while draining.
- R5: sidecars buffered 64 KB (`recorder.py:71`), lost on any crash. Fix: flush every ~1 s.
- R6: `mp4v` MP4 is unreadable unless `release()` finishes. Optional: write MKV, or
  fragmented MP4, so a killed take keeps everything written so far.

**Timestamps (silent errors; verify in the live check)**
- T1: when the decoded frame's pts has no SEI entry, `capture_ns_for` returns the *latest*
  SEI seen (`sei_timestamp.py:125-134`), so the timestamp belongs to a different frame; with no
  SEI at all it falls back to arrival time (`stream_receiver.py:199`), ~400 ms off. Neither is
  counted. Fix: count fallbacks per camera and print them in the stop summary.
- T2: `h264_v4l2m2m` returns packets a frame or more late, so on the wire the SEI for frame n
  goes out before frame n−1's video (`stream_session.cpp:131-135`). RTP timestamps then go
  backwards; check that depay pts still match (T1's counter will show it). Fix if needed:
  send the SEI just before each encoded packet with the packet's pts.

**Camera**
- C1: auto exposure (`capture_device.cpp:102`); at 60 fps AE can pick up to ~16 ms → ball
  blur. Manual 1500 µs / gain 1 commented out; no config field.
- C2: only SIGINT handled (`main.cpp:151`); a systemd stop (SIGTERM) kills without
  `shutdown()`. Minor.
- C3: GOP 30 (0.5 s): one lost Wi-Fi packet corrupts up to 0.5 s of one camera (decoded
  frames still recorded, smeared). Watch for it in the live check.

**Checked and fine**
- `capture_ns` = sensor timestamp mapped to realtime (`capture_timestamp.cpp:41-59`);
  12 MHz modules request 2× fps and `FrameRateCheck` warns from sensor timestamps.
- Grid synchronizer: one frame per slot, consumed, black when missing, flush on stop.
- Folder layout and sidecar format match what `process_take` reads.

## Suggested fix order

R1 + R2 + R3 together (recorder rewrite of the writer, with tests) → R4, R5 → T1 counters in
the stop summary (also fps achieved and gap % per camera, saved to the session folder) →
30 s live check → C1 exposure.

## Status (2026-12-20, branch `feat/raw-recording`)

Done by replacing the re-encoding recorder instead of fixing it (plan:
`docs/superpowers/plans/2026-12-20-raw-stream-recording.md`):

- R1, R2, R3, R6: gone. Each receiver saves the received H.264 as-is (no decode, no encode, no
  queue that drops), and `align_take` writes the aligned MP4s after stop.
- R4: the signal handler only asks the run loop to quit; the take is closed in `_shutdown`.
- R5: raw file and sidecar are flushed every 60 frames.
- T1: recording uses an exact pts lookup (`capture_ns_exact`); a miss is an empty row, counted
  and shown in the stop summary and `recording_summary.json`.
- T2: the Pi sends each SEI with its own encoded packet (`PendingTimestamps`); needs a deploy.
- Still open: C1 (manual exposure), C2 (SIGTERM in `cameras_cpp`), C3 (GOP 30), the 30 s live check.

