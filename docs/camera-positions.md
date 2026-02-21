# Camera Positions & Court Setup Guide

This document describes the court geometry, camera placement positions, and calibration
data for the tennis line calling system. Use this as a reference when setting up cameras
on the court.

All measurements are in **meters**. Coordinates use the following convention:
- **Origin (0, 0, 0):** Center of the court (at the net, on the ground)
- **X-axis:** Sideline to sideline (positive = right when facing the "near" baseline)
- **Y-axis:** Vertical (positive = up)
- **Z-axis:** Baseline to baseline (positive = "near" side, negative = "far" side)

See also: [camera-settings.md](camera-settings.md) for sensor specs, GStreamer pipeline
settings, and encoder configuration.


## Quick Reference

Setup summary for when you're on the court:

| ID | Position         | Where to mount                                            | Height | Facing                    |
|----|------------------|-----------------------------------------------------------|--------|---------------------------|
| 0  | BASELINE_NEAR    | Centered behind near baseline, 3.65m back from the line   | 3.5m   | Toward far baseline, ~20 deg down |
| 1  | BASELINE_FAR     | Centered behind far baseline, 3.65m back from the line    | 3.5m   | Toward near baseline, ~20 deg down |
| 2  | NET_NEAR_LEFT    | Left net post, 15cm outside doubles sideline              | 1.0m   | Diagonally down the near court, ~10 deg down |
| 3  | NET_NEAR_RIGHT   | Right net post, 15cm outside doubles sideline             | 1.0m   | Diagonally down the near court, ~10 deg down |
| 4  | NET_FAR_LEFT     | Left net post, 15cm outside doubles sideline              | 1.0m   | Diagonally down the far court, ~10 deg down |
| 5  | NET_FAR_RIGHT    | Right net post, 15cm outside doubles sideline             | 1.0m   | Diagonally down the far court, ~10 deg down |

**Net camera pairing:** Cameras 2 & 4 share the left post (angled in opposite
directions). Cameras 3 & 5 share the right post.

```
                        [CAM 0] 3.5m high, 3.65m behind
                              |
        ______________________+______________________  Baseline Near
       |                                              |
       |                                              |
       |                                              |
 [2]+[4]================= NET ==================[3]+[5]  1.0m high
       |                                              |
       |                                              |
       |                                              |
       |______________________+______________________|  Baseline Far
                              |
                        [CAM 1] 3.5m high, 3.65m behind
```


## Court Geometry

Standard ITF court dimensions. Court surface: **10.97m wide x 23.77m long**.

### Court Lines

| Line             | Position          | Length / Width |
|------------------|-------------------|---------------|
| Baseline Near    | Z = +11.885       | 10.97m wide   |
| Baseline Far     | Z = -11.885       | 10.97m wide   |
| Service Line Near| Z = +6.4          | 8.23m wide    |
| Service Line Far | Z = -6.4          | 8.23m wide    |
| Center Service   | X = 0             | 12.8m long (between service lines) |
| Doubles Left     | X = +5.485        | 23.77m long   |
| Doubles Right    | X = -5.485        | 23.77m long   |
| Singles Left     | X = +4.115        | 23.77m long   |
| Singles Right    | X = -4.115        | 23.77m long   |
| Center Mark Near | X = 0, Z = +11.785| 0.1m          |
| Center Mark Far  | X = 0, Z = -11.785| 0.1m          |

### Net

- **Position:** Z = 0, Y = 0.457m (center of net mesh)
- **Height:** 0.9m
- **Width:** 10.97m (full doubles width)

### Court Diagram (Top-Down View)

```
         X- (Left)              X=0              X+ (Right)
         -5.485  -4.115          0          +4.115  +5.485
           |       |             |             |       |
           |       |             |             |       |

 Z=+11.885 +-------+-------------+-------------+-------+  Baseline Near
           |       |             |             |       |
           |       |      Center Mark          |       |
           |       |             |             |       |
           |       |             |             |       |
 Z=+6.4   |       +-------------+-------------+       |  Service Line Near
           |       |             |             |       |
           |       |             |             |       |
           |       |    Center   |             |       |
           |       |   Service   |             |       |
           |       |    Line     |             |       |
           |       |             |             |       |
 Z=0       +=======+=============+=============+=======+  NET
           |       |             |             |       |
           |       |             |             |       |
           |       |    Center   |             |       |
           |       |   Service   |             |       |
           |       |    Line     |             |       |
           |       |             |             |       |
 Z=-6.4   |       +-------------+-------------+       |  Service Line Far
           |       |             |             |       |
           |       |             |             |       |
           |       |      Center Mark          |       |
           |       |             |             |       |
 Z=-11.885 +-------+-------------+-------------+-------+  Baseline Far
           |       |             |             |       |
        Doubles Singles                    Singles  Doubles
         Left     Left                     Right    Right
```


## Camera Positions

Six cameras are used, mounted around the court. Each camera maps to an entry in
`system_config.json`.

### Summary Table

| ID | Config Position   | Location          | X      | Y   | Z      | FOV  | Resolution |
|----|-------------------|-------------------|--------|-----|--------|------|------------|
| 0  | BASELINE_NEAR     | Behind near baseline | 0    | 3.5 | +15.5  | ~75  | 1280x800   |
| 1  | BASELINE_FAR      | Behind far baseline  | 0    | 3.5 | -15.5  | ~75  | 1280x800   |
| 2  | NET_NEAR_LEFT     | Net, left side, near | -5.635| 1.0 | +0.5  | 90   | 1280x800   |
| 3  | NET_NEAR_RIGHT    | Net, right side, near| +5.635| 1.0 | +0.5  | 90   | 1280x800   |
| 4  | NET_FAR_LEFT      | Net, left side, far  | -5.635| 1.0 | -0.5  | 90   | 1280x800   |
| 5  | NET_FAR_RIGHT     | Net, right side, far | +5.635| 1.0 | -0.5  | 90   | 1280x800   |

