# Seed coverage: 2026-09-15/10-58-29 (crop 384, max crops 3)

Poses (f, centre x h z, plane median px): 0: 714, [0.1, 2.97, 16.48], 2.4; 1: 774, [6.01, 1.03, 0.02], 12.6; 2: 736, [-6.16, 0.94, 0.17], 13.2; 3: 770, [5.87, 0.99, -0.19], 15.0; 4: 781, [-6.11, 0.9, -0.23], 1.7; 5: 712, [0.03, 2.96, -16.47], 1.8

## Near labelled bounces (±5 frames) — Gate C

| cam | rows | tri covered | ray covered | none | median seeds | gate |
|---|---|---|---|---|---|---|
| 0 | 274 | 97.6% (163/167) | 92.2% (83/90) | 17 | 1 | pass |
| 1 | 296 | 99.2% (119/120) | 93.0% (120/129) | 47 | 1 | pass |
| 2 | 312 | 100.0% (125/125) | 93.3% (56/60) | 127 | 1 | pass |
| 3 | 412 | 98.9% (90/91) | 95.9% (188/196) | 125 | 1 | pass |
| 4 | 491 | 96.7% (89/92) | 96.9% (125/129) | 270 | 0 | pass |
| 5 | 171 | 98.9% (88/89) | 96.8% (60/62) | 20 | 1 | pass |
| all | 1956 | 98.5% (674/684) | 94.9% (632/666) | 606 | 1 | – |

## All moving detections

| cam | rows | tri covered | ray covered | none | median seeds | gate |
|---|---|---|---|---|---|---|
| 0 | 2957 | 97.8% (1719/1757) | 96.4% (989/1026) | 174 | 1 | pass |
| 1 | 2848 | 98.5% (1441/1463) | 97.8% (933/954) | 431 | 1 | pass |
| 2 | 3109 | 96.9% (1489/1536) | 93.8% (575/613) | 960 | 1 | pass |
| 3 | 2166 | 97.5% (556/570) | 98.0% (770/786) | 810 | 1 | pass |
| 4 | 2552 | 98.3% (586/596) | 93.5% (464/496) | 1460 | 0 | pass |
| 5 | 979 | 95.8% (564/589) | 96.3% (315/327) | 63 | 1 | pass |
| all | 14611 | 97.6% (6355/6511) | 96.3% (4046/4202) | 3898 | 1 | – |

Gate C: PASS

## Before the reference fix (static rule only)

Gate C failed on cameras 0, 3, 4, 5 (camera 5: 48.8% triangulated). The diagnosis below found the cause: 'moving' reference rows on recurring false-detection spots. `moving_reference` now also drops spots that recur on >= 40 frames outside ±0.5 s (`recurring_mask`).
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
