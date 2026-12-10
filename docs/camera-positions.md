# Camera Positions & Court Setup Guide

Court geometry, camera placement and coordinate convention for the line calling system.
Use it as a reference when setting up cameras on the court.

All measurements are in **metres**. Court coordinates (as used by `linecaller/core/court.py`,
the calibration, and the app's court map):
- **Origin (0, 0, 0):** centre of the court, at the net, on the ground.
- **X-axis:** sideline to sideline. **Seen from behind the near baseline, looking at the
  court, +X is on the LEFT** and −X on the right.
- **Y-axis:** vertical (positive = up).
- **Z-axis:** baseline to baseline (positive = "near" side, negative = "far" side).

"Left" and "right" in camera names (`NET_NEAR_LEFT` etc.) use the same viewpoint: standing
behind the near baseline. So the LEFT cameras sit at +X.

Camera identity (id, position name, Pi hostname, stream port) lives in `cameras.json`;
`system_config.json` is the legacy format still read by the C++ camera app.

See also: [camera-settings.md](camera-settings.md) for sensor specs, GStreamer pipeline
settings and encoder configuration.


## Quick Reference

Setup summary for when you're on the court:

| ID | Position       | Where to mount                                        | Height | Lens | Facing |
|----|----------------|-------------------------------------------------------|--------|------|--------|
| 0  | BASELINE_NEAR  | Centred behind the near baseline, ~3.5–6 m back        | ~3 m   | 135° | Toward the far baseline, tilted down |
| 1  | NET_NEAR_LEFT  | Left net post (+X), just outside the doubles sideline  | ~1 m   | 90°  | Diagonally down the near court, slightly down |
| 2  | NET_NEAR_RIGHT | Right net post (−X), just outside the doubles sideline | ~1 m   | 90°  | Diagonally down the near court, slightly down |
| 3  | NET_FAR_LEFT   | Left net post (+X), just outside the doubles sideline  | ~1 m   | 90°  | Diagonally down the far court, slightly down |
| 4  | NET_FAR_RIGHT  | Right net post (−X), just outside the doubles sideline | ~1 m   | 90°  | Diagonally down the far court, slightly down |
| 5  | BASELINE_FAR   | Centred behind the far baseline, ~3–3.5 m back         | ~3 m   | 135° | Toward the near baseline, tilted down |

**Net camera pairing:** cameras 1 & 3 share the left post (angled in opposite
directions); cameras 2 & 4 share the right post.

Streams are 1280×720 (the OV9281's native 1280×800, cropped by 40 lines).

```
   Seen from behind the near baseline (the app's court map uses the same view)

                         [CAM 5]  behind far baseline, ~3 m high
                               |
        +X (left)  ____________+____________  −X (right)    Baseline Far  (Z = −11.885)
                  |                         |
                  |                         |
          [1]+[3] |========== NET ==========| [2]+[4]       Net (Z = 0), cams ~1 m high
                  |                         |
                  |                         |
                  |____________+____________|               Baseline Near (Z = +11.885)
                               |
                         [CAM 0]  behind near baseline, ~3 m high
```


## Court Geometry

Standard ITF court dimensions. Court surface: **10.97 m wide × 23.77 m long**.
Values match `linecaller/core/court.py`.

### Court Lines

| Line              | Position           | Length / Width |
|-------------------|--------------------|----------------|
| Baseline Near     | Z = +11.885        | 10.97 m wide   |
| Baseline Far      | Z = −11.885        | 10.97 m wide   |
| Service Line Near | Z = +6.4           | 8.23 m wide    |
| Service Line Far  | Z = −6.4           | 8.23 m wide    |
| Centre Service    | X = 0              | 12.8 m long (between service lines) |
| Doubles Left      | X = +5.485         | 23.77 m long   |
| Doubles Right     | X = −5.485         | 23.77 m long   |
| Singles Left      | X = +4.115         | 23.77 m long   |
| Singles Right     | X = −4.115         | 23.77 m long   |
| Centre Mark Near  | X = 0, Z = +11.785 | 0.1 m          |
| Centre Mark Far   | X = 0, Z = −11.785 | 0.1 m          |

### Net

- **Position:** Z = 0
- **Height:** 0.914 m at the centre, 1.07 m at the posts
- **Width:** 10.97 m (full doubles width)

### Court Diagram (Top-Down, seen from behind the near baseline)

```
         X+ (Left)              X=0              X− (Right)
         +5.485  +4.115          0          −4.115  −5.485
           |       |             |             |       |

 Z=−11.885 +-------+-------------+-------------+-------+  Baseline Far
           |       |      Centre Mark          |       |
           |       |             |             |       |
 Z=−6.4    |       +-------------+-------------+       |  Service Line Far
           |       |             |             |       |
           |       |    Centre Service Line    |       |
           |       |             |             |       |
 Z=0       +=======+=============+=============+=======+  NET
           |       |             |             |       |
           |       |    Centre Service Line    |       |
           |       |             |             |       |
 Z=+6.4    |       +-------------+-------------+       |  Service Line Near
           |       |             |             |       |
           |       |      Centre Mark          |       |
 Z=+11.885 +-------+-------------+-------------+-------+  Baseline Near

        Doubles Singles                    Singles  Doubles
         Left     Left                     Right    Right
```


## Camera Positions

### Summary Table

Approximate positions, estimated from the 2026-09-15 court calibration (each camera's
court-to-image homography decomposed with an estimated focal length, so treat them as
±1 m). The system itself does not use these numbers: each camera is calibrated by
clicking court points, which maps its picture onto the court plane directly.

| ID | Position       | X      | Y (height) | Z      | Lens |
|----|----------------|--------|------------|--------|------|
| 0  | BASELINE_NEAR  | 0      | ~2.9       | ~+18   | 135° |
| 1  | NET_NEAR_LEFT  | ~+6.4  | ~1.0       | ~+0.1  | 90°  |
| 2  | NET_NEAR_RIGHT | ~−5.7  | ~0.9       | ~+0.1  | 90°  |
| 3  | NET_FAR_LEFT   | ~+5.3  | ~0.9       | ~−0.2  | 90°  |
| 4  | NET_FAR_RIGHT  | ~−6.1  | ~0.9       | ~−0.2  | 90°  |
| 5  | BASELINE_FAR   | 0      | ~3.0       | ~−14.8 | 135° |

The original mounting plan was: baseline cameras 3.5 m high and 3.65 m behind the
baseline (Z = ±15.5); net cameras 1.0 m high at X = ±5.635 (15 cm outside the doubles
sideline), 0.5 m either side of the net. On the 2026-09-15 rig the net cameras ended up
closer to the net and the baseline cameras a little lower.

### Coverage

- **Cameras 0 and 5 (baseline):** a full-length view of the court from each end;
  each mainly calls its own half's baseline and sidelines.
- **Cameras 1 and 2 (net, near):** look diagonally down the near half; they cover the
  near sidelines and service boxes.
- **Cameras 3 and 4 (net, far):** the same for the far half.

Which half a camera judges comes from its position name (`linecaller/core/rig.py`):
`*_NEAR*` cameras judge the near half, `*_FAR*` cameras the far half.

### Mounting Notes

- **Baseline cameras** are mounted high and well back to see the whole court; the
  135° lenses are what make the full width fit at that distance.
- **Net cameras** are mounted low (~1 m) at the net posts, just outside the doubles
  sideline, each angled down its own half.
- After moving or knocking any camera, recalibrate it (Calibrate screen in the app, or
  `linecaller/tools/calibrate_court.py`); a moved camera with an old calibration gives
  wrong calls. A known mid-take bump can be recorded in the take's `take.json`.
