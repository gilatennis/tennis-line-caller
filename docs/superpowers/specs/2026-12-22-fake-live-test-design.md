# Fake live test: recorded takes streamed by fake Pis — design

Date: 2026-12-22. Branch: `feat/live-calling`.

## Why

Live calling (redesign Phase 3, `POST /api/live`) is built but has never run on a live stream.
Before the court test, the whole live path should be shown to work, and to give the right calls,
on takes we already trust. The court test is then left to prove only the real Pis and Wi-Fi.

## Goals

- Stream recorded takes as if they were the Pis, under real-world conditions, through the real
  live path: discovery, `play`, `CameraLink`, RTP receivers, grid sync, `ClockGuard`, decoding,
  the ball detector, the engine (`LiveSession` → `Replay`), call storage and the web app's Live
  calling tab.
- A strict, repeatable pass/fail: given the frames live calling actually searched, are its calls
  the calls the trusted pipeline makes?
- The Phase 0 number as a by-product: how many frames of one half the detector keeps up with at
  60 fps, and how many calls that costs.

## Non-goals

- Testing Pi hardware, the Pi encoder or Wi-Fi (the court test does that).
- Making the detector faster: the run measures the gap, it does not fix it.
- Camera moves within a take: the operator makes sure cameras don't move. Live calling does not
  handle moves and is not changed for them.
- Recording from the browser (Phase 2), both halves at once, 60 fps accuracy (no labelled 60 fps
  take exists).

## Anti-goals

- A test that passes while the live path is broken: everything between the fake Pis and the
  engine is the production code, run exactly as at the court. No test-only modes in live calling.
- Unreal streaming: the fake Pis send each file frame by frame at 60 fps, continuously, from
  start to end. No chunks, no pauses, no waiting for the app.

## Approaches (the user chose A)

- **A. Fake Pis on the network (chosen).** A script plays the Pi side: answers discovery and
  `play`/`stop`, streams pre-converted 60 fps H.264 over RTP with the capture-time SEI. Covers the
  whole live path except the Pi itself and Wi-Fi.
- B. Fake at the frame level (a `FileLink` in place of `CameraLink`). Simpler, but skips the
  receivers, grid sync, clock guard and discovery, the parts that have never run live.
- C. Real Pis stream a file (`cameras_cpp` file mode). Closest to the court, but needs C++ work
  and the Pis, and overlaps the court test.

Within A, the comparison first had a "search every frame" test mode. It was dropped: the frames
the detector could not keep up with waited in memory as decoded images (2.7 MB each, 180 a second
for one half), about 100 GB over a whole take, and it is not how live calling runs. Instead the
run records which frames it skipped, and the reference skips the same ones.

## Test material

- Takes: `2026-09-15/11-05-57` first, then `2026-09-15/11-18-43`. Both 30 fps, calibrated
  (`calibration/2026-09-15/`), labelled, with trusted detections in `analysis/detections.csv`.
  Whole takes (694 s and 426 s), one half per run: near = cams 0, 1, 2; far = cams 3, 4, 5.
