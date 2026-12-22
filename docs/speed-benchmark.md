# Speed benchmark (2026-12-18)

Can the ball detector keep up with six cameras at 60 fps on this box, without losing
line calls? Plan: `docs/superpowers/plans/2026-12-18-speed-benchmark.md`. Tool:
`python -m linecaller.tools.speed_bench` (`micro`, `run`, `score`).

**Answer: not yet.** Ball-centred crops are fast enough (63–75 frame sets/s against the
60 needed), but none of the 21 settings tried keeps enough detections: they make 33–48
calls where full frames make 62 on the tuning take. Full frames keep every detection but
run at 21 sets/s. Phase 6 does not start from any of these settings; see "Next options".
Cross-camera seeding is the best crop strategy so far, and also does not pass. With a
0.25 cut-off for crops (last section) it keeps 91.4% of moving balls at 36 sets/s, 54 calls
against 58 real with full frames. **Status 2026-12-19: paused as good enough for now.**

## Setup

- GPU: AMD RX 6700 XT (ROCm), CPU: 12 cores. Model: `best.pt` (YOLO26), fp16.
- Budget: 16.7 ms per six-camera frame set (60 sets/s).
- Footage: 2026-09-15 at **30 fps**. Tuning on take 10-58-29 only; 11-05-57 and
  11-18-43 held out.
- Video decode is not the limit: 1,336 frames/s on the CPU against 360 needed; the
  detector loop waited on decode for under 0.1 ms per set.

## Per-call cost (micro benchmark)

Full table: `docs/speed-benchmark-micro.txt`. Every plain PyTorch call cost 12–15 ms
however small the input, so small crops gained almost nothing. Recording the model's
forward pass once as a GPU graph (`torch-graph` backend) removed most of that: one
384 px crop 4.8 ms, six 384 px crops 12.9 ms, one full 1280 px frame 14.3 ms (fp32).
ONNX Runtime on ROCm was slower than PyTorch for full frames; MIGraphX is not installed
and was not tested. The micro numbers were measured before the letterbox-padding fix
(below); padding changes accuracy, not cost.

## Strategies on the tuning take (10-58-29, fp16, torch-graph)

- `full`: every camera, every frame, full frame.
- `crops_rr cC rR`: a C px crop around each tracked ball; cameras without a track get a
  full frame in turn, one camera per R sets.
- `crops_motion cC fF mM`: crops around tracks and around up to M CPU motion candidates
  per camera; a full frame every F sets.

| Setting | Sets/s | p50 / p95 ms | Fits 60 | Calls (real bounces) | Det. kept near bounces | Moving-ball det. kept |
|---|---|---|---|---|---|---|
| full | 21.3 | 46.8 / 47.6 | no | 62 (58) | 99.8% | 99.9% |
| crops_rr c256 r2 | 74.9 | 12.4 / 21.2 | yes | 35 (31) | 52.4% | 62.1% |
| crops_rr c320 r2 | 69.5 | 13.4 | yes | 33 (29) | 53.2% | 63.3% |
| crops_rr c384 r2 | 63.1 | 15.0 | yes | 39 (36) | 55.3% | 65.6% |
| crops_rr c512 r2 | 54.0 | 19.1 | no | 37 (34) | 59.0% | 67.4% |
| crops_rr c256 r1 | 51.8 | 19.5 | no | 38 (35) | 60.8% | 70.6% |
| crops_rr c320 r1 | 48.6 | 21.0 | no | 48 (43) | 61.8% | 72.1% |
| crops_rr c384 r1 | 45.6 | 22.4 | no | 47 (43) | 62.5% | 74.1% |
| crops_rr c512 r1 | 39.8 | 26.0 | no | 47 (44) | 68.3% | 77.5% |
| crops_motion (12 settings) | 33.9–44.5 | 21.9–30.0 | no | 34–48 | 52–60% | 65.6–72.6% |

Every real bounce the crop settings called got the right IN/OUT (call accuracy 100%), and their share of false calls matches full frames; what they lose is
bounces they never see. Raw scores: `eval/bench/`.

Moving-ball det. kept: the reference minus detections the rally cleaner's static rule
(`clean_rallies.static_mask`, per camera) calls still; `speed_bench score` prints it.

Pass mark (since 2026-12-18): **moving-ball detections kept ≥ 98%**, and against full
frames on the same take precision and call accuracy each drop ≤ 1 point and real
bounces kept ≤ 2 points. (The first round's mark was all detections kept ≥ 98% and the
same calls.) **No setting passes**, so the held-out takes were not run (there was nothing to confirm).

## Why crops miss the ball

