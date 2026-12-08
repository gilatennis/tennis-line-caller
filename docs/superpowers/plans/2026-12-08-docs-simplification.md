# Documentation Simplification Plan (rev 2, after review)

> **For agentic workers:** execute task by task with superpowers:executing-plans. Doc-only work: the gate for each task is `scripts/check_docs.sh` (Task 0) plus the per-task checks listed.

**Goal:** someone new (or the user in six months) can learn what the system does, how to run it end to end, and what is next from three docs (`README.md`, `docs/line-calling.md`, `docs/roadmap.md`), without meeting stale or contradictory facts.

**Approach:** every doc has exactly one kind:

| Kind | Docs | Rule |
|---|---|---|
| **Entry** | `README.md` | what it is, quick start, doc map; no status tables or history |
| **Status & plan** | `docs/roadmap.md` | the only place that says what is done and what is next |
| **Guide / reference** | everything current | current facts only; no dated progress notes |
| **History** | `docs/history/`, executed superpowers plans and specs | frozen; one header line saying what replaced it |

**Paths stay where they are** (review finding 8). Only clearly dead files move to `docs/history/`. Open work is moved into the roadmap *before* its source doc is archived.

**Spec:** the user's request "simplify all the documentation in the repository". No separate spec.

## Global Constraints

- Plain language, short sentences, no new facts. Where docs disagree, code or the newest measurement wins; check it, don't guess.
- Out of scope: `CLAUDE.md`, `AGENTS.md` (serves another agent harness; tracked while `CLAUDE.md` is not), `eval/report.md` (generated), `recordings/`.
- Frozen docs (`docs/history/`, `docs/superpowers/{plans,specs,checkpoints}`) are never edited except for the one header line; the link check excludes them.
- 60 fps decision lives only in the roadmap "Frame rate" section; others link to it.
- One commit per task on `feat/eval-harness`; nothing pushed.

## Review Focus

1. Open work (TODOs, unfinished phases, next steps) hidden in a doc being archived.
2. A current fact that only exists in a doc being archived or cut.
3. Old path still referenced by a current doc or code comment, with or without backticks.
4. README / guide commands that don't run as written.
5. A "90 fps" line rewritten although it was historically true.

---

## Current state (measured 2026-12-08)

34 tracked Markdown files, 4,983 lines, no broken relative links. Problems:

- `README.md` and `processing/README.md` never mention the line-calling pipeline (`process_take.py`, review page, scorer) and repeat each other's feature lists.
- `docs/roadmap.md` (286 lines): its "Summary" (lines 105–107) says bounce detection is missing; Phases 0, 2, 4 read as open though mostly done; dated "Update" paragraphs; "Changes to Existing Plans" duplicates the status table. Open work living elsewhere is missing from it: connectivity Phases 3–4, encoder-benchmark next steps.
- `docs/0915-demo-results.md` mixes how-to (run, label, score) with 09-15 results.
- Dead docs mixed in with current ones: cloud training plan (done April), 12-06 checkpoint (superseded), `wifi-bandwidth.md`.
- v3 retraining plan split over two files.
- `cameras/README.md` says only "DEPRECATED"; `cameras_cpp/` has no README at all.
- Lens facts disagree: `encoder-ab-benchmark.md` says cams 0/5 are 120°, `pi-setup.md` says 135° on 0, 4, 5.

---

### Task 0: Doc check script

**Files:** create `scripts/check_docs.sh`.

- [ ] It exits 1 and prints each hit for:
  - a relative `](x.md)` link, a backticked `x.md` path, or a bare `name.md` word in tracked `*.md`, `*.py`, `*.sh` files that resolves neither from the file's directory, nor the repo root, nor `docs/`. Skip frozen docs (see Global Constraints) and `http` links. (JSON, `.service`, CMake and C++ files reference no docs today; checked 2026-12-08.)
  - with `--fps`: list `90 ?fps` lines in current docs for manual sorting (report only, never fails).
- [ ] Run it: expected no broken links. Save the `--fps` list and `wc -l` of all tracked `*.md` in the commit message as the baseline. Commit.

### Task 1: Roadmap down to status and plan (first, so open work has a home)

- [ ] Keep, in this order: Goals; Where We Are (every row current); Frame rate; Next: end to end on 30 fps data; Open work; Risks.
- [ ] "Open work" holds, ≤ 8 lines each: Phase 1 calibration for 3D; Phase 3 3D tracking; Phase 5 detector (with the unsharp-mask + per-camera confidence TODO from `preprocessing-findings.md` as its quick win); Phase 6 real-time; **new:** connectivity Phases 3–4 (pre-record check, restart/reboot/preview actions, wifi watchdog) from `operator-connectivity-plan.md`; encoder follow-ups (court check of option A, MMAL migration) from `encoder-ab-benchmark.md`; restore gain/exposure in `cameras_cpp` (target 1500 µs / gain 1, link `camera-settings.md`).
- [ ] Delete: the stale Summary, dated "Update" paragraphs, finished checklist items of Phases 0, 2, 4, "Changes to Existing Plans" (fold any remaining fact into the status table). Git keeps the old text; no `roadmap-done.md`.
- [ ] Target ≤ 170 lines. Run the check. Commit.

