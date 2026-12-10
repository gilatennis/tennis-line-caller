"""Render a line-call demo video: 6 camera tiles + top-down bounce map.

render_demo.py <date>/<time> [--start F] [--end F]  ->  analysis/demo.mp4
"""

import argparse
from pathlib import Path

import cv2
import numpy as np
import pandas as pd

from linecaller.core import court, rig, schema
from linecaller.core.calibration import court_to_image, load_calibration
from linecaller.core.court_draw import draw_court_overlay
from linecaller.core.timebase import scale_count, take_fps
from linecaller.paths import REPO_ROOT as ROOT

TILE_W, TILE_H = 480, 270
MAP_W, MAP_H = 300, 540
OUT_W, OUT_H = 3 * TILE_W + MAP_W, 2 * TILE_H
MARKER_FRAMES = 30  # 1 s at 30 fps; scaled to the take's fps
SRC_W = 1280
SCALE = TILE_W / SRC_W
GREEN, RED, YELLOW = (0, 200, 0), (0, 0, 255), (0, 255, 255)
FONT = cv2.FONT_HERSHEY_SIMPLEX


def _open(take, cam, start):
    paths = sorted(take.glob(f"camera_{cam}_*.mp4"))
    if not paths:
        return None
    cap = cv2.VideoCapture(str(paths[0]))
    if not cap.isOpened():
        return None
    if start > 0:
        cap.set(cv2.CAP_PROP_POS_FRAMES, start)
    return cap


def _line_overlay(cal):
    """(mask, bgr) at tile resolution of court lines for this camera."""
    full = draw_court_overlay(np.zeros((720, SRC_W, 3), np.uint8), cal, show_clicks=False)
    small = cv2.resize(full, (TILE_W, TILE_H), interpolation=cv2.INTER_AREA)
    return small.any(axis=2), small


class MapPanel:
    PAD_TOP = 40
    SC = 18.0

    def __init__(self):
        self.base = np.full((MAP_H, MAP_W, 3), 255, np.uint8)
        self.cx, self.cy = MAP_W / 2, self.PAD_TOP + (MAP_H - self.PAD_TOP - 30) / 2
        for (x0, z0), (x1, z1) in court.LINES.values():
            cv2.line(self.base, self._p(x0, z0), self._p(x1, z1), (0, 0, 0), 1, cv2.LINE_AA)
        D = court.DOUBLES_HALF_WIDTH + 0.5
        cv2.line(self.base, self._p(-D, 0), self._p(D, 0), (110, 110, 110), 3)
        cv2.putText(self.base, "far (Z-)", (4, self.PAD_TOP + 8), FONT, 0.35, (0, 0, 0), 1)
        cv2.putText(self.base, "near (Z+)", (4, MAP_H - 36), FONT, 0.35, (0, 0, 0), 1)
        cv2.putText(self.base, "circle=multi-cam  square=single cam", (4, MAP_H - 54), FONT, 0.33, (0, 0, 0), 1)
        cv2.putText(self.base, "hollow=suspect  grey=per-cam spokes", (4, MAP_H - 44), FONT, 0.33, (0, 0, 0), 1)
        cv2.putText(self.base, "near/far halves use", (4, MAP_H - 18), FONT, 0.38, (0, 0, 0), 1)
        cv2.putText(self.base, "separate clocks", (4, MAP_H - 5), FONT, 0.38, (0, 0, 0), 1)

    def _p(self, x, z):
        return int(round(self.cx - x * self.SC)), int(round(self.cy + z * self.SC))  # X+ left (cam0 view)

    def add(self, canvas, x, z, call, suspect, spokes=(), single=False):
        for sx, sz in spokes:
            cv2.line(canvas, self._p(x, z), self._p(sx, sz), (190, 190, 190), 1, cv2.LINE_AA)
        col = GREEN if call == "IN" else RED
        if single:  # no cross-check: square marker instead of circle
            px_, py_ = self._p(x, z)
            cv2.rectangle(canvas, (px_ - 4, py_ - 4), (px_ + 4, py_ + 4), col, 1 if suspect else -1)
        else:
            cv2.circle(canvas, self._p(x, z), 4, col, 1 if suspect else -1, cv2.LINE_AA)

    def header(self, canvas, frame, fps):
        cv2.putText(canvas, f"frame {frame}", (6, 16), FONT, 0.5, (0, 0, 0), 1, cv2.LINE_AA)
        cv2.putText(canvas, f"t = {frame / fps:.2f} s", (6, 34), FONT, 0.5, (0, 0, 0), 1, cv2.LINE_AA)


def _events(take, cals):
    p = take / "analysis/calls.csv"
    if not p.exists():
        return []
    out = []
    for r in schema.read_calls(p).itertuples(index=False):
        d = r._asdict()
        t = d["t"]
        if t != t:
            continue
        cams = [int(c) for c in str(d["cams"]).split()] if isinstance(d["cams"], str) else []
        pts, cam_xz = {}, {}
        for cam in rig.load_rig().ids:
            x, z = d.get(f"x_cam{cam}", np.nan), d.get(f"z_cam{cam}", np.nan)
            if x != x or z != z:
                continue  # camera did not contribute: no spoke, no marker
            cam_xz[cam] = (x, z)
            if cam in cals:
                uv = court_to_image(cals[cam], np.array([[x, z]], float))[0]
                if not np.isnan(uv).any():
                    pts[cam] = uv * SCALE
        flags = d["flags"].split() if isinstance(d["flags"], str) else []
        out.append(
            {
                "f": int(round(t)),
                "call": d["call"],
                "x": d["x"],
                "z": d["z"],
                "suspect": "suspect_hit" in flags,
                "single": "single_camera" in flags,
                "pts": pts,
                "spokes": list(cam_xz.values()),
            }
        )
    return out