- **About a third of the 98% metric is not ball.** 1,141 of the 3,195 reference
  detections near bounces sit on known static spots (`static_spots.csv`); the crop
  strategies drop stationary tracks on purpose. Counting moving balls only (static
  rule, last column), crops keep 62–78%. A further 530 moving-rule detections sit
  within 40 px of a static spot (most likely a lying ball whose detection flickers);
  c384 r1 keeps 43% of those and 82.8% of the rest. Either way, far short of 98%.
- **The losses are acquisition, not bounces.** The hit rate is flat from 5 frames before
  to 5 after a bounce (c384 r1: 76–90%), so the tracker is not thrown off by the bounce
  itself. In 44 (r1) to 73 (r2) of 319 bounce-camera views the crop run never saw the
  ball at all: with one full-frame search per set shared by six cameras, a camera
  without a track is searched only every 6–12 frames (0.2–0.4 s at 30 fps). Searching
  twice as often helped less than this suggests (see "Reduced-size search and one side").

## Bugs found on the way (fixed)

The first grid run was invalid. The graph backend returned boxes at (0, 0) after a
second batch size was captured (the model rebuilds its anchor tensors on a shape change
and the first graph kept reading freed memory), and padded frames scored lower because
padding was black at the bottom instead of Ultralytics' grey split top and bottom. Both
fixed with tests; that alone took full frames from 88% to 99.8% detections kept.

## Next options

1. **Seed crops from other cameras.** When one camera tracks the ball, project it
   through the court calibration into the other cameras and crop there. This targets
   the fully missed views directly and costs crops, not full frames.
2. ~~**Cheaper acquisition search** at a smaller input size~~: tried, loses far balls
   (see "Reduced-size search" below). A smaller model was not tried.
3. ~~Fix the metric~~ (done: moving-ball column and pass mark above).
4. **Re-check at 60 fps.** At 30 fps the ball moves twice as far between frames as it
   will live, the worst case for crops. Rerun the best settings on the first 60 fps
   session from the fixed cameras.
5. If none of that reaches the pass mark: faster or second GPU.

## Reduced-size search and one side (2026-12-18)

Plan: `docs/superpowers/plans/2026-12-18-moving-metric-and-search-resolution.md`. The
full-frame search shrinks each frame on the GPU (exact `INTER_AREA` weights; a CPU shrink
of six 720p frames took 30.5 ms, more than it saved) and maps detections back.

**Full frames at reduced size, six cameras, tuning take** (match tolerance 3 px × 1280/size):

| Size | Sets/s | p50 ms | Moving-ball det. kept | Calls (real bounces) |
|---|---|---|---|---|
| 1280 | 21.3 | 46.8 | 99.9% | 62 (58) |
| 960 | 28.1 | 35.4 | 71.7% | 57 (54) |
| 800 | 32.6 | 30.5 | 64.7% | 49 (45) |
| 640 | 39.4 | 25.2 | 56.3% | 46 (42) |

The lost balls are not found at all (the figures do not move at 10 or 20 px tolerance), and
the baseline cameras lose most (960 px: camera 5 keeps 33%, camera 0 66%; the far-court net
cameras 76–93%). Every call made is right; bounces go uncalled. **No size passes (Gate A)**,
so the crop runs with several reduced-size searches per set were not run.

**One side only: cameras 0–2 (near half), one GPU, 1280 px** (scored on those cameras;
calls not scored, the labels include far-half bounces):

| Setting | Sets/s | p50 / p95 ms | Moving-ball det. kept |
|---|---|---|---|
| full | 32.9 | 30.3 / 30.9 | 99.8% |
| crops_rr c384 r1 | 68.4 | 16.1 / 20.3 | 78.0% |
| (six-camera crops_rr c384 r1, cameras 0–2 only) | 45.6 | 22.4 | 74.5% |

Half the cameras makes crops fast enough (68 sets/s) and searches each untracked camera
every 3 sets instead of 6, but moving-ball kept only rises from 74.5% to 78%. Of the 244
misses on cameras 0–2, 172 are frames where the camera reported nothing (no track and not
searched) and 72 are frames where it tracked something else (median 320 px away). So
search frequency is not the main lever, and full frames for one side need about 1.8× this
GPU.

**Decision:** neither a reduced-size search nor one side gives a setting that passes.
Remaining routes are in the roadmap's Phase 6 bullet.


## Cross-camera seeding (2026-12-18/19)

Plan: `docs/superpowers/plans/2026-12-18-cross-camera-seeding.md`. A camera that tracks
nothing gets crops where the other cameras put the ball: triangulated from two agreeing
cameras, or sampled along one camera's ray over plausible ball heights, then projected
into the camera (`linecaller/speed/seeding.py`, strategy `crops_seeded`).

