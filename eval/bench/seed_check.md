# Seed coverage: 2026-09-15/10-58-29 (crop 384, max crops 3)

Poses (f, centre x h z, plane median px): 0: 714, [0.1, 2.97, 16.48], 2.4; 1: 774, [6.01, 1.03, 0.02], 12.6; 2: 736, [-6.16, 0.94, 0.17], 13.2; 3: 770, [5.87, 0.99, -0.19], 15.0; 4: 781, [-6.11, 0.9, -0.23], 1.7; 5: 712, [0.03, 2.96, -16.47], 1.8

## Near labelled bounces (±5 frames) — Gate C

| cam | rows | tri covered | ray covered | none | median seeds | gate |
|---|---|---|---|---|---|---|
| 0 | 381 | 77.4% (185/239) | 78.3% (101/129) | 13 | 1 | FAIL |
| 1 | 470 | 95.7% (132/138) | 88.6% (140/158) | 174 | 1 | pass |
| 2 | 349 | 97.7% (130/133) | 85.7% (72/84) | 132 | 1 | pass |
| 3 | 421 | 92.3% (96/104) | 92.4% (183/198) | 119 | 1 | FAIL |
| 4 | 559 | 94.0% (94/100) | 85.5% (177/207) | 252 | 1 | FAIL |
| 5 | 385 | 48.8% (104/213) | 56.6% (86/152) | 20 | 1 | FAIL |
| all | 2565 | 79.9% (741/927) | 81.8% (759/928) | 710 | 1 | – |

## All moving detections

| cam | rows | tri covered | ray covered | none | median seeds | gate |
|---|---|---|---|---|---|---|
| 0 | 4222 | 84.1% (1929/2294) | 83.5% (1440/1725) | 203 | 1 | FAIL |
| 1 | 4485 | 87.8% (1572/1790) | 87.4% (1266/1449) | 1246 | 1 | FAIL |
| 2 | 3404 | 94.7% (1541/1627) | 88.4% (686/776) | 1001 | 1 | FAIL |
| 3 | 2263 | 91.2% (580/636) | 87.4% (770/881) | 746 | 1 | FAIL |
| 4 | 2890 | 94.6% (615/650) | 85.4% (704/824) | 1416 | 1 | FAIL |
| 5 | 2839 | 41.6% (706/1696) | 58.4% (612/1048) | 95 | 1 | FAIL |
| all | 20103 | 79.9% (6943/8693) | 81.7% (5478/6703) | 4707 | 1 | – |

Gate C: FAIL

## Diagnosis (2026-12-18)

Triangulated-seed error (px from the camera's nearest moving detection, offset 0):

| target | median | p90 | within 192 px |
|---|---|---|---|
| 0 | 7 | 234 | 87% |
| 1 | 10 | 42 | 97% |
| 2 | 9 | 27 | 98% |
| 3 | 9 | 119 | 92% |
| 4 | 9 | 65 | 95% |
| 5 | 313 | 660 | 43% |

- Not frame alignment: camera 0 is best at offset 0; camera 5 stays at ~300 px for offsets −30..+30.
- Not camera 5's pose: its error does not move across focal lengths 450–1100 or either IPPE solution.
- Camera 5 by triangulating pair: far-half pairs (3+4, 0+3, 0+4) land at median 1–6 px; near-half pairs (0+1, 0+2, 1+2) land ~350 px off in a constant direction. The same near-half points land correctly in cameras 0, 1 and 2.
- Cause: with the ball in the near half, camera 5 should see it at about (510, 51), the top of its image; its "moving" detections on those frames sit at a fixed spot around (834, 168) plus scatter. They are false detections that pass the static rule (`static_mask`), not the ball. Camera 5's gate figure measures the reference, not the seeding.
- Camera 0's misses are a tail, not an offset: far-half pairs land at median 0–2 px, but a ball 25 m away triangulates with more depth error and wrong-object pairs.