def _end_default(caps, mov):
    counts = [int(c.get(cv2.CAP_PROP_FRAME_COUNT)) for c in caps.values()]
    return max(counts) if counts and max(counts) > 0 else int(mov["frame"].max()) + 1


def render(take_dir, calib_dir, out, start=0, end=None, fps=None):
    """fps None: read from the take's videos (timebase.take_fps)."""
    take_dir, calib_dir, out = Path(take_dir), Path(calib_dir), Path(out)
    fps = float(take_fps(take_dir) if fps is None else fps)
    marker_frames = scale_count(MARKER_FRAMES, fps)
    mov = schema.read_moving(take_dir / "analysis/moving.csv")
    cals, overlays = {}, {}
    for cam in rig.load_rig().ids:
        p = calib_dir / f"cam{cam}.json"
        if p.exists():
            cals[cam] = load_calibration(p)
            overlays[cam] = _line_overlay(cals[cam])
    caps = {c: cap for c in rig.load_rig().ids if (cap := _open(take_dir, c, start)) is not None}
    if end is None:
        end = _end_default(caps, mov)
    dets = {k: g[["cx", "cy"]].to_numpy() * SCALE for k, g in mov.groupby(["camera_id", "frame"])}
    events = _events(take_dir, cals)
    mp = MapPanel()
    canvas = mp.base.copy()
    for e in events:
        if e["f"] < start:
            mp.add(canvas, e["x"], e["z"], e["call"], e["suspect"], e["spokes"], e["single"])
    pending = sorted((e for e in events if e["f"] >= start), key=lambda e: e["f"])

    out.parent.mkdir(parents=True, exist_ok=True)
    vw = cv2.VideoWriter(str(out), cv2.VideoWriter_fourcc(*"mp4v"), fps, (OUT_W, OUT_H))
    n = 0
    try:
        for f in range(start, end):
            while pending and pending[0]["f"] <= f:
                e = pending.pop(0)
                mp.add(canvas, e["x"], e["z"], e["call"], e["suspect"], e["spokes"], e["single"])
            frame = np.zeros((OUT_H, OUT_W, 3), np.uint8)
            for cam in rig.load_rig().ids:
                tile = np.zeros((TILE_H, TILE_W, 3), np.uint8)
                ok, img = (False, None)
                if cam in caps:
                    ok, img = caps[cam].read()
                if ok:
                    tile = cv2.resize(img, (TILE_W, TILE_H), interpolation=cv2.INTER_AREA)
                else:
                    cv2.putText(
                        tile,
                        "no video" if cam not in caps else "end of video",
                        (150, 140),
                        FONT,
                        0.7,
                        (200, 200, 200),
                        1,
                        cv2.LINE_AA,
                    )
                if cam in overlays:
                    mask, lines = overlays[cam]
                    tile[mask] = lines[mask]
                for cx, cy in dets.get((cam, f), ()):
                    cv2.circle(tile, (int(round(cx)), int(round(cy))), 4, YELLOW, 1, cv2.LINE_AA)
                for e in events:
                    if e["f"] <= f < e["f"] + marker_frames and cam in e["pts"]:
                        u, v = e["pts"][cam]
                        col = GREEN if e["call"] == "IN" else RED
                        pt = (int(round(u)), int(round(v)))
                        cv2.circle(tile, pt, 9, col, 2, cv2.LINE_AA)
                        cv2.putText(tile, e["call"], (pt[0] + 12, pt[1] - 8), FONT, 0.6, col, 2, cv2.LINE_AA)
                cv2.putText(tile, f"cam {cam}", (6, 18), FONT, 0.55, (255, 255, 255), 1, cv2.LINE_AA)
                r, c = divmod(cam, 3)
                frame[r * TILE_H : (r + 1) * TILE_H, c * TILE_W : (c + 1) * TILE_W] = tile
            panel = canvas.copy()
            mp.header(panel, f, fps)
            frame[:, 3 * TILE_W :] = panel
            vw.write(frame)
            n += 1
    finally:
        vw.release()
        for cap in caps.values():
            cap.release()
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("take", help="<date>/<time> under recordings/")
    ap.add_argument("--start", type=int, default=0)
    ap.add_argument("--end", type=int, default=None)
    ap.add_argument("--fps", type=float, help="the take's frame rate (default: read from its videos)")
    a = ap.parse_args()
    take = ROOT / "recordings" / a.take
    n = render(take, ROOT / "calibration" / a.take.split("/")[0], take / "analysis/demo.mp4", a.start, a.end, fps=a.fps)
    print(f"wrote {n} frames to {take / 'analysis/demo.mp4'}")


if __name__ == "__main__":
    main()