**Poses.** No new calibration session: each camera's focal length and pose are fitted to
its court homography (`linecaller/core/camera_pose.py`, `cv2.solvePnP` IPPE over a focal
grid). Tuning take:

| Camera | f (px) | Centre x, h, z (m) | Court-plane fit, median px |
|---|---|---|---|
| 0 BASELINE_NEAR | 714 | 0.10, 2.97, 16.48 | 2.4 |
| 1 NET_NEAR_LEFT | 774 | 6.01, 1.03, 0.02 | 12.6 |
| 2 NET_NEAR_RIGHT | 736 | −6.16, 0.94, 0.17 | 13.2 |
| 3 NET_FAR_LEFT | 770 | 5.87, 0.99, −0.19 | 15.0 |
| 4 NET_FAR_RIGHT | 781 | −6.11, 0.90, −0.23 | 1.7 |
| 5 BASELINE_FAR | 712 | 0.03, 2.96, −16.47 | 1.8 |

The baseline cameras fit 16.5 m back, against ~18 / ~14.8 m in `camera-positions.md`:
focal length and distance trade off for a camera looking down the court. Gate C says this
is good enough for placing crops; it is not a 3D calibration.

**Reference fix.** The first coverage check failed because the "moving" reference held
false detections at fixed spots (camera 5: a spot near (834, 168) on hundreds of frames).
`moving_reference` now also drops spots detected on ≥ 40 frames outside ±0.5 s
(`recurring_mask`). Real balls recur on ≤ 9 frames (p90). This raised every earlier crop
setting's moving-ball kept by 9–12 points (`eval/bench/moving_rescore.md`; e.g. crops_rr
c384 r1 74.1% → 83.9%, full unchanged at 99.9%). The tables above use the old reference.

**Gate C (offline seed coverage, near labelled bounces)** — PASS on all six cameras: a
seed crop covers the reference ball on 96.7–100% of triangulated rows and 92.2–96.9% of
single-ray rows (`eval/bench/seed_check.md`). But 606 of 1,956 near-bounce rows get no
seed at all: no other camera had located the ball (camera 4: 270 of 491).

**Grid on the tuning take** (`--fp16 --crop 384`, ≤ 3 seed crops per camera, ≤ 6 per set;
moving-ball kept on the new reference; `eval/bench/seeding_grid.md`):

| Setting | Sets/s | p50 / p95 ms | Crops per set (seeds) | Moving-ball det. kept | Calls (real) | Precision | crops_rr same search: sets/s, moving kept |
|---|---|---|---|---|---|---|---|
| full | 21.3 | 46.8 / 47.6 | 6 full | 99.9% | 62 (58) | 93.5% | – |
| seeded r1 | 38.8 | 25.8 / 30.2 | 4.71 (1.27) | **88.3%** | 53 (49) | 92.5% | 45.6, 83.9% |
| seeded r2 | 48.8 | 19.6 / 29.1 | 4.73 (1.41) | 87.1% | 50 (46) | 92.0% | 63.1, 74.4% |
| seeded r4 | 57.2 | 16.7 / 27.7 | 4.63 (1.48) | 84.1% | 49 (45) | 91.8% | – |
| seeded r4, seed tracked | 51.4 | 18.6 / 30.3 | 5.34 (1.83) | 86.0% | 56 (52) | 92.9% | – |
| seeded r8 | 66.0 | 16.0 / 26.2 | 4.18 (1.30) | 77.8% | 45 (41) | 91.1% | – |

`rR`: an untracked camera gets a full frame in turn, one per R sets. "Seed tracked" also
seeds a camera that tracks something elsewhere. Every call on a real bounce got the right
IN/OUT (call accuracy 100%) in every run; precision is 91–93%, as with full frames.

**One side** (cameras 0–2, full search every set): seeded 61.8 sets/s, 90.1% moving kept,
against crops_rr 68.4 sets/s, 89.6%. With three cameras a camera that loses the ball rarely
has another to seed from (0.48 seed crops per set).

**Gate D: FAIL.** No setting reaches 98% moving-ball kept; the only one at ≥ 60 sets/s
(r8) keeps 77.8%. Seeding does help: at the same search rate it beats round-robin by
4 points (r1) and 13 points (r2), and r4 keeps more than round-robin r1 at 25% more
speed. Held-out takes were not run.

