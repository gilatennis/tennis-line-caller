# Replay Mode Implementation Plan (rev 2, after review)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Read a recorded take frame by frame, as if live, and announce each line call
shortly after its bounce. The announced calls must match the offline `calls.csv` closely
enough to trust them, and the delay from bounce to call is measured.

**Architecture:** A *causal* pipeline. Each offline stage gets a version that never looks
further ahead than a fixed, named delay:
- **Static-spot filter and fast-ball test:** both use fixed windows, so the streaming
  versions are **exact**, just later.
- **Rallies:** a state machine that opens, merges, confirms and closes rallies.
- **Track linking:** the Kalman loop in `bounce_2d.link_tracks` is already
  frame-by-frame. It is refactored into a stateful `TrackLinker`, used by **both** the
  batch path and replay: one code path, no sliding-window approximation.
- **Bounce finality:** a bounce is final when its track has the points after it that
  the batch fit uses, or the track has ended.
- **Rally close:** re-runs batch linking on exactly `[start, end)` as a reconciliation
  pass.
- **Calls:** go through the per-event part of `line_judge.judge`, also split out and
  shared.

**Tech Stack:** Python 3, numpy, pandas, OpenCV (detector source only), unittest. Run with
`~/.pyenv/versions/tennis-analysis-env/bin/python`.

**Spec:** `docs/roadmap.md`, section "Next: end to end on the 30 fps data", step 2. The
user dropped step 1 (results view) on 2026-12-08.

