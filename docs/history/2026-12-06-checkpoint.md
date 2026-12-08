# Checkpoint — 2026-12-06 (resume here)

> Historical (frozen 2026-12-08). Current: `docs/roadmap.md`.

## Where we stopped

The design and the implementation plan for the **end-to-end line-calling demo on the
2026-09-15 footage** are written, reviewed by agents, and committed. **No product
code has been written yet.** The open decision is how to execute the plan.

- Design (approved): `docs/superpowers/specs/2026-12-06-0915-pipeline-demo-design.md`
- Plan (reviewed and fixed, not yet approved by the user):
  `docs/superpowers/plans/2026-12-06-0915-pipeline-demo.md`
- **Next action:** the user reviews the plan and picks how to run it:
  - **subagent-driven** (recommended): a fresh agent per task, with a review after each task;
  - **native**: one session builds everything, with one review at the end.

  Then start Task 1. Task 3, step 7 needs the user to click court points on all six
  cameras (about 10–15 minutes).

## Decisions made (don't reopen)

- **Goal of this step:** see the whole pipeline work on 09-15 (video → detections →
  bounces → court position → IN/OUT). Accuracy and 3D come later.
- **Approach A:** per-camera homography + lens-bend term from clicked court points →
  2D Kalman bounce detection per camera → project to the court → combine cameras →
  call. Projection agreement (approach C) is used only as a confidence signal.
  3D (approach B) is deferred.
- **Calling rule:** IN = inside the singles court, either half. Lines count as IN,
  serve boxes are ignored, and there are no serves in the footage.
- **Data:** 10-58-29 is the tuning take. Thresholds are then frozen, and 11-05-57 and
  11-18-43 are run as held-out takes.
- **Camera halves:** near cameras {0, 1, 2} and far cameras {3, 4, 5} are never
  combined, because their relative frame alignment is unverified.
- **Labels:** bounce labelling was paused. Labels serve to grade the system, not
  to build it. The labelling tool will later become a confirm/correct review page
  over `calls.csv`.

## What exists on disk

- **Analysis scripts** in `processing/tools/`, committed in the checkpoint commit:
  - `offline_detect.py`: YOLO + 2D tracker on every frame.
  - `clean_rallies.py`: removes static balls and splits takes into rallies.
  - `timeline.py`
  - `find_bounces.py`: crude bounce candidates plus an alignment check.
  - `label_bounces.py`: the labelling web tool, port 8090.
  - `fps_probe.py`: on-Pi fps per camera; usage `python fps_probe.py 201 202`.
  - `ball_count_scan.py`
- **Per-take outputs**, gitignored, in `recordings/2026-09-15/<take>/analysis/` for
  10-58-29, 11-05-57 and 11-18-43:
  - `detections.csv`, `moving.csv`, `static_spots.csv`, `rallies.csv`;
  - `timeline.png`, `bounces.csv`, `alignment.txt`, `events/`;
  - `label_cache/` (10-58-29 only).
- **Python env:** `~/.pyenv/versions/tennis-analysis-env/bin/python`, which has
  ultralytics and ROCm torch. The system `python` lacks ultralytics.

## Findings worth remembering

- **09-15 cleanup results:**
  - About 16 minutes of play in 34 rallies, out of 25 minutes recorded.
  - 24–30% of detections are static: balls lying on court and the trees spot on
    cam1.
  - This is continuous practice hitting, with a ball crossing every 2–3 s.
- **Alignment:**
  - 10-58-29 is aligned to the frame within each half.
  - In 11-05-57 and 11-18-43, cam4 drifts 1–2 frames late.
  - Near vs far alignment can't be checked from bounces, because no bounce is seen
    by both halves.
- **Camera coverage of bounces:**
  - Near-half bounces are seen by cams 0, 1 and 2.
  - Far-half bounces are seen mostly by cams 3 and 4 only.
  - Cam5 rarely registers a bounce.

## Other open threads (not part of the plan)

- **Cams 1 and 3 deliver 30fps instead of 60.**
  - The module+cable swap moved the fault to pi-camera-2.
  - Next: swap only the ribbon cable, then rerun `processing/tools/fps_probe.py 201 202`.
- **The 30-second live recording check is still not done properly.**
  - Run `processing/main.py --sync-strategy grid`.
  - Press `c` to start recording, wait 30 s, press `c` to stop, then quit with `q`.
  - Never kill the process: the MP4s won't be finalised.
- **The `[diag] off=` value printed by the stream receiver is absurd** (about −7.6e12).
  It's probably a unit or clock mix-up in `stream_receiver.diag_info`. Not investigated.
- **`docs/roadmap.md` "Where We Are" is stale.** Plan Task 8 updates it.
- **`CLAUDE.md`** (context-mode rules) is untracked.

## How to resume

Tell Claude: "continue from `docs/superpowers/checkpoints/2026-12-06-checkpoint.md`".