### Task 2: `docs/line-calling.md` from the 09-15 results

- [ ] New guide: `process_take.py` and its flags (`--dry-run`, `--from`, `--no-render`, `--mode`, `--fps`), stage outputs in `analysis/`, the review page (`--host` for Tailscale, `--only`), labelling, scoring with `eval/run_eval.py`, `camera_moves.json`, partial camera rigs and the mixed-fps refusal, link to roadmap "Frame rate".
- [ ] Check every flag against the script's `--help` before writing it down; run `process_take.py 2026-09-15/11-05-57 --dry-run`.
- [ ] Then `git mv docs/0915-demo-results.md docs/history/` with header `> Historical (frozen 2026-12-08). Current: docs/line-calling.md, docs/roadmap.md.`
- [ ] Run the check (fix the roadmap and README references it reports). Commit.

### Task 3: Archive the dead, fix the misleading, merge v3

- [ ] `git mv` to `docs/history/` with the header line: `models/ball_detection/CLOUD_TRAINING_PLAN.md` → `docs/history/cloud-training-plan.md`, `docs/superpowers/checkpoints/2026-12-06-checkpoint.md`, `docs/wifi-bandwidth.md`, `docs/encoder-ab-benchmark.md` (its next steps are in the roadmap since Task 1). Fix `cameras/test_bench/README.md`'s link to it and its "720p90".
- [ ] Add only the header line (no move) to the executed superpowers plans and specs: 0915 pipeline demo, review/eval harness, frame-rate settings (finished: verified by commit `89f0205`, boxes left unticked during execution).
- [ ] Merge `docs/v3-frame-ranges.md` into `docs/ball-detection-retraining-v3.md` as an appendix; delete the former.
- [ ] `docs/preprocessing-findings.md`: drop the TODO section (now in roadmap Phase 5), keep Results and Mechanism as reference.
- [ ] `docs/operator-connectivity-plan.md`: copy its current facts ("Decisions & findings": wifi priority order, T2U Nano only on cams 0 and 5, Bluetooth off on 2.4 GHz, ACT LED) into `docs/pi-setup.md`; then move the plan to history (unbuilt Design F and H stay with it; open phases are in the roadmap).
- [ ] Fix the lens facts everywhere they appear (user, 2026-12-08): **cams 0 and 5 have 135° lenses; cams 1, 2, 3, 4 have 90° lenses.** Grep current docs for `120°`, `135°`, `90°` lens mentions and correct `pi-setup.md`, `camera-positions.md` and any other current doc.
- [ ] Keep as current reference, unchanged except links: `frame-accurate-sync.md` (only write-up of how sync works), `camera-test-log.md` (cited in roadmap Risks), `camera-positions.md`, `camera-settings.md`, `pi-wifi-setup.md`, `architecture-review-2026-12-08.md`, the deferred real-time plans, model README and `TRAINING_BEST_PRACTICES.md`.
- [ ] Run the check. Commit.

### Task 4: Entry docs

- [ ] `README.md` (target ≤ 70 lines): what it is; hardware in 3 lines; quick start (record → `calibrate_court.py` → `process_take.py` → review page → `run_eval.py`); doc map grouped by kind; setup links.
- [ ] `processing/README.md` (target ≤ 80 lines): install, one line per module (incl. `timebase.py`, `match_settings.py`, `bounce_2d.py`, `line_judge.py`), live `main.py` usage, link to `docs/line-calling.md`.
- [ ] `cameras/README.md`: "Legacy C camera app, replaced by `cameras_cpp/` (C++, libcamera + uvgRTP, 1280×720 @ 60 fps). Gain/exposure control exists only here; see `docs/camera-settings.md`." Add a 10-line `cameras_cpp/README.md`: what it does, build command, service file, where settings live (read from `cameras_cpp/` source and `CMakeLists.txt`).
- [ ] `camera-settings.md`: add a 3-line note at the top saying which parts are legacy-only and that 1500 µs / gain 1 is the target for `cameras_cpp`.
- [ ] Check every quick-start command with `--help`. Run the check. Commit.

### Task 5: 90 fps sort and final check

- [ ] For each line on the Task 0 `--fps` list in current docs: label it **stale** (rewrite or link to roadmap "Frame rate") or **true** (sensor modes, legacy app, 05-19 training data: leave). `architecture.md` gets a 5-line offline-pipeline section.
- [ ] Run the check: no broken links. Report before/after lines for current docs and list each 90 fps hit with its label. Commit.

## Decisions from the user

- Lenses (2026-12-08): cams 0 and 5 = 135°; cams 1, 2, 3, 4 = 90°.
