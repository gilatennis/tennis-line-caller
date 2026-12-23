"""Click-to-calibrate session state, shared by tools/calibrate_court.py and the operator app.

Clicks live per calibration directory (clicks_cam<N>.json), so every take of one date shares
them. The operator app clicks on a picture from the live camera (still_cam<N>.png); the command line on a
frame of a take's video. Operations that read video take the take directory from the session, or an explicit
take_dir override (the app keeps one session per calib dir and passes the requested take).
"""

import json
import threading
import time
from pathlib import Path

import cv2

from linecaller.core import court
from linecaller.core.calibration import (
    LineObs,
    PointObs,
    fit_calibration,
    load_calibration,
    save_calibration,
)
from linecaller.core.court_draw import draw_court_overlay


def load_clicks(path):
    """-> (frame, [PointObs], [LineObs]); a missing file is (0, [], [])."""
    path = Path(path)
    if not path.exists():
        return 0, [], []
    d = json.loads(path.read_text())
    return (
        int(d.get("frame", 0)),
        [PointObs(p["name"], float(p["u"]), float(p["v"])) for p in d.get("points", [])],
        [LineObs(l["line"], float(l["u"]), float(l["v"])) for l in d.get("lines", [])],
    )


def save_clicks(path, frame, points, lines):
    d = {"frame": int(frame), "points": [vars(p) for p in points], "lines": [vars(l) for l in lines]}
    tmp = Path(path).with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=2))
    tmp.replace(path)


def read_frame(take, cam, n):
    """-> (img, frame_index_used). Clamps n to the video length."""
    cap = cv2.VideoCapture(str(next(take.glob(f"camera_{cam}_*.mp4"))))
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    n = max(0, min(int(n), max(total - 1, 0)))
    cap.set(cv2.CAP_PROP_POS_FRAMES, n)
    ok, img = cap.read()
    cap.release()
    if not ok:
        raise ValueError(f"cannot read frame {n} of camera {cam}")
    return img, n


def still_path(calib, cam):
    return Path(calib) / f"still_cam{cam}.png"


def fit_camera(take, calib, cam):
    """Fit from saved clicks, made on the live picture if there is one, else on the take's video; writes cam<N>.json + overlay_cam<N>.png. Raises ValueError."""
    frame, pts, lines = load_clicks(calib / f"clicks_cam{cam}.json")
    still = still_path(calib, cam)
    if still.exists():
        img = cv2.imread(str(still))
        if img is None:
            raise ValueError(f"cannot read the picture of camera {cam}; take a new one")
    elif take is None:
        raise ValueError(f"camera {cam} has no picture yet")
    else:
        img, _ = read_frame(take, cam, frame)
    cal = fit_calibration(cam, (img.shape[1], img.shape[0]), pts, lines)
    save_calibration(cal, calib / f"cam{cam}.json")
    cv2.imwrite(str(calib / f"overlay_cam{cam}.png"), draw_court_overlay(img, cal))
    return cal


