"""Synthetic takes for replay tests, and their reference through the full batch chain."""

from pathlib import Path

import numpy as np
import pandas as pd

from linecaller.calls import call_lines, clean_rallies
from linecaller.core import match_settings as ms
from linecaller.core import schema
from linecaller.core.calibration import CameraCalibration, save_calibration
from linecaller.core.timebase import TUNED_FPS


def make_cal(cam):
    """Court (x, z) metres -> image (50x + 640, 50z + 360) px; same mapping on every camera."""
    H = np.array([[50.0, 0, 640.0], [0, 50.0, 360.0], [0, 0, 1.0]])
    return CameraCalibration(cam, (1280, 720), H, 0.0, 0.0, (640, 360), 0.5, [], ["k1"], [], [])


def ball_v(f, bounces, v_floor=600.0, k=0.1, lead=45.0):
    """Image v of a ball bouncing at the given frames: parabolic arcs between floor contacts."""
    contacts = [bounces[0] - lead] + list(bounces) + [bounces[-1] + lead]
    v = np.full(len(f), np.nan)
    for a, b in zip(contacts, contacts[1:]):
        m = (f >= a) & (f < b)
        v[m] = v_floor - k * (f[m] - a) * (b - f[m])
    return v


def fast_rally_dets(
    cams=(0, 1), frames=range(0, 120), bounces_at=(40.4, 85.6), du=10.0, u0=100.0, seen_from=None, seed=0
):
    """Raw detections (kind det) of one fast ball bouncing at bounces_at, on every camera.
    seen_from: {cam: first frame that camera sees the ball}."""
    rng = np.random.default_rng(seed)
    f = np.asarray(list(frames), float)
    v = ball_v(f, bounces_at)
    rows = []
    for c in cams:
        first = (seen_from or {}).get(c, -np.inf)
        for fi, vi in zip(f, v):
            if fi < first or np.isnan(vi):
                continue
            rows.append(
                (
                    c,
                    int(fi),
                    "det",
                    round(u0 + du * fi + rng.normal(0, 0.3), 1),
                    round(vi + rng.normal(0, 0.3), 1),
                    0.9,
                    "",
                )
            )
    return pd.DataFrame(rows, columns=schema.names(schema.DETECTIONS))


def frames_of(dets):
    """{frame: {cam: [(cx, cy, conf)]}} from detection rows."""
    out = {}
    for c, f, x, y, p in dets[["camera_id", "frame", "cx", "cy", "conf"]].itertuples(index=False):
        out.setdefault(int(f), {}).setdefault(int(c), []).append((float(x), float(y), float(p)))
    return out


def batch_reference(tmpdir, dets, cams_calibrated, camera_moves=None, fps=TUNED_FPS, n_frames=None):
    """Run clean_rallies' functions and call_lines.run on dets; return calls.csv as a DataFrame."""
    take, calib = Path(tmpdir) / "take", Path(tmpdir) / "calib"
    (take / "analysis").mkdir(parents=True, exist_ok=True)
    calib.mkdir(exist_ok=True)
    det = dets[dets.kind == "det"].copy()
    n_frames = n_frames or int(dets.frame.max()) + 1
    cams = sorted(det.camera_id.unique())
    det["static"] = False
    for c in cams:
        m = det.camera_id == c
        det.loc[m, "static"] = clean_rallies.static_mask(det[m], fps)
    mov = det[~det.static].drop(columns="static")
    mov.to_csv(take / "analysis/moving.csv", index=False)
    seen = np.zeros((len(cams), n_frames), bool)
    for i, c in enumerate(cams):
        ff = [f for f in clean_rallies.fast_frames(mov[mov.camera_id == c], fps) if f < n_frames]
        seen[i, ff] = True
    rallies = clean_rallies.find_rallies(seen, fps)
    clean_rallies.write_rallies(
        rallies, [(cams, seen[:, s:e].mean(1)) for s, e in rallies], take / "analysis/rallies.csv", fps
    )
    if camera_moves:
        ms.update_take(take, camera_moves={str(k): v for k, v in camera_moves.items()})
    for c in cams_calibrated:
        save_calibration(make_cal(c), calib / f"cam{c}.json")
    call_lines.run(take, calib, mode="singles", fps=fps)
    return schema.read_calls(take / "analysis/calls.csv"), rallies