### Camera Placement Diagram (Top-Down View)

```
                                    Z+
                                    |
                                    |

                          [CAM 0: BASELINE_NEAR]
                             (0, 3.5, +15.5)
                                    |
                                    |
              --+-------------------+-------------------+--
                |                                       |   Baseline Near
                |                                       |
                |                                       |
                |           Service Line Near           |
                |                                       |
                |                                       |
  [CAM 2]------*===============NET (Z=0)================*------[CAM 3]
  NET_NEAR_LEFT |                                       |  NET_NEAR_RIGHT
 (-5.635,1,+0.5)|                                      | (+5.635,1,+0.5)
                |                                       |
  [CAM 4]       |                                       |      [CAM 5]
  NET_FAR_LEFT  |                                       |  NET_FAR_RIGHT
 (-5.635,1,-0.5)|          Service Line Far             | (+5.635,1,-0.5)
                |                                       |
                |                                       |
                |                                       |   Baseline Far
              --+-------------------+-------------------+--
                                    |
                                    |
                          [CAM 1: BASELINE_FAR]
                             (0, 3.5, -15.5)

                                    |
                                    |
                                    Z-
```

### Camera Details

#### Camera 0 -- BASELINE_NEAR

- **Position:** (0, 3.5, +15.5) -- centered behind the near baseline, 3.65m beyond the baseline
- **Height:** 3.5m above ground
- **Orientation:** Facing toward the far baseline (negative Z direction)
- **Tilt:** ~20 degrees downward
- **FOV:** ~75 degrees (Godot default)
- **Primary coverage:** Near baseline, full court length view

#### Camera 1 -- BASELINE_FAR

- **Position:** (0, 3.5, -15.5) -- centered behind the far baseline, 3.65m beyond the baseline
- **Height:** 3.5m above ground
- **Orientation:** Facing toward the near baseline (positive Z direction)
- **Tilt:** ~20 degrees downward
- **FOV:** ~75 degrees (Godot default)
- **Primary coverage:** Far baseline, full court length view

#### Camera 2 -- NET_NEAR_LEFT

- **Position:** (-5.635, 1.0, +0.5) -- left side of the net, slightly toward the near side
- **Distance from sidelines:** 0.15m (15cm) outside the doubles sideline, 1.52m outside the singles sideline
- **Height:** 1.0m above ground
- **Orientation:** Angled to look down the near side of the court
- **Yaw:** ~58 degrees from the baseline (looking diagonally inward toward the near-side court)
- **Downward tilt:** ~10 degrees below horizontal
- **Roll:** ~8.5 degrees
- **FOV:** 90 degrees
- **Primary coverage:** Near-side sidelines and service box area

#### Camera 3 -- NET_NEAR_RIGHT

- **Position:** (+5.635, 1.0, +0.5) -- right side of the net, slightly toward the near side
- **Distance from sidelines:** 0.15m (15cm) outside the doubles sideline, 1.52m outside the singles sideline
- **Height:** 1.0m above ground
- **Orientation:** Angled to look down the near side of the court
- **Yaw:** ~58 degrees from the baseline (looking diagonally inward toward the near-side court)
- **Downward tilt:** ~10 degrees below horizontal
- **Roll:** ~8.5 degrees
- **FOV:** 90 degrees
- **Primary coverage:** Near-side sidelines and service box area

#### Camera 4 -- NET_FAR_LEFT

- **Position:** (-5.635, 1.0, -0.5) -- left side of the net, slightly toward the far side
- **Distance from sidelines:** 0.15m (15cm) outside the doubles sideline, 1.52m outside the singles sideline
- **Height:** 1.0m above ground
- **Orientation:** Angled to look down the far side of the court
- **Yaw:** ~58 degrees from the baseline (looking diagonally inward toward the far-side court)
- **Downward tilt:** ~10 degrees below horizontal
- **Roll:** ~8.5 degrees
- **FOV:** 90 degrees
- **Primary coverage:** Far-side sidelines and service box area

#### Camera 5 -- NET_FAR_RIGHT

- **Position:** (+5.635, 1.0, -0.5) -- right side of the net, slightly toward the far side
- **Distance from sidelines:** 0.15m (15cm) outside the doubles sideline, 1.52m outside the singles sideline
- **Height:** 1.0m above ground
- **Orientation:** Angled to look down the far side of the court
- **Yaw:** ~58 degrees from the baseline (looking diagonally inward toward the far-side court)
- **Downward tilt:** ~10 degrees below horizontal
- **Roll:** ~8.5 degrees
- **FOV:** 90 degrees
- **Primary coverage:** Far-side sidelines and service box area

### Mounting Notes

- **Baseline cameras** are mounted high (3.5m) and far back (3.65m behind the baseline)
  to get a full-court overhead-ish view.
- **Net cameras** are mounted low (1.0m) at the net posts (X = +/-5.635, which is ~15cm
  outside the doubles sideline). They are offset 0.5m forward/backward from the net to
  look down their respective half of the court.
- Net cameras are paired: left-near + left-far share the same X position (same physical
  post), just angled in opposite directions. Same for right-near + right-far.