class CalibSession:
    def __init__(self, take_dir, calib_dir, cameras, fit_fn=None):
        self.take_dir = None if take_dir is None else Path(take_dir)
        self.calib = Path(calib_dir)
        self.cameras = list(cameras)
        self.fit_fn = fit_fn or fit_camera
        self.lock = threading.Lock()
        self._cache = {}  # cam -> [frame, points, lines]

    def check_cam(self, cam):
        if cam not in self.cameras:
            raise ValueError(f"bad camera {cam}")

    def _state(self, cam):
        if cam not in self._cache:
            self._cache[cam] = list(load_clicks(self.calib / f"clicks_cam{cam}.json"))
        return self._cache[cam]

    def _persist(self, cam):
        f, p, l = self._state(cam)
        save_clicks(self.calib / f"clicks_cam{cam}.json", f, p, l)

    def _view(self, cam):
        f, p, l = self._state(cam)
        d = {"frame": f, "points": [vars(x) for x in p], "lines": [vars(x) for x in l], "cal": None}
        cj = self.calib / f"cam{cam}.json"
        if cj.exists():
            c = load_calibration(cj)
            d["cal"] = {"rms_px": c.rms_px, "flags": c.flags, "k1": c.k1, "k2": c.k2}
        d["has_still"] = still_path(self.calib, cam).exists()
        d["has_overlay"] = (self.calib / f"overlay_cam{cam}.png").exists()
        # Court geometry too: callers replace their whole view with the reply to each edit.
        d["key_points"] = sorted(court.KEY_POINTS)
        d["key_pts_xz"] = {k: list(v) for k, v in court.KEY_POINTS.items()}
        d["line_geom"] = {k: [list(a), list(b)] for k, (a, b) in court.LINES.items()}
        return d

    def view(self, cam):
        with self.lock:
            return self._view(cam)

    def click(self, cam, kind, name, u, v, frame):
        self.check_cam(cam)
        with self.lock:
            st = self._state(cam)
            if int(frame) != st[0]:
                raise ValueError("frame mismatch; reload the page")
            u, v = float(u), float(v)
            if kind == "point":
                if name not in court.KEY_POINTS:
                    raise ValueError(f"unknown point {name}")
                st[1][:] = [p for p in st[1] if p.name != name] + [PointObs(name, u, v)]
            elif kind == "line":
                if name not in court.LINES:
                    raise ValueError(f"unknown line {name}")
                st[2].append(LineObs(name, u, v))
            else:
                raise ValueError(f"bad kind {kind}")
            self._persist(cam)
            return self._view(cam)

    def delete(self, cam, kind, name, index=None):
        self.check_cam(cam)
        with self.lock:
            st = self._state(cam)
            if kind == "point":
                st[1][:] = [p for p in st[1] if p.name != name]
            elif index is not None:
                if 0 <= int(index) < len(st[2]):
                    del st[2][int(index)]
            else:  # remove the most recent click on that line
                idx = [i for i, l in enumerate(st[2]) if l.line == name]
                if idx:
                    del st[2][idx[-1]]
            self._persist(cam)
            return self._view(cam)

    def set_frame(self, cam, frame):
        self.check_cam(cam)
        with self.lock:
            st = self._state(cam)
            f = int(frame)
            still = still_path(self.calib, cam)
            if f != st[0] or still.exists():  # from here on the clicks are on the take's video
                st[:] = [f, [], []]
                still.unlink(missing_ok=True)
            self._persist(cam)
            return self._view(cam)

    def set_still(self, cam, img):
        """Calibrate on this picture from now on. The clicks and the fit go: the camera may have moved since they
        were made, and live calling must not use them."""
        self.check_cam(cam)
        with self.lock:
            tmp = still_path(self.calib, cam).with_suffix(".tmp.png")
            if not cv2.imwrite(str(tmp), img):
                raise ValueError(f"could not save the picture of camera {cam}")
            st = self._state(cam)
            # a number no other picture has, also not another day's: a click made on an old picture is refused,
            # and a page never shows an old picture from its cache
            st[:] = [max(st[0] + 1, time.time_ns() // 10**6), [], []]
            tmp.replace(still_path(self.calib, cam))
            for old in (f"overlay_cam{cam}.png", f"cam{cam}.json"):
                (self.calib / old).unlink(missing_ok=True)
            self._persist(cam)
            return self._view(cam)

    def read_frame(self, cam, n, take_dir=None):
        return read_frame(Path(take_dir) if take_dir else self.take_dir, cam, n)

    def fit(self, cam, take_dir=None):
        self.check_cam(cam)
        with self.lock:
            self._persist(cam)
            cal = self.fit_fn(Path(take_dir) if take_dir else self.take_dir, self.calib, cam)
        return {"rms_px": cal.rms_px, "flags": cal.flags, "k1": cal.k1, "k2": cal.k2}
