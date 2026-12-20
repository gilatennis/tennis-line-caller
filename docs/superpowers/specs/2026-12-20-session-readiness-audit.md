# Audit 2026-12-20: is the code ready for the 60 fps session?

Read-only audit against `docs/roadmap.md` ("Next" + "Open work"). Test suite at audit time:
412 passed, 1 skipped (`pytest -q`, 1 m 50 s), master @ ad0c31f.

Verdict: the processing side (calibrate → process → label → score → replay) handles a new
60 fps session. The **capture side is the risk**: the only 60 fps grid recording on disk is
mostly broken, exposure is still automatic, and no offline check catches a camera that
silently dropped to 30 fps.

## Blockers before the session

| # | Finding | Evidence | Fix |
|---|---|---|---|
| B1 | The one 60 fps grid recording is broken: cams 2–5 MP4s have no moov atom (unreadable); `capture_ns.csv` is empty for cams 1–5 | `recordings/2026-12-06/08-46-05/` (verified with ffprobe). Cause found, see `2026-12-20-recording-path-audit.md`: one writer thread encodes ~25–32 groups/s (needs 60), the queue silently drops groups, and `stop_recording` releases writers after a 10 s join timeout while the writer thread is still writing | Recorder fixes R1–R5 in that audit, then the 30 s live check |
| B2 | Exposure/gain are automatic in `cameras_cpp`; manual 1500 µs / gain 1 is commented out; no config field | `cameras_cpp/src/capture_device.cpp:98-112`, `command_listener.cpp:96-98`, `system_config.cpp` | Optional `exposure_us`, `analogue_gain` in `cameras.json`; set `AeEnable=false` + controls; scale exposure by `sensor_clock_mhz/24` (note at line 103) |
| B3 | A slow camera is recorded as a "60 fps" file padded with black frames, so the mixed-fps refusal (`timebase.py:72`) never fires on live recordings | `recorder.py:1-25,140` | `process_take` `check()`: read each `capture_ns.csv`, warn/refuse when > 10% slots empty |

## Needed for the session steps

| # | Step | Status | Gap → smallest fix |
|---|---|---|---|
| S1 | Live check (30 s, ≥ 60 fps, gaps < 10%) | Mostly | Recorder prints per-camera missing % + warning on stop (`recorder.py:216-225`) but not achieved fps, and only to stdout → print fps, write `recording_summary.json`. No `--duration`; time by hand |
| S2 | Flash sync test (≤ 2 ms) | Partial | Data exists (sidecar frame → capture_ns); no tool → ~60-line `tools/flash_sync.py` (brightness jump per camera → capture_ns spread) |
| S3 | Pre-record warning for slow cams | Partial | Status page warns < 55 fps (`camera_status.py:45`); nothing at record start → check `health.fps` in `_toggle_recording` (`main.py:236`) |
| S4 | Court calibration, new date | Partial | Works by take id. CLI click page hard-codes cams 0–5 (`calibrate_court.py:124`); partial rig → bare `StopIteration` (`calib_session.py:47`). App path is fine |
| S5 | Close-call labelling (≥ 50) | Partial | `close` is a manual C-key flag only; nothing computes `abs(signed_distance) < 0.3 m` or counts toward 50 → compute in review page + `run_eval` |
| S6 | Scoring | OK | `run_eval --session` defaults to `2026-09-15` (`run_eval.py:248`): pass it explicitly. Mixed-fps take crashes scorer/review page (`run_eval.py:282`, `review_calls.py:225`) |
| S7 | `suspect_hit` retune | Missing | `SUSPECT_OUTSIDE/SPREAD` (metres, fps-free, `line_judge.py:19-20`) not parameters of `judge`; no sweep → kwargs + sweep script over saved bounces |
| S8 | SNTP / clock offsets | OK | `main.py:92,336-352`; Pis report `clock_offset_us`, checked vs 2000 µs |

## Roadmap text that is stale

- `roadmap.md:77-78,127` and Risks: "cams 1 and 3 deliver 30 fps". It is cams **2 and 3**
  (12 MHz crystals), fixed in code by `sensor_clock_mhz` (`cameras.json`,
  `system_config.cpp:85-86`) with a `FrameRateCheck` warning, pending the live check.
- "Where We Are" still lists speed benchmark/crop numbers older than the 12-19 results.

## Code-quality list (roadmap "Code quality") — 0 of 14 done

- Small: stale gain/exposure comments disagree (`live/main.py:305-309` vs
  `command_handler.py:38-39,64-65`); `clean_rallies.py:131` no `.resolve()`; 18 unused
  imports (ruff F401, all auto-fixable); `TakeNotFound` handler (`app/server/lineapp/main.py:51`).
- Structural: no take-video path helper (~14 copies; the app's `takes.video_of` is the one to
  promote into `linecaller/paths.py`); frame-window numbers repeated (grouping 4.0, agreement 5,
  match tolerance 2.0 in 5 files); replay reads `bounce_2d._params` and `MotionFilter._next_static`
  (`replay.py:27-33,112`); three label matchers and two `calls_mode`s that disagree on mixed modes;
  no FastAPI `response_model`; `App.tsx` WebSocket still inline (client moved to `ws.ts`).
- Roadmap "small fixes" still open: fps in `calls.csv`; review cache keyed by window size.

## Later phases (not needed for the session)

- Phase 1 (3D calibration): no intrinsics (checkerboard/ChArUco/fisheye) or solvePnP tool;
  `core/camera_pose.py` is the homography-fit stopgap.
- Phase 5: single `conf=0.45` in `ball_detector.py:27`; unsharp mask only in
  `scripts/test_preprocessing.py`; no Label Studio import path.
- `linecaller/speed/` is bench-only and isolated from process/replay/app. OK.

## Checked and not a problem

- `bounce_2d.py:315` `_intersect(..., -1.0, 1.0)`: a ±1 sample bound around the flip frame,
  correct at any fps.
- No `fps=30` / `/30` constants in `linecaller/`, `app/`, `eval/`; named frame windows go
  through `timebase`.
- Doc links in `README.md` and `roadmap.md` all resolve.

## Suggested order

1. B1 harden the recorder stop path → 30 s live check (S1 summary alongside).
2. B2 exposure/gain in `cameras_cpp`.
3. S2 flash-sync tool, S3 record-start warning, B3 sidecar gap check in `process_take`.
4. Roadmap text fixes.
5. Before labelling: S5 close-call computation, S4 CLI partial-rig fixes.
6. After labels exist: S7 `suspect_hit` sweep.

## Status (2026-12-20)

B1 and B3 are addressed on branch `feat/raw-recording`: recording saves each camera's H.264
directly and `align_take` reports `achieved_fps` and `gap_pct` per camera (also S1). The 30 s
live check (steps in `docs/roadmap.md`, "Capture and sync") is next. B2 and S2–S7 are open.