**Review:** rev 1 was reviewed on 2026-12-09 (verdict: needs targeted rework). All 13
findings are folded in; the finding numbers are cited as (R#).

## Global Constraints

- **Causal:** a call returned from `push(f)` uses no detection from a frame later than
  `f`. Every delay is a named constant tuned at 30 fps and converted with
  `timebase.scale_count` / `scale_window`.
- **Offline behaviour unchanged:** after Tasks 1 and 4, `process_take.py --from calls`
  output for all three labelled takes must be byte-identical to the Task 0 baseline.
- **Done when** (spec, tightened by R5), per labelled take (10-58-29, 11-05-57,
  11-18-43):
  - `matched / n_offline ≥ 98%`;
  - `len(only_replay) / n_offline ≤ 2%`;
  - `same_call` and `same_rejected` each ≥ 98% of matched;
  - the `run_eval` score is within 1 point of offline;
  - the delay from bounce to call is reported (median, p95; target ≤ 1 s).
- **Camera moves** (R1): batch builds the static mask, fast frames and rallies from
  **all** detections and applies `drop_moved` only to the moving detections used for
  bounces and judging (`call_lines.py:127`). Replay does the same.
- **Branch:** `feat/replay-mode`, cut from `feat/eval-harness`. Commit per task, never
  push.
- **Labels only grade, never tune:** no offline constant changes.

## Review Focus

1. **Camera moved mid-take** (R1): the moved camera still counts for rallies, but not for
   bounces or judging. Test in Task 5.
2. **Bounce after a rally's real end, or in a gap that doesn't merge** (R3): it must
   not be announced. Test in Task 5.
3. **Extra rallies:** streaming confirmation can accept a rally that batch rejects,
   because it checks coverage so far rather than over the whole rally. Extras are
   measured (R5), and they shift rally ids and `rally_start` flags. Test in Task 3.
4. **Take ends mid-rally:** `finish()` closes the rally at the last frame + 1, exactly
   like `n_frames` in batch, then flushes. Test in Task 5.
5. **Bounce whose post-flip fit points have detection gaps** (R2): it isn't announced
   until its track has `fit_points` points after the flip, or has ended. Test in Task 4.

---

### Task 0: Branch and a fresh offline baseline

- [ ] `git switch -c feat/replay-mode`.
- [ ] For each of the three takes:
      `cp analysis/calls.csv analysis/calls.csv.bak-2026-12-09-pre-replay`, then
      `process_take.py 2026-09-15/<take> --no-render`. 11-05-57's calls stage is stale.
- [ ] `run_eval.py --out <scratch>/report_base.md`. If the numbers differ from the
      committed `eval/report.md` (R12), record them as the new baseline in the ledger,
      and commit the refreshed `eval/report.md` with the message
      `data: refresh offline baseline before replay`. These refreshed `calls.csv` files
      are the byte-identity reference for Tasks 1 and 4.

### Task 1: Split `judge` into grouping plus a per-event judgement

**Files:** Modify `processing/line_judge.py`. Test: `processing/test_line_judge.py`.

**Interfaces — Produces:**
- `event_entries(bounces, cals, w_group) -> list[(t, g, x, z, spread, per)]`: the first
  loop of `judge`, sorted by `t`.
- `judge_event(n, t, g, x, z, spread, per, mov, rally, rally_start, cals, mode,
  ground_gap_max=GROUND_GAP_MAX, air_votes_min=AIR_VOTES_MIN, fps=30.0) -> BounceCall`:
  the loop body. `rally` is the id (-1 if none); `rally_start` is a bool.
- `judge(...)`: unchanged signature and output, built from the two.

- [ ] **RED:** `test_judge_event_matches_judge`. Build a three-event fixture with `BX`,
      `cals_for` and `rallies`, and check that each `judge_event` result equals
      `judge(...)` field by field. It fails with `ImportError`.
- [ ] Implement it as a pure extraction.
- [ ] Run `python -m unittest test_line_judge test_call_lines`. Expected: OK.
- [ ] Byte-identity: rerun `--from calls` on the three takes and `cmp` against Task 0.
      Expected: no output.
- [ ] Commit: `refactor: split line_judge.judge into event_entries and judge_event`.

### Task 2: Causal motion filter

**Files:** Create `processing/stream_motion.py`. Test: `processing/test_stream_motion.py`.

**Interfaces — Produces:** `MotionFilter(cameras, fps)`, with two separate outputs, since
they have different delays (R8):
- `.push(frame, dets: dict[cam, list[(cx, cy, conf)]]) -> (moving, seen)`
  - `moving: list[(frame, cam, cx, cy, conf)]`: final rows, released once frame
    `+ static_delay` is pushed.
  - `seen: list[(frame, np.ndarray[bool] per camera in `cameras` order)]`: released once
    frame `+ seen_delay` is pushed.
- `.finish() -> (moving, seen)`
- `static_delay = scale_count(WIN, fps)`; `seen_delay = static_delay + scale_count(3, fps)`.

**Exactness rules** (R8):
- `static_mask` counts neighbours within `±win`, **excluding frame `f`**, whether or not
  those neighbours are static themselves. It counts all `kind == "det"` rows.
- `fast_frames` runs on the **moving** rows. For each point it marks `f..f+k` for the
  **smallest** matching `k` only (the `break`).
- `cameras` is the set of cameras present in the detections (R9), not the calibrated
  ones.
- Import the constants from `clean_rallies`; don't copy them.

- [ ] **RED:**
  - `test_moving_matches_static_mask`: random detections over 300 frames, 2 cameras,
    including a parked ball.
  - `test_seen_matches_fast_frames`.
  - `test_release_delays`: moving rows come out at `f + 15` and seen at `f + 18`, never
    earlier.
  - `test_fps60_delays_double`.
- [ ] Implement it with per-camera deques.
- [ ] Run `python -m unittest test_stream_motion test_clean_rallies`. Expected: OK.
- [ ] Commit: `feat: causal motion filter matching clean_rallies`.

### Task 3: Causal rally tracker

**Files:** Create `processing/stream_rallies.py`. Test: `processing/test_stream_rallies.py`.

**Interfaces — Produces:** `RallyTracker(n_cams, fps)`
- `.push(frame, seen_vec) -> list[RallyEvent]` and `.finish(n_frames) -> list[RallyEvent]`
- `RallyEvent(kind, rally_id, start, end)`, where `kind` is one of `"open"`,
  `"confirm"`, `"close"`, `"discard"` or `"gap_merged"`. `end` is exclusive.
- State: `.decided_through: int`, the last frame whose `active` value is known, which is
  the newest `seen` frame minus `scale_count(SMOOTH, fps)`. `.open: (start, confirmed)
  | None`. `.is_in_rally(t) -> bool | None`: `None` until decided.

**Rules** (R9), matching `find_rallies`:
- **Active:** `active(f)` = smoothed `seen` (a `±SMOOTH` box, like `np.convolve
  "same"`) on at least `min_cams` cameras.
- **Gaps:** a gap is merged only once activity resumes with `start − prev_end <
  max_gap`, which emits `"gap_merged"`. It closes when the inactive run reaches
  `max_gap`.
- **Confirm:** at the first frame where the merged length is at least `min_len` and the
  coverage of `[start, now]` is at least 0.10 on at least `min_rally_cams` cameras.
  Once confirmed, a rally stays confirmed. Thresholds come from
  `rally_thresholds(n_cams)`.
- **Discard:** the rally closes unconfirmed.
- **`finish(n_frames)`:** closes an open rally at `n_frames`, which is the last frame
  + 1 across all rows, as in `clean_rallies.py:123`.

**Known difference** (R5): this only *adds* rallies compared with batch, whose coverage
over the whole rally can fall below 0.10 after a strong start.

- [ ] **RED:**
  - `test_matches_find_rallies_on_steady_segments`.
  - `test_short_gap_merges_emits_gap_merged`.
  - `test_short_segment_discarded`.
  - `test_confirm_at_min_len`.
  - `test_streaming_superset_when_coverage_fades`: documents the known difference.
  - `test_single_camera_rig_lowered_thresholds`.
- [ ] Implement it.
- [ ] Run `python -m unittest test_stream_rallies`. Expected: OK.
- [ ] Commit: `feat: causal rally tracker`.

### Task 4: Stateful track linker shared by batch and replay

**Files:** Modify `processing/bounce_2d.py`. Test: `processing/test_bounce_2d.py`.

**Interfaces — Produces:**
- `TrackLinker(fps)`:
  - `.feed(frame, zs: np.ndarray[N,2])`: one iteration of today's loop.
  - `.snapshot() -> list[np.ndarray]`: `_join_junctions` over done + active tracks.
  - `.close() -> list[np.ndarray]`: final tracks with the `min_track` filter, sorted,
    exactly today's return value.
- `link_tracks(dets, fps)` keeps its signature and becomes "feed every frame, then
  close". It must stay byte-identical.
- `final_bounces(tracks, camera_id, now, fps) -> list[Bounce2D]`: runs
  `detect_bounces` on each snapshot track of at least `min_track` points. It keeps a
  bounce at index `i` only when the track has at least `fit_points` points after `i`
  (R2), or the track has ended (`now − last > max_gap + 1`). Finality depends on the
  track itself; there's no fixed horizon.

- [ ] **RED:**
  - `test_link_tracks_unchanged`: today's tests plus a golden check on a seeded
    multi-bounce fixture.
  - `test_final_waits_for_fit_points_across_gaps`: a bounce whose post-flip points have
    3-frame gaps isn't final at `t + 12`, and is final with batch's exact `t`, `u`, `v`
    once 6 points exist.
  - `test_snapshot_bounces_equal_batch_after_close`.
  - `test_fps60`.
- [ ] Implement it.
- [ ] Run `python -m unittest test_bounce_2d test_call_lines`, then the Task 0
      byte-identity `cmp` on all three takes. Expected: OK and no output.
- [ ] Commit: `refactor: stateful TrackLinker; link_tracks uses it`.

### Task 5: Replay engine

**Files:** Create `processing/replay.py`. Test: `processing/test_replay.py`, plus a shared
fixture `processing/replay_fixtures.py`.

**Fixture** (R6): `fast_rally_take(cams=(0, 1), frames=120, bounces_at=(40, 85))`. It
returns raw detections (`kind == "det"`) for about 120 frames of a fast ball with two
bounces, seen by two calibrated near-half cameras, plus `cals`. Its reference is the
**full batch chain**: `static_mask` → `fast_frames` → `find_rallies` → `call_lines.run`
on files the fixture writes. Check in the fixture's own test that batch finds one rally
and two events with `cams == [0, 1]`.

**Interfaces — Produces:** `Replay(cals, cameras, mode, fps, camera_moves=None)`
- `.push(frame, dets) -> list[Announced]` and `.finish(n_frames) -> list[Announced]`
- `Announced(call: BounceCall, emit_frame: int)`, with `delay_s = (emit_frame − call.t) / fps`.

**Flow for each pushed frame:**
1. **Motion filter:** all raw detections go to `MotionFilter`.
2. **Rally tracker:** `seen` goes to `RallyTracker`. All cameras count, including moved
   ones (R1).
3. **Moving rows:** `drop_moved` is applied to them. The kept rows go to the open
   rally's per-camera `TrackLinker`s, for calibrated cameras only, and to the `mov`
   buffer. Moving rows before the rally is decided are buffered from the earliest
   possible start (`decided_through − max_gap`), so linkers can start at `start`.
4. **Buffer size** (R4): the `mov` buffer keeps rows from the oldest pending event's
   `t − w_agree` (or the open rally's start, whichever is earlier).
5. **Bounce membership** (R3): each final bounce waits until
   `RallyTracker.is_in_rally(t)` is decided. `False` drops it; `True` makes it a
   candidate.
6. **On `close`:** run `link_tracks` and `detect_bounces` on exactly `[start, end)` of
   the buffered moving rows, the batch path. Add any bounce not already a candidate:
   de-duplicate within `scale_window(2, fps)` (R10), preferring the reconciled bounce.
7. **On `discard`:** drop that rally's candidates and linkers.
8. **Event closure:** a half's group closes when `decided_through` and every camera's
   finality have passed `last_t + w_group`, and the `mov` buffer covers
   `t + max(w_agree, w_ground)`.
9. **Announcing:** only once the rally is confirmed. Then `event_entries` →
   `judge_event`.
10. **Numbering** (R11): events are numbered in announcement order, which isn't
    batch's global `t` order. That's documented in `replay.py` and
    `line-calling.md`; the comparison matches on `t` and half.

- [ ] **RED:**
  - `test_fixture_matches_batch_chain`: same events, `call`, `x`, `z` (±1 cm), and
    rejection.
  - `test_moved_camera_still_keeps_rally_active`: the moved camera's fast ball is
    needed for `min_rally_cams` (R1).
  - `test_bounce_after_rally_end_not_announced` (R3).
  - `test_take_ending_mid_rally_flushes`.
  - `test_unconfirmed_rally_announces_nothing`.
  - `test_late_confirmation_still_has_mov_rows` (R4).
  - `test_emit_frame_is_push_frame`: `Announced` from `push(f)` has `emit_frame == f`.
- [ ] Implement it.
- [ ] Run the full suite: `python -m unittest discover -p 'test_*.py'`. Expected: OK.
- [ ] Commit: `feat: causal replay engine`.

### Task 6: `replay_take.py` command and detection sources

**Files:**
- Create `processing/tools/replay_take.py`.
- Modify `processing/tools/offline_detect.py`: extract `detect_rows(det, frame,
  cam_id, n) -> list[row]`, rounding cx/cy to 0.1 px, with no tracker (R13).
- Test: `processing/test_replay_take.py`.

**Command:** `replay_take.py <session>/<take> [--source cache|detect] [--seconds N]
[--mode singles|doubles] [--quiet]`
- **`--source cache`** (the default) streams `analysis/detections.csv` rows with
  `kind == "det"`, frame by frame. Empty frames yield `{}`.
- **`--source detect`** runs `BallDetector` on the camera videos, all cameras per frame.
- **Settings:** fps, mode, camera moves and calibration are loaded as in
  `call_lines.run`. `n_frames` for `finish` is the last frame + 1.
- **Live output:** a line per call, for example
  `0:54.2  near  IN   -0.31 m  cams 0 1 2  (+0.86 s)`. Rejected events are printed
  with their reason.
- **Writes:**
  - `analysis/replay/calls.csv`: `call_lines._rows` columns plus `emit_frame` and
    `delay_s`;
  - `analysis/replay/summary.json`: counts, delay median/p95/max (overall and for
    `rally_start` events), and × real time.

- [ ] **RED:**
  - `test_cache_source_yields_every_frame_in_order`.
  - `test_writes_calls_and_summary`, on the Task 5 fixture.
- [ ] Implement it.
- [ ] Run `python -m unittest test_replay_take test_process_take`. Expected: OK.
- [ ] Manual check: `--source detect --seconds 30` against `--source cache --seconds 30`
      on 11-05-57. Expected: the same calls. Any difference goes in the ledger.
- [ ] Commit: `feat: replay_take command with cached and live-detector sources`.

### Task 7: Compare, score, document

**Files:**
- Create `processing/tools/compare_calls.py`.
- Modify `eval/run_eval.py` to add `--calls REL`, default `analysis/calls.csv`.
- Modify `docs/line-calling.md` and `docs/roadmap.md`.
- Test: `processing/test_compare_calls.py` and `processing/test_run_eval.py`.

**Interfaces:** `compare(offline_df, replay_df, fps) -> dict` with keys `n_offline`,
`n_replay`, `matched`, `same_call`, `same_rejected`, `only_offline`, `only_replay`.
Matching is one-to-one, greedy by |Δt|, on the same half within `scale_window(2, fps)`.
Rally id, event number and `rally_start` aren't compared (R5, R11).

- [ ] **RED:**
  - `test_identical_files_match_fully`.
  - `test_shifted_event_within_tolerance`.
  - `test_extra_replay_event_listed`.
  - `test_run_eval_calls_option`.
- [ ] Implement it.
- [ ] Run `python -m unittest test_compare_calls test_run_eval`. Expected: OK.
- [ ] **Acceptance run** on all three takes. Expected: every Done-when threshold in
      Global Constraints holds. Record the delays.
- [ ] **On failure:** use superpowers:systematic-debugging on the `only_*` lists. Fix
      the streaming code only, and record each cause as a ruling.
- [ ] **Docs:**
  - `docs/line-calling.md`: a "Replay mode" section.
  - `docs/roadmap.md`: step 2 done with its numbers; step 1 noted as deferred by the
    user.
  - `scripts/check_docs.sh` passes.
- [ ] Commit: `feat: compare replay with offline calls; docs`.

## Expected delay

At 30 fps, a mid-rally bounce at frame `t` is announced at about:
- the push frame at which the rally state is decided at `t + w_group`, which is
  `t + 15 + 3 + 10 + 4 ≈ t + 32`;
- or, if later, when the track has its 6 post-flip points plus the static delay, which
  is `t + 6..12 + 15`.

That's about 32 frames, roughly **1.1 s**. It's above the 1 s target because of the
±0.5 s static window, which is kept unchanged so replay matches offline. Shrinking it is
a tuning decision for the 60 fps session. The first event of a rally also waits for
confirmation, at least `MIN_LEN` (1.5 s) after the rally starts, and is reported
separately.
