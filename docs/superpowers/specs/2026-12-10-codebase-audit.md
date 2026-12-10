# Codebase audit 2026-12-10 — combined priorities

The detailed per-area reports were scratch files and were not kept; the quick-wins plan quotes what it needs.

## Confirmed bug (found during audit) — fixed 2026-12-10; detection rows only, calls unaffected
- linecaller/detect/ball_tracker.py:90-91,177-185 — `_remove_dead` rebinds self._tracks[cam] but the
  local `tracks` still points to the old list, so a track that just exceeded max_coast is returned
  once more as "coasting". Fix: `tracks = self._remove_dead(cam_id)` (return the new list). Changes
  detection output -> re-run eval after.

## Tier 1 — quick wins (S, ~no risk) — done 2026-12-10 (plan 2026-12-10-audit-quick-wins.md)
1. Delete dead code: live/main.py gain/exposure; ~15 uncalled symbols; calibration.distort,
   Rig.by_position, BallDetector._tick_count.
2. Delete or move superseded tools: label_bounces, find_bounces (+ timeline, ball_count_scan, fps_probe).
3. fps defaults: replace `fps=30.0` with required arg / TUNED_FPS; clean_rallies -> take_fps.
4. Fix wrong column docs in schema.py (agree_offset, signed_distance).
5. FastAPI: register exception handlers once (TakeNotFound->404, ValueError->422, RunBusy->409).
6. Cosmetic: stale `# noqa: E402`, mixed 2/4-space indents (ruff format).

## Tier 2 — structural (M, low risk, high value)
7. One place for paths and take files: paths.RECORDINGS everywhere + core/take_files.py
   (camera_{id}_{position}.mp4 lookup duplicated ~10x).
8. Name the remaining bare frame-window numbers in one place (shared by line_judge and replay).
9. Replay: stop reaching into bounce_2d._params / MotionFilter._next_static; share grouping helper.
10. Event dataclass instead of 13 positional args into judge_event.
11. One label matcher + one calls_mode in core (run_eval vs review_calls disagree).
12. FastAPI: pydantic response_model + Annotated dependencies (SessionDep, TakeDep, require_idle);
    generate types.ts from OpenAPI.
13. React: useRunFeed (useReducer) hook out of App.tsx; settings owned by App; useAsync hook;
    fetch cameras once in Live; shared CallsPanel for Live/History.

## Tier 3 — larger (L) / wait
- live/ cleanup: mostly goes away when live/main.py is retired (roadmap); don't polish it now.
- Calibrate.tsx split (297-line component).