- Conversion (the user's idea): each camera's mp4 → 60 fps by doubling every frame, encoded like
  the Pi: H.264 baseline, no B-frames, keyframe every 60 frames, 1280×720, about 5 Mbps. Done once
  with ffmpeg; output beside the take (e.g. `<take>/fake60/`, already git-ignored under
  `recordings/`). Live calling keeps every 2nd 60 fps slot, so the engine sees the take's own
  30 fps frames.

## The fake Pis (`linecaller/tools/fake_pis.py`)

- One process per half: `fake_pis.py <date>/<time> --half near|far`.
- Each fake Pi binds its own loopback address on the real control port (Linux routes all of
  127.0.0.0/8 to lo), e.g. cam 0 → `127.0.0.10:6000`. A test camera config, `cameras.fake.json`,
  lists those addresses as each camera's `ips` hint, with the real ids, positions and stream
  ports. Discovery already sends to every hint, so it needs no change.
- Answers `discover` / `discover sync` with a status reply `camera_status.py` accepts (as
  `FakePi` in `tests/test_camera_status.py`).
- On `play`: streams to the address that sent `play`, on the camera's stream port, as the Pi does:
  RTP H.264 (pt 106), each frame's capture-time SEI sent as its own access unit just before the
  frame (the Pi's packetization, `sei_alone=True` in `tests/test_record_loopback.py`). Reads the
  file frame by frame and sends at a steady 60 fps, start to end. On `stop` or at the end of the
  file: stops sending.
- All cameras of the half start together on the first `play`, from one shared start time `T0`
  (this machine's clock, so `ClockGuard` passes them): frame k is stamped
  `capture_ns = T0 + k · 1e9/60`.
- Writes `T0` and the half to `<take>/fake60/run.json`, so the check can map live frames back to
  take frames: 60 fps frame k = (slot capture time − T0) · 60 / 1e9, take frame = k // 2.

## App changes

- **Camera config override:** an environment variable (e.g. `LINEAPP_RIG_FILE`) replaces
  `cameras.json` in `Paths` when set. The test starts the app with
  `LINEAPP_RIG_FILE=cameras.fake.json`; nothing else changes.
- **Every live run saves what its engine saw**, in a folder per run (e.g.
  `app/server/live-runs/<run_id>/`):
  - `detections.csv` in the existing `schema` format (`kind = det`): the ball positions given to
    the engine, by live frame;
  - `frames.csv`, one row per live frame: frame number, the slot's capture time, `searched`
    (0 = skipped because the detector was behind), and which cameras had an image.

  Cheap, the same for real court runs (which become replayable), and no change to how live
  calling behaves.

## The check (`linecaller/tools/check_fake_live.py <take> <run_id>`)

One run per take and half, under real-world conditions. The check maps live frames to take frames
(via `T0`), then:

- **(a) Engine check — pass/fail.** `replay_take.py` on the run's saved `detections.csv` must give
  exactly the live run's calls: same events, frames, halves, calls and rejections (100%). Proves
  frame numbering, the engine and call storage.
- **(b) Against the reference — pass/fail.** The reference: the trusted `analysis/detections.csv`,
  limited to the half's cameras, with the same frames blanked as live skipped and the same cameras
  blanked where live had no image for them, replayed with `replay_take.py` (take's mode and
  calibration, no camera moves). Compared with the live calls by `compare_calls.py`'s matching and
  pass marks: ≥ 98% of reference events matched, ≤ 2% extra, ≥ 98% same call and rejection. A
  failure points at the live path itself: frame order or numbering, decoding, or the re-encode.
- **(c) Cost of keeping up — measured, not pass/fail.** The reference with skips against the full
  trusted calls (no skips): calls lost to the detector's speed. Plus: share of frames searched,
  camera images missing (expected 0 on loopback), median and p95 bounce-to-call delay, and the
  live calls scored against the labels (`eval/bounces.json`) next to the trusted calls' score.
  This is the Phase 0 result; it goes in `docs/roadmap.md` and `docs/speed-benchmark.md`.

If (b) fails: run detection on the converted 60 fps files (every 2nd frame) and build the
reference from that. If it then passes, the loss is the re-encode, not the pipeline.

Notes on the detector: live calling uses `BatchDetector` with the `torch` backend, the same
ultralytics model call as `offline_detect` (size 1280, conf 0.45, iou 0.45, full precision). The
only difference is three images per call instead of one, which can move a score in its last
decimals; a detection right at 0.45 may rarely flip. The 98% marks absorb that.

## How a run goes

1. Convert the take once (`<take>/fake60/`).
2. Quit `main.py` (only one program may hold the stream ports), start the app with the fake
   config.
3. Start `fake_pis.py <take> --half near`.
4. In the web app, Live calling tab: pick the half, press Start; watch calls arrive.
5. When the fakes reach the end of the file, press Stop.
6. `check_fake_live.py <take> <run_id>` prints (a), (b) pass/fail and the (c) figures.

## Where it runs

First everything on the GPU box over loopback. Later, optionally, `fake_pis.py` on the Mac over
the LAN (a fake config with the Mac's address instead of the loopback ones) to add a real network.

## Constraints

- Keep changes small (memory: keep it simple): reuse the loopback test's RTP/SEI code and
  `FakePi`'s reply instead of new frameworks.
- Tests: unit tests for the config override, the saved run files, the frame mapping and the
  reference blanking; one automated short loopback run (a few seconds, one camera) if it runs in
  under about 30 s, otherwise the full check stays a manual tool.

## Left to the builder

- Exact names of the env var, the run folder, file columns and CLI flags.
- The ffmpeg command, and whether conversion is its own script or part of `fake_pis.py`.
- How `fake_pis.py` shares the RTP/SEI code with `tests/test_record_loopback.py` (move it into
  `linecaller/live/` or copy it).
- The status reply fields the fakes send, as long as discovery marks them available.
