# Speed benchmark (2026-12-18)

Can the ball detector keep up with six cameras at 60 fps on this box, without losing
line calls? Plan: `docs/superpowers/plans/2026-12-18-speed-benchmark.md`. Tool:
`python -m linecaller.tools.speed_bench` (`micro`, `run`, `score`).

**Answer: not yet.** Ball-centred crops are fast enough (63–75 frame sets/s against the
60 needed), but none of the 21 settings tried keeps enough detections: they make 33–48
calls where full frames make 62 on the tuning take. Full frames keep every detection but
run at 21 sets/s. Phase 6 does not start from any of these settings; see "Next options".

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

