# Where the seeded runs miss (tuning take 10-58-29)

`python -m linecaller.tools.miss_split sd_r1 sd_r2 sd_r4`. Misses are the live run's moving-ball
detections near bounces not kept (as `score` counts them); the cause comes from replaying the
strategy on its own recorded detections (crops placed within ~1.5% of live, so causes are
approximate).

| cause | sd_r1 | sd_r2 | sd_r4 |
|---|---|---|---|
| missed (of 1,980) | 232 | 256 | 314 |
| ball inside a crop, not detected (track / seed / full) | 95 (41%) | 81 (32%) | 95 (30%) |
| tracking, ball just outside the crop (< 1 crop away) | 63 (27%) | 63 (25%) | 45 (14%) |
| tracking another object | 31 (13%) | 41 (16%) | 19 (6%) |
| seeds placed, none on the ball | 8 (3%) | 11 (4%) | 24 (8%) |
| others tracking, seeder gave nothing | 27 (12%) | 56 (22%) | 102 (32%) |
| no other camera tracking | 8 (3%) | 4 (2%) | 29 (9%) |

Notes (sd_r1 unless stated):
- In-crop misses: the ball sits well inside the crop (median 143 px from its edge) and the run has
  no detection at all on that camera and frame in 68 of 90. The 384 px crop detector misses balls
  the 1280 px full frame finds; not a position-tolerance artefact (1 of 90 had a detection within 12 px).
- Just outside the crop: the ball is 260–350 px (median 300) from the track's predicted position.
- Seeder gave nothing: mostly (16 of 27 at r1, 52 of 102 at r4) another camera *was* tracking the
  ball, but some pair of rays agreed on a point outside the court box or out of view, and that
  turns off the single-ray seeds. The rest: a single ray too long for 3 crops.

## Crop-detector probe (sd_r1, the 90 in-crop track/seed misses)

Each missed ball's frame decoded again and run through the detector at conf 0.01; best confidence
within 12 px of the ball. Control: 200 random kept in-crop balls.

| | reference (full, live) | crop fp16 | crop fp32 | crop centred on ball | full 1280 fp16 |
|---|---|---|---|---|---|
| missed: median conf | 0.56 | 0.27 | 0.27 | 0.38 | 0.56 |
| missed: >= 0.45 / 0.25 / 0.10 | 100% | 7 / 52 / 79% | 7 / 52 / 79% | 34 / 67 / 83% | 100% |
| kept: median conf | 0.79 | 0.76 | 0.76 | 0.74 | 0.79 |

- The misses are weak balls: full-frame confidence median 0.56, just over the 0.45 threshold.
  On a 384 px crop the same ball scores about 0.3 lower and falls under it. Strong balls lose
  almost nothing (0.79 → 0.76).
- Not fp16: fp32 crops score the same. Full frames at fp16 match the reference.
- Centring the crop on the ball helps a little (34% clear 0.45), so less context costs confidence.
- A crop threshold of 0.25 would recover about half (≈47 of 232 sd_r1 misses → ≈ 90.7% kept),
  0.10 about 79% (≈ 91.9%), before counting any new false detections.

## Crop cut-off 0.25 (sd_r1_c25; full frames stay at 0.45)

| run | moving kept | sets/s | crops/set | precision | calls (real bounces kept) |
|---|---|---|---|---|---|
| sd_r1 | 88.3% (232 missed) | 38.8 | 4.71 | 92.5% (49/53) | 49 (96.1%) |
| **sd_r1_c25** | **91.4% (171 missed)** | 36.4 | 5.45 | **94.7% (54/57)** | 54 (96.4%) |

Misses by cause, sd_r1 → sd_r1_c25: in a crop, not detected 95 → 31; tracking, ball just outside
the crop 63 → 55; tracking another object 31 → 61 (24 on camera 5); seeder gave nothing 27 → 23;
seeds off the ball 8 → 1; no camera tracking 8 → 0. The replay now matches live within 0.3%.
The lower cut-off recovers two thirds of the in-crop misses and does not hurt precision, but the
extra faint detections start more tracks on other objects, which costs speed and some misses.

## Faint detections may not start a track (sd_r1_c25_ts: --track-start-conf 0.45)

| run | moving kept | sets/s | crops/set | precision | calls (real bounces kept) |
|---|---|---|---|---|---|
| sd_r1_c25 | 91.4% (171 missed) | 36.4 | 5.45 | 94.7% (54/57) | 54 (96.4%) |
| sd_r1_c25_ts | 90.8% (183 missed) | 37.5 | 4.93 | 94.1% (48/51) | 48 (94.1%) |

Misses, c25 → c25_ts: tracking another object 61 → 43; tracking, ball just outside the crop
55 → 72; in a crop, not detected 31 → 38. Fewer wrong-object tracks and ~3% faster, but a faint
ball can no longer start its own track, so tracks pick the ball up later and 6 fewer calls are
made. Not adopted: the option stays off by default.
