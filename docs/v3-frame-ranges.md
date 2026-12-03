# v3 Dataset Frame Range Specification

## Comparison: Recommended vs Provided Frame Ranges

| Camera | Recommended (2,000/cam) | v2 (have) | New from ranges | **Total possible** | vs target | Status |
|---|---|---|---|---|---|---|
| BASELINE_NEAR | 2,000 | 726 | 3,744 | **4,470** | +2,470 (223%) | over |
| NET_NEAR_LEFT | 2,000 | 737 | 5,662 | **6,399** | +4,399 (320%) | over |
| NET_NEAR_RIGHT | 2,000 | 766 | 3,679 | **4,445** | +2,445 (222%) | over |
| NET_FAR_LEFT | 2,000 | 0 | 4,479 | **4,479** | +2,479 (224%) | over |
| NET_FAR_RIGHT | 2,000 | 0 | 5,330 | **5,330** | +3,330 (267%) | over |
| BASELINE_FAR | 2,000 | 0 | 4,484 | **4,484** | +2,484 (224%) | over |
| **Positive total** | **12,000** | **2,229** | **27,378** | **29,607** | +17,607 (247%) | over |

**Verdict:** Surplus of +17,607 imgs (247% of recommendation). Smart sampling recommended.

## Per-Camera Frame Ranges (all from 2026-05-19, camera 14-57-54)

### BASELINE_NEAR (3,744 imgs from 7 ranges)

| Range | Frames |
|---|---|
| 6218-6250 | 33 |
| 6378-7653 | 1,276 |
| 7840-8078 | 239 |
| 8217-8574 | 358 |
| 8956-9856 | 901 |
| 11672-12229 | 558 |
| 12740-13118 | 379 |
| **subtotal** | **3,744** |

### NET_NEAR_LEFT (5,662 imgs from 5 ranges)

| Range | Frames |
|---|---|
| 653-910 | 258 |
| 8957-10040 | 1,084 |
| 11646-12225 | 580 |
| 12439-13232 | 794 |
| 13911-16856 | 2,946 |
| **subtotal** | **5,662** |

### NET_NEAR_RIGHT (3,679 imgs from 17 ranges)

| Range | Frames |
|---|---|
| 1351-1695 | 345 |
| 2950-2990 | 41 |
| 3052-3099 | 48 |
| 3176-3222 | 47 |
| 3283-3319 | 37 |
| 13980-16335 | 2,356 |
| 20961-20994 | 34 |
| 21045-21080 | 36 |
| 21142-21184 | 43 |
| 21248-21289 | 42 |
| 21349-21384 | 36 |
| 21441-21899 | 459 |
| 22102-22139 | 38 |
| 33660-33693 | 34 |
| 34569-34587 | 19 |
| 35569-35599 | 31 |
| 35767-35799 | 33 |
| **subtotal** | **3,679** |

### NET_FAR_LEFT (4,479 imgs from 5 ranges)

| Range | Frames |
|---|---|
| 816-1961 | 1,146 |
| 4407-5805 | 1,399 |
| 6151-6205 | 55 |
| 6404-7698 | 1,295 |
| 11700-12283 | 584 |
| **subtotal** | **4,479** |

### NET_FAR_RIGHT (5,330 imgs from 6 ranges)

| Range | Frames |
|---|---|
| 440-1539 | 1,100 |
| 8973-9917 | 945 |
| 17943-18895 | 953 |
| 19086-19773 | 688 |
| 19970-20088 | 119 |
| 20338-21862 | 1,525 |
| **subtotal** | **5,330** |

### BASELINE_FAR (4,484 imgs from 5 ranges)

| Range | Frames |
|---|---|
| 5533-5795 | 263 |
| 6165-6191 | 27 |
| 6414-7698 | 1,285 |
| 8985-10098 | 1,114 |
| 13937-15731 | 1,795 |
| **subtotal** | **4,484** |

## Totals

| Metric | Value |
|---|---|
| Total ranges | 45 |
| Total new imgs (positive) | 27,378 |
| v2 imgs (already labeled) | 2,229 |
| Grand total positive | 29,607 |
| Background imgs (10%) | ~2,960 |
| v3 total estimate | ~32,570 |

## Balance Check

| Group | Min | Max | Spread |
|---|---|---|---|
| All 6 cameras | 4,445 | 6,399 | 1.4x |
| Nearside (3 cams) | 4,445 | 6,399 | 1.4x |
| Farside (3 cams) | 4,479 | 5,330 | 1.2x |

Well-balanced. No downsampling required for the per-camera totals.

## Source

- All new imgs from `recordings/2026-05-19/14-57-54/`
- 6 cameras, 1 session (14-57-54)
- Videos at 90fps, 1280x720 monochrome
- Frame ranges are 0-indexed

## Status

Extracted. 27,378 new imgs + 2,229 v2 imgs = 29,607 total in `models/ball_detection/datasets/raw_frames_yolo_v3/`.

**Extraction tools:**
- Config: `models/ball_detection/scripts/frame_ranges.json`
- Script: `models/ball_detection/scripts/extract_frame_ranges.py`
- Time: 102.5s for 27,378 imgs (6 cameras, 45 ranges)
- No YOLO inference, pure OpenCV frame seek

**Filename convention:** `{session}_frame_{NNNN:04d}.jpg`
