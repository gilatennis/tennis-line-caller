# Roadmap — From Detection to Line Calls

Last updated: 2026-12-22 (rev 9: fake live test passes on all 4 halves; live detector fp16 + GPU graph keeps up at ~97% of frames; 2-of-3 rally rule for one half; rev 8: raw recording merged and live-checked; web redesign phases; live calling built on `feat/live-calling` with a Pi clock guard; rev 7: recording saves the cameras' H.264 directly, branch `feat/raw-recording`; rev 6: Live screen with camera tiles, sound clips, `linecaller` package, audit quick wins; rev 5: operator app Part 2 done; rev 4: cut to status and plan; history is in git and `docs/history/`).

This is the only doc that says what is done and what is next. How to run the
line-calling pipeline: `docs/line-calling.md`.

## Goals

1. **Track the ball across cameras reliably** — one ball identity across all 6 views.
2. **Estimate the ball's 3D position** (court coords, see `camera-positions.md`:
   X = sideline-to-sideline, Y = up, Z = baseline-to-baseline).
3. **≥ 70% line-call accuracy (in/out)** — measured on labelled bounces (`eval/bounces.json`).

## Where We Are

| Capability | Status | Gap to goals |
|---|---|---|
| Camera app `cameras_cpp` (libcamera + uvgRTP) | ✅ 1280×720 @ **60fps**, 5 Mbps | 90fps impossible on the Pi Zero 2 W encoder |
| Gain/exposure runtime control | ⚠️ Legacy C app only | **Missing in `cameras_cpp`** — regression |
| Sensor capture timestamps (`capture_ns` in SEI) + central SNTP | ✅ | Clock-offset accuracy between Pis not yet measured |
| Synchronizer (eager / median / timestamp-grid) | ✅ | — |
| Synchronized recording (frame N = same instant in all files) | ✅ | Rebuilt 2026-12-20, merged 2026-12-21: each camera's H.264 saved as received + exact `capture_ns`; `align_take` makes the aligned 60fps videos after stop. Live check passed with all 6 Pis (take `2026-12-21/17-00-34`). Recording still runs from `main.py`, not the app |
| YOLO26s v2 detector | ✅ P 0.915 / R 0.832, 20ms @1280 | Nearside-only training data |
| Per-camera Kalman tracker (2D, pixels) | ✅ tested (`tests/test_ball_tracker.py`; a dead track was reported one extra tick, fixed 2026-12-10) | No cross-camera identity, no 3D |
| Recordings | ✅ 11 sessions | Only 2026-09-15 is synchronized and calibrated (7 takes; the 3 long ones are 30fps). No usable 60fps take yet (all < 25 s) |
| v3 dataset | 🟡 29,607 frames extracted, unlabeled | Needs sampling + labeling |
| Camera calibration (intrinsics/extrinsics) | ❌ | **Blocks 3D entirely** |
| Court calibration (2D: homography + lens terms, 09-15) | ✅ all 6 cams < 2.4 px RMS (`calibration/2026-09-15/`) | Ground plane only; no K/R/t for 3D |
| Triangulation / 3D tracking | ❌ | Goals 1 + 2 |
| Bounce detection, in/out decision | ✅ 2D pipeline on 09-15, one command (`process_take.py`): per-camera bounces → court → IN/OUT, with `suspect_hit` / `air_ball` rejection | Untuned test take 11-18-43: 96% of announced bounces real, 95–99% correct calls. Only 7 close calls (< 30 cm) labelled; single-camera events weakest (84%) |
| Replay mode (causal calls, as if live) | ✅ `replay_take.py`: matches offline on 803/803 events, ~1.1 s delay | Detector 0.33× real time; delay above the 1 s target |
| Evaluation harness / ground truth | ✅ | 634 labels over 3 takes (`eval/bounces.json`), review page over Tailscale, scorer + `eval/report.md`. Needs ≥ 50 close calls |
| Operator app (Part 2) | ✅ `app/`: FastAPI + React SPA over Tailscale, three tabs: **Live** (camera tiles, court map with camera markers, calls list, Start/Stop), **Calibrate**, **History**. Calls are announced by browser speech or by local sound clips (Speech/Clips switch in the top bar). Same calls as `replay_take.py` (342/342 on 11-05-57); call transport delay about 1 ms on the same host | Replays recorded takes only; no serve rule, no match/practice (Part 3) |
| Live calling in the app (one half) | 🟡 branch `feat/live-calling` (validated end to end with the **fake live test** on all 4 halves of 09-15, 2026-12-22; results below): Live calling tab, `POST /api/live`, near or far half on that half's calibrated cameras (camera link: time server, play, receivers, grid sync); ending a run stops the cameras | **Not yet run on the real Pis.** Detector (fp16 + GPU graph, one call per half) runs 29 sets/s against 30 needed, so ~3% of frames are skipped. A camera whose Pi clock is > 2 s off is left out and named on the Live calling tab (2026-12-22). Unsure calls are not shown: the engine has no confidence yet. Never runs together with recording |


