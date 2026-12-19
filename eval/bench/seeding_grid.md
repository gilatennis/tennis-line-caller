# Cross-camera seeding grid (tuning take 10-58-29, 2026-12-18)

crops_seeded, --fp16 --crop 384, max seed crops 3/camera, 6/set. Moving kept uses the cleaned reference (static + recurring-spot rule). Round-robin figures are the earlier runs rescored on the same reference (eval/bench/moving_rescore.md).

| full search every | seeded sets/s | p50 / p95 ms | crops/set (seeds) | moving kept | calls (precision, real kept) | round-robin same search: sets/s, moving kept |
|---|---|---|---|---|---|---|
| 1 | 38.8 | 25.8 / 30.2 | 4.71 (1.27) | 88.3% | 49 (92.5%, 96.1%) | 45.6, 83.9% |
| 2 | 48.8 | 19.6 / 29.1 | 4.73 (1.41) | 87.1% | 46 (92.0%, 95.8%) | 63.1, 74.4% |
| 4 | 57.2 | 16.7 / 27.7 | 4.63 (1.48) | 84.1% | 45 (91.8%, 97.8%) | – |
| 8 | 66.0 | 16.0 / 26.2 | 4.18 (1.30) | 77.8% | 41 (91.1%, 100%) | – |
| 4, --seed-tracked (sd_r4_st) | 51.4 | 18.6 / 30.3 | 5.34 (1.83) | 86.0% | 52 (92.9%, 100%) | – |

Full frames (1280): 21.3 sets/s, 99.9% moving kept, 62 calls.

Gate D: FAIL — no setting reaches 98% moving kept. Seeding lifts every-2nd-set search from 74.4% to 87.1% and keeps 84% at every 4th set (57 sets/s), but the remaining ~12–16% is likely not seeding geometry (Gate C covers 97–100% when seeded; the miss split is not measured): see docs/speed-benchmark.md, "Cross-camera seeding".

## One side (cameras 0, 1, 2), full search every set

| run | sets/s | p50 / p95 ms | crops/set (seeds) | moving kept |
|---|---|---|---|---|
| sd_side_r1 (seeded) | 61.8 | 17.9 / 22.6 | 3.33 (0.48) | 90.1% (772/857) |
| side_rr_c384_r1 (round-robin) | 68.4 | 16.1 / – | – | 89.6% (768/857) |
| side_full (1280) | 32.9 | 30.3 / – | – | 100.0% |

Seeding adds 0.5 points on one side for ~10% less speed: with three cameras, seeds are rare (0.48 per set). Calls n/a on a camera subset.
