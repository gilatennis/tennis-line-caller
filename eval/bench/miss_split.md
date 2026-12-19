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