**Now: web app redesign** (agreed 2026-12-21; mockup canvas
https://claude.ai/artifact/KBMdvnSybGbnMxS7sV14ch). Four phases:

| Phase | What | Status |
|---|---|---|
| 0 | Speed test: detector on one half's 3 cameras at 60 fps (gate for live calling) | ✅ measured on the fake live test 2026-12-22: 29 sets/s, 96–98% of frames searched |
| 1 | New screens on today's APIs: Cameras, Takes, Calibrate tabs, Last call panel | ✅ merged 2026-12-21 |
| 2 | Record from the browser (replaces `main.py` recording) | Not started |
| 3 | Live calling on one half (near or far) | 🟡 built on `feat/live-calling`, passes the fake live test on all 4 halves; not merged, never run on the real Pis |

Decisions: live calling covers one half only (compute is limited); live calling and recording never
run together; unsure calls are left out until the engine has a confidence; a half (3 cameras)
confirms a rally on 2 of its 3 cameras (2026-12-22).

**Fake live test (2026-12-22, design `docs/superpowers/specs/2026-12-22-fake-live-test-design.md`,
how to run: `line-calling.md` §7).** Fake Pis stream a recorded take (converted to 60 fps) frame by
frame over loopback RTP; the app calls it live exactly as at the court; `check_fake_live` compares.
Final runs (fp16 + GPU graph, 2-of-3 rule, runs 7–10 in `app/server/live-runs/`):

| Half | (a) engine | (b) vs reference | Frames searched | Calls lost to skips | Delay median / p95 | Labelled calls right (live / trusted) |
|---|---|---|---|---|---|---|
| 11-05-57 near | PASS | PASS 160/160 | 96.4% | 15 of 169 | 1.16 / 1.75 s | 99.1% / 99.1% |
| 11-05-57 far | PASS | PASS 148/148 | 97.7% | 5 of 156 | 1.19 / 1.85 s | 98.1% / 99.1% |
| 11-18-43 near | PASS | PASS 91/91 | 97.5% | 4 of 99 | 1.17 / 1.94 s | 98.3% / 98.5% |
| 11-18-43 far | PASS | PASS 102/102 | 97.6% | 4 of 101 | 1.16 / 1.89 s | 98.5% / 100% |

What the test found and fixed on the way: (1) the SEI timestamp parser was pure Python (2.1 ms per
frame), so with 3 cameras the receivers fell behind until the clock guard dropped everything;
rewritten (0.007 ms); (2) live used the slowest detector setting (fp32, one image per call,
19 sets/s, 65% of frames searched); now fp16 + GPU graph (`live_ball_finder`), 29 sets/s;
(3) keyframe bursts overflowed the default UDP socket buffer; now 4 MB per camera socket;
(4) 3-of-3 rally confirmation let one weak camera hold calls up to 18 s or drop whole rallies;
now 2 of 3 (+32 labelled bounces called over the 4 halves, no false calls, max delay 3 s).

Still open from the test: ~1,000–1,350 camera images missing per 12-minute run (down from ~2,100
before the buffer fix; mostly the first ~0.4 s of each stream, rest not chased); the last ~3% of
frames skipped cost 4–15 calls per half (small further speed-up would close it); the (c) share of
frames searched also counts frames after the fakes stop (minor reporting bug).

**Next session (pick up here):** 1. final whole-branch review of `feat/live-calling` (SDD ledger
`.superpowers/sdd/2026-12-22-fake-live-test/progress.md` lists the deferred minor findings), then
merge; 2. Phase 0 on the real Pis: live calling one half at the court (or the Pis streaming at home)
and compare with the fake runs; 3. optional: run `fake_pis` on the Mac to add a real LAN hop;
4. Phase 2, record from the browser.

**After that:** operator app Part 3 — the serve rule and Match/Practice modes
(`docs/superpowers/specs/2026-12-09-operator-app-design.md` §6 and §6b; no plan yet, check it on
recorded serves in the 09-15 takes) → Part 4 speed (Phase 6) → retire `main.py` (Open work). The
code-quality refactors (Open work) can be slotted in between, one at a time, when the user asks.

### Recordings inventory

| Session | Takes | Size | Sync | Notes |
|---|---|---|---|---|
| 2026-02-12, 02-21, 02-22, 02-23 | — | small | ❌ | Early tests |
| 2026-05-19, 05-26 | — | 2.8 GB | ❌ | v2/v3 training source (legacy C app, 90fps). 05-19 14-57-54: 6 cams, 8.2 min, uncalibrated |
| 2026-08-10, 09-08 | 1 / 5 | 220 MB | ❌ | `cameras_cpp` bring-up |
| 2026-09-09 | 5 | 2.7 GB | ❌ | Frame counts differ per camera (pre grid-recording); some takes net cams only |
| **2026-09-15** | **7** | **2.6 GB** | **✅** | Equal frame counts across all 6 cams. 10-58-29, 11-05-57, 11-18-43 are **30fps** and labelled; 07-06-25, 07-57-27 are 60fps clips with no ball in play |
| 2026-12-06 | 1 | small | ❌ | Broken: ~17 s take, only cams 0–1 readable (old re-encoding recorder too slow: ~25 of 60 groups/s, silent drops). See `docs/superpowers/specs/2026-12-20-recording-path-audit.md` |


## Frame rate: the system targets 60 fps

Decided 2026-12-08. This is the single source of truth; other docs point here.

- **All new recordings and the live system run at 60 fps** (1280×720, `cameras_cpp`,
  `--sync-strategy grid`). The OV9281 sensor can do 90 fps, but the Pi Zero 2 W
  encoder cannot stream it, and 60 → 90 fps gains less precision (0.5 → 0.33 m of
  ball travel per frame at 30 m/s) than it costs in detector work (1.5×).
- **The pipeline does not assume a frame rate.** `linecaller/core/timebase.py` reads the
  take's fps from its videos and converts every frame-based setting (tuned at 30 fps)
  to that rate. At 30 fps the conversion is exact: outputs are byte-identical to
  before. Every stage (`process_take.py`, detection → rallies → calls → review →
  scoring → demo) follows the take's fps.
- **Accuracy at 60 fps is not yet measured.** The 95–99% figures come from 30 fps
  takes. The first 60 fps session must include one labelled test take (with many
  close bounces) before any 60 fps number is quoted. `process_take.py` prints a note
  on every non-30 fps take until then.
- **Existing 30 fps data (2026-09-15) stays the development set.** All end-to-end work
  continues on it; see "Next: end to end on the 30 fps data" below.
- **Partial rigs are supported.** Cams 2 and 3 have 12 MHz sensor modules and delivered
  30 fps until `sensor_clock_mhz` (2026-12-18) fixed it; the live check confirms. A 60 fps session
  can run with only the working cameras, e.g. 3 cameras on one half: the pipeline
  calls that half and reports the uncovered half as not called. With only one camera
  on a half, every event there is single-camera (lower precision: 84% vs 99% for
  multi-camera on 09-15). Leave a slow camera out of the recording rather than mixing
  rates: a take whose videos have different frame rates is refused.
- 90 fps footage (2026-05-19, uncalibrated) is only useful for an offline experiment:
  subsample 90 → 45 → 30 fps and measure how much bounce precision each step buys.

## Next: end to end on the 30 fps data

Goal: the full chain (videos in → calls a person can watch, emitted as the video
plays) working on 2026-09-15, so a 60 fps session can be dropped in and run the same
day. Offline batch processing already works (`process_take.py`: detect → rallies →
calls → demo video, 95–99% on the labelled takes).

1. ~~Results view~~: deferred by the user on 2026-12-08, not needed for end to end.
2. ✅ **Replay mode: calls as the video plays** (done 2026-12-09,
   `linecaller/tools/replay_take.py`, guide in `line-calling.md` §6). Reads the take frame
   by frame and announces each call after a fixed delay, with no look-ahead. On the three
   labelled takes:
   - 803 of 803 offline events reproduced, with the same IN/OUT on all of them;
   - 2 extra events (0.2%) and 2 rejection differences;
   - scores identical to offline (precision 95%, call accuracy 99%).

   Delay from bounce to call: median 1.1 s, p95 1.3 s mid-rally (target ≤ 1 s); rally
   start events median 1.9 s, while they wait for confirmation. The ±0.5 s parked-ball
   window is most of the delay, a tuning question for the 60 fps session. The live
   detector source runs at 0.33× real time. Replay now runs inside the operator app (Part 2);
   live streams come with "Live capture in the operator app" (Open work).
3. ✅ **Speed benchmark** (done 2026-12-18, `docs/speed-benchmark.md`). Crops are fast
   enough (63–75 sets/s with a GPU-graph detector) but lose a third to half of the calls:
   cameras without a track are found too late. Full frames keep every detection at
   21 sets/s. No setting passes; next options are in the write-up.
4. **Small fixes, folded into the steps that touch them:** store fps in `calls.csv`;
   skip (not crash on) mixed-fps takes in the scorer and review page; review cache keyed
   by window size; `clean_rallies.py` CLI reads fps from the videos (done 2026-12-10). (`tools/timeline.py`
   and `tools/find_bounces.py` were deleted on 2026-12-10 instead of converted.)

Not on this list, because it needs the 60 fps session: accuracy at 60 fps, ≥ 50 close
calls, and retuning `suspect_hit` (every labelled take has now been looked at, so a
fair test needs a new take). Before that session: deploy the camera app and run the 30 s
live recording check (below), measure sync with the flash test, and calibrate the court
(`calibrate_court.py`). Readiness audit: `docs/superpowers/specs/2026-12-20-session-readiness-audit.md`.


## Open work (after "Next")

**Capture and sync** (Phase 2 leftovers)
- **Recording design (2026-12-20, plan `docs/superpowers/plans/2026-12-20-raw-stream-recording.md`):**
  each receiver saves the camera's H.264 untouched to `<take>/raw/camera_{id}_{pos}.h264` with a
  `capture_ns` row per frame (exact match, no fallback); on stop, `main.py` runs
  `python -m linecaller.tools.align_take <take>` in the background, which writes the aligned
  `camera_*.mp4` + sidecars and `recording_summary.json`. The Pi now sends each timestamp SEI with
  its own encoded frame (`PendingTimestamps`). Ctrl-C closes a take cleanly.
- **Live check, step by step** (passed 2026-12-21, kept as the procedure for a new machine):
  1. Merge or check out `feat/raw-recording` on the machine that records (Mac: `pip install av`).
  2. `pytest tests/test_record_loopback.py -v` must pass there (GStreamer check, no Pis).
  3. Deploy the camera app: `./scripts/deploy_cameras_cpp.sh` (first build of `stream_session.cpp`
     with the SEI change; it could not be compiled off-Pi).
  4. Record ~30 s with all 6 Pis (`c` to start/stop). Pass, per camera in
     `recording_summary.json`: every `camera_*.mp4` opens, `achieved_fps` ≥ 57, `gap_pct` < 10%,
     `missing_capture_ns` = 0.
- **Not yet done:** manual exposure/gain in `cameras_cpp` (below); no tool yet for the flash test.
- **Branch state:** `feat/raw-recording` merged to master 2026-12-21. Deferred minors: a camera that
  never sends a keyframe is missing from `recording_summary.json`; `pending_` not cleared on play;
  record queue unbounded.
- **Live check passed (2026-12-21, GPU box, take `2026-12-21/17-00-34`):** 6/6 Pis, 30 s,
  `missing_capture_ns` = 0, `achieved_fps` 59.4–60.0, `gap_pct` ≤ 1%, all mp4s open (1790 frames).
  Alignment took ~50 s. First attempt failed: Pis kept months-old clocks because
  `tennis-set-time-source` did nothing when the source was unchanged and chrony had backed off
  (fixed: it now runs `chronyc burst`). Pi clocks still are not checked before recording (live calling now leaves out a camera whose clock is > 2 s off).
- **Measure sync accuracy:** film one shared flash (LED, phone screen, clap board) with all
  6 cameras and compare `capture_ns` of the first frame showing it. Target ≤ 2 ms between Pis.
- **Restore gain/exposure in `cameras_cpp`** (only the legacy C app has it). Lighting changes
  between sessions; target values: 1500 µs exposure, gain 1 (`docs/camera-settings.md`).

**Live capture in the operator app, then retire `main.py`** (added 2026-12-10)
- The app judges recorded takes; recording still needs the old live program
  (`linecaller/live/main.py`): stream receiving, frame sync, the recorder, the Pis' SNTP server.
- Move those into the app: a **Record** button, live camera tiles from the streams, and calls
  on the live streams instead of files.
- Then delete what the app already replaces: `main.py`, `display_manager.py` (pygame window),
  `command_handler.py` and `app_state.py` (keyboard commands), `simulation.py` (replay mode
  does this), and the separate status page.
- Gain/exposure keys were removed from `main.py` as dead code on 2026-12-10 (cameras_cpp has no
  `gain=`/`exposure=` commands); add them to the app if runtime tuning is needed.

**Code quality** (audit 2026-12-10: `docs/superpowers/specs/2026-12-10-codebase-audit.md`)
- Done 2026-12-22: stale gain/exposure comments, `clean_rallies` resolves its path, unused imports, `TakeNotFound` uses `str(exc)`.
- Done 2026-12-10: tracker fix, dead code and superseded tools deleted, `TUNED_FPS` defaults,
  schema column docs, FastAPI exception handlers, sorted imports, `ruff format` (Python 4 spaces,
  line length 120; JS/TS 2 spaces in `.editorconfig`).
- Structural, one at a time: one helper for take file paths (`camera_{id}_{position}.mp4` lookup
  is copied ~10×); name the remaining frame-window numbers in one place (shared by batch and
  replay); replay stops using private internals of `bounce_2d` and `MotionFilter`; an event
  dataclass for `judge_event`; one label matcher and one `calls_mode` (eval and review page
  disagree today); FastAPI response models and shared dependencies; React: WebSocket feed hook out
  of `App.tsx`, one data-fetching hook, shared calls panel for Live and History.
- Wait: `live/` clean-up (goes away when `main.py` is retired); split `Calibrate.tsx`.

**Operator tools** (connectivity plan phases 3–4; phases 0–2 done, see `docs/pi-setup.md`)
- Pre-record check, and restart / reboot / preview actions on the status page (previews as
  ~640 px MJPEG re-served by the central machine). Needs discovery to keep polling while streaming.
- Status on each Pi's ACT LED, plus an "identify" action that blinks one Pi.
- Deploy healing: wifi watchdog on the Pis. Not yet tested: moving the Pis between the home and
  court networks.

**Phase 1 — Camera calibration for 3D** (court homographies exist; no K/R/t yet)
- Intrinsics per camera (checkerboard/ChArUco). The 135° lenses (cams 0 and 5) need the
  fisheye model. Target RMS < 0.5 px at 1280×720.
- Extrinsics: court-line intersections (3D coords in `camera-positions.md`) → `cv2.solvePnP`,
  ≥ 6 well-spread points per view; reprojection error < 2 px. Recalibrate every session.
- Stopgap in use: `linecaller/core/camera_pose.py` fits f and pose to each court homography
  (good enough to place crops; baseline cameras land 1.5–1.7 m off in depth). Still need the
  checkerboard calibration for 3D accuracy.

**Phase 3 — Multi-view 3D tracking** → Goals 1 and 2
- Interpolate each camera's 2D track to common times with `capture_ns` (cameras free-run:
  frames in a grid slot can be ±½ slot apart, ±8 ms at 60 fps ≈ ±25 cm at 30 m/s).