**Where the rest goes (not yet diagnosed).** When a seed exists it lands on the ball
(Gate C), so the remaining 12–16% is likely frames with no seed (no other camera located
the ball: a third of near-bounce rows offline) and frames where a camera tracks the wrong
object (a quarter of crops_rr's misses, above). The split has not been measured on the
seeded runs. Neither is fixed by better crop placement.

**Decision:** seeding stays in the code as the best crop strategy so far, but does not
reach the pass mark. Next routes are in the roadmap's Phase 6 bullet.

## Where the seeded runs miss, and a lower crop cut-off (2026-12-19)

Tool: `python -m linecaller.tools.miss_split <run>` replays a crops run from its own
detections and sorts every missed moving-ball detection by cause. Full tables:
`eval/bench/miss_split.md`.

| Cause (misses of 1,980) | sd_r1 | sd_r2 | sd_r4 | sd_r1_c25 |
|---|---|---|---|---|
| Missed in total | 232 | 256 | 314 | 171 |
| Ball inside a crop, not detected | 95 | 81 | 95 | 31 |
| Tracking, ball just outside the crop | 63 | 63 | 45 | 55 |
| Tracking another object | 31 | 41 | 19 | 61 |
| Others tracking, seeder gave nothing | 27 | 56 | 102 | 23 |
| Seeds off the ball | 8 | 11 | 24 | 1 |
| No other camera tracking | 8 | 4 | 29 | 0 |

- **In-crop misses are a confidence loss, not a placement error.** Re-running the 90 at r1
  at cut-off 0.01: median confidence 0.27 on the crop against 0.56 on the full frame (fp32
  the same; crop centred on the ball 0.38). Balls that are strong on the full frame lose
  almost nothing (0.79 → 0.76). Less surrounding image, not scale, costs the confidence.
- **"Seeder gave nothing"** is mostly a pair of rays meeting outside the court or out of
  view, which cancels the single-camera seeds (r1: 16, r4: 52). Not yet fixed.
- **Just outside the crop:** the ball is 260–350 px from the track's prediction, likely
  after a bounce or hit the track did not see.

**Runs** (tuning take, full search every set; new options `--crop-conf`, `--track-start-conf`):

| Run | Moving kept | Sets/s | Crops/set | Precision | Calls (real) |
|---|---|---|---|---|---|
| sd_r1 (crop cut-off 0.45) | 88.3% | 38.8 | 4.71 | 92.5% | 53 (49) |
| **sd_r1_c25** (crops 0.25) | **91.4%** | 36.4 | 5.45 | 94.7% | 57 (54) |
| sd_r1_c25_ts (only ≥ 0.45 starts a track) | 90.8% | 37.5 | 4.93 | 94.1% | 51 (48) |

The 0.25 cut-off recovers two thirds of the in-crop misses without hurting precision, but
doubles wrong-object tracks. Stopping faint detections from starting tracks cuts those by
30% yet loses more real balls, so `--track-start-conf` stays off. Run-to-run variation has
not been measured.

**Status: paused (2026-12-19), good enough for now.** Best setting: `crops_seeded`, full
search every set, crop cut-off 0.25 (`sd_r1_c25`). Still short of Gate D (98% at ≥ 60
sets/s). Work is on branch `feat/miss-split` (not merged). Open routes, in rough order:
1. Drop tracks that do not move like a ball (speed, straight path) — wrong-object tracks.
2. Seeder: an out-of-court pair should not cancel single-camera seeds (CPU only).
3. Wider crop after a track misses a few frames — balls just outside the crop.
4. Try the 0.25 cut-off at r2/r4 for speed.
5. Fine-tune the detector on 384 px crops (SAHI-style) — the 31 in-crop misses left.
6. 60 fps re-check: no 60 fps take with play exists yet (only clips under 25 s); needs a
   new recorded session with labelled bounces. Else a faster or second GPU.

## Live calling on one half, measured on the fake live test (2026-12-22)

Phase 0 answered on the real live path (receivers, grid sync, detector, engine), with fake Pis
streaming 09-15 takes converted to 60 fps. Live calling needs 30 sets/s (every second 60 fps
slot, 3 cameras per set) and searches only the newest set when behind.

| Setting | Detector in live calling | Frames searched | Calls lost to skips |
|---|---|---|---|
| fp32, torch, one image per call (before) | 19.1 sets/s | 64–66% | 54 of 169 (11-05-57 near) |
| **fp16, torch-graph, one call per half (`live_ball_finder`)** | **28.9–29.3 sets/s** | **96.4–97.7%** | 4–15 per half |

The benchmark's one-side fp16 + graph figure was 32.9 sets/s; live runs about 10% below it
(three 60 fps streams decoded on the same CPU). Remaining gap to 30 sets/s: overlap preparing the
next images with GPU work, or MIGraphX. Full per-half results: `roadmap.md` ("Fake live test").