- Triangulate (undistort → DLT, RANSAC over camera subsets, drop reprojection > ~5 px), then a
  3D Kalman tracker in court coordinates with gravity. One 3D track projected into every view
  gives cross-camera identity and gates detections at handoffs.
- Exit: median 3D error < 10 cm on labelled frames; track continuous through handoffs on
  ≥ 90% of rallies. Then bounce contact points from fitted 3D arcs replace the 2D bounces.

**Phase 5 — Detector, driven by eval failures** (plan: `ball-detection-retraining-v3.md`)
- Quick win first: per-camera confidence (0.25 on cams 0 and 5, 0.45 elsewhere) and an unsharp
  mask before YOLO (sigma 3.0, strength 1.5) in `ball_detector.py`; evaluate on 500+ frames
  across sessions (`preprocessing-findings.md`).
- Then label 3–4k frames from the 29,607-frame v3 pool, chosen by eval failures (far court, net
  cams' far side, blur near bounces), including `cameras_cpp` 60 fps footage. The upload path to
  Label Studio needs restoring (`upload_to_labelstudio.py` was deleted).

**Phase 6 — Real-time** (after the replay mode and speed benchmark in "Next")
- Async detector worker (`async-detector-refactor.md`); tick is 16.7 ms at 60 fps.
- Replace single-ball-cam scheduling (`cpu-pre-filter-plan.md`) with ball-centred ROI crops
  batched across cameras: triangulation needs ≥ 2 cameras detecting at the same instant. Keep
  the CPU pre-filter for (re)acquisition. Live path uses `TimestampGridSynchronizer`.
- Benchmark result (`speed-benchmark.md`): crops alone miss too many moving balls (62–78%
  kept; pass mark 98%). A reduced-size full-frame search loses far balls (960 px: 72%) and is
  ruled out; searching each camera twice as often (one side, 3 cameras) only lifts crops from
  74.5% to 78%. The motion pre-filter as built was slower and no better.
- Cross-camera crop seeding (2026-12-19, `crops_seeded`, poses fitted to the court
  homographies): the best crop strategy so far but still fails, 88.3% moving-ball kept at
  39 sets/s, 84.1% at 57 sets/s, 77.8% at 66 (pass mark 98% at ≥ 60). Seeds land on the ball
  when they exist; the misses are likely frames no other camera has located and wrong-object
  tracks. (Moving-ball kept now drops recurring false-detection spots, so these figures run
  9–12 points above the older ones.)
- Miss split and crop cut-off (2026-12-19, branch `feat/miss-split`): in-crop misses are a
  confidence loss on crops; a 0.25 cut-off for crops gives **91.4% at 36 sets/s**, precision
  94.7%, 54 of 58 real calls (`sd_r1_c25`). **Paused as good enough for now.** Remaining
  misses are mostly tracking (wrong object, ball just outside the crop). Next routes, listed
  in `speed-benchmark.md` (last section): ball-motion track filter, seeder out-of-court fix,
  crop fine-tune, a 60 fps take with labelled bounces (none exists yet); else a faster GPU.

## Design notes

- **Report accuracy on all bounces and on close calls (< 30 cm from a line).** Most bounces land
  far from a line, so "always in" can score > 70% overall.
- **Multi-view tolerates the detector's recall.** Each half is seen by 3 cameras; with R = 0.83
  per camera and independent misses, P(≥ 2 of 3 detect) ≈ 0.92.
- **Offline first.** YOLO on every frame of 6 cameras at 60 fps is ≈ 7.2× slower than real time;
  fine offline. Real-time work comes after accuracy.

## Risks & Open Questions

| Risk | Mitigation |
|---|---|
| Live detector has ~3% headroom short (29 vs 30 sets/s) | Measured on the fake live test; skipped frames cost 4–15 calls per half. Next: overlap image prep with the GPU, or MIGraphX |
| Pi clock offset larger than expected | Flash test (Open work); if > 2ms, estimate per-camera offsets from triangulation residuals |
| 30fps recordings too coarse for bounces | Recorder rebuilt 2026-12-20 (raw H.264, live check passed 2026-12-21); pipeline follows the take's fps; first 60fps session must include a labelled test take |
| Two cameras (2, 3) could not reach 60fps | Fixed in software 2026-12-18 (`sensor_clock_mhz`); live check confirms; else record without them |
| Net-camera FOV inadequate (`camera-test-log.md`) | Verify every line is seen by ≥ 2 cameras before recording eval |
| Ball ~2px wide on 135° baseline cams at far end | Rely on nearer cameras; unsharp + per-camera conf; P2 head in v3 |
| Detector false positives (heads, shoes, lights) | RANSAC triangulation + 3D gating |
| Bounce between frames | Fitted 2D trajectories now; 3D arcs in Phase 3 |
| Wifi bandwidth for 6 × 5 Mbps | See `docs/history/wifi-bandwidth.md`; black-frame gaps are detectable via the grid synchronizer |
