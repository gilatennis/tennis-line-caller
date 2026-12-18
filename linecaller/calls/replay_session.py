"""One engine driver shared by tools/replay_take.py and the operator app.

ReplaySession loads a take's settings, calibration and frame source, and steps a Replay
through the frames, so the terminal tool and the app make identical calls.
"""

from pathlib import Path

from linecaller.calls.replay import Replay
from linecaller.core import match_settings, schema
from linecaller.core.calibration import load_calibration
from linecaller.core.timebase import take_fps


def detections_file(take_dir, detections_path=None) -> Path:
    return Path(detections_path) if detections_path is not None else Path(take_dir) / "analysis" / "detections.csv"


def cache_frames(take_dir, detections_path=None):
    """(n_frames, cameras, iterator of (frame, {cam: [(cx, cy, conf)]})) from detections.csv, or from
    detections_path when given. n_frames is the last frame + 1 over all row kinds, as clean_rallies counts it."""
    df = schema.read_detections(detections_file(take_dir, detections_path))
    n_frames = int(df.frame.max()) + 1 if len(df) else 0
    det = df[df.kind == "det"]
    cams = sorted(int(c) for c in det.camera_id.unique())
    by = {}
    for c, f, x, y, p in det[["camera_id", "frame", "cx", "cy", "conf"]].itertuples(index=False):
        by.setdefault(int(f), {}).setdefault(int(c), []).append((float(x), float(y), float(p)))

    def frames():
        for f in range(n_frames):
            yield f, by.get(f, {})

    return n_frames, cams, frames()


def detect_frames(take_dir):
    """(n_frames, cameras, iterator) running the ball detector on all camera videos in lockstep."""
    import cv2

    from linecaller.detect.ball_detector import BallDetector
    from linecaller.detect.offline_detect import MODEL, detect_rows

    videos = sorted(Path(take_dir).glob("camera_*.mp4"))
    caps = {int(v.name.split("_")[1]): cv2.VideoCapture(str(v)) for v in videos}
    n_frames = min(int(c.get(cv2.CAP_PROP_FRAME_COUNT)) for c in caps.values())
    det = BallDetector(model_path=str(MODEL), tracker=None)

    def frames():
        for f in range(n_frames):
            out = {}
            for cam, cap in caps.items():
                ok, img = cap.read()
                if not ok:
                    return
                for r in detect_rows(det, img, cam, f):
                    out.setdefault(cam, []).append((float(r[3]), float(r[4]), float(r[5])))
            yield f, out

    return n_frames, sorted(caps), frames()


class ReplaySession:
    def __init__(self, take_dir, calib_dir, mode=None, fps=None, source="cache", seconds=None, detections_path=None):
        take_dir, calib_dir = Path(take_dir), Path(calib_dir)
        self.fps = float(take_fps(take_dir) if fps is None else fps)
        self.mode = match_settings.load_mode(take_dir, mode)
        self.moves = match_settings.load_camera_moves(take_dir)
        dets = detections_file(take_dir, detections_path)
        if source == "cache" and not dets.exists():
            raise FileNotFoundError(f"{dets} not found; run offline_detect first or use source=detect")
        if source == "cache":
            n_frames, cams, self._frames = cache_frames(take_dir, detections_path)
        else:
            n_frames, cams, self._frames = detect_frames(take_dir)
        if seconds is not None:
            n_frames = min(n_frames, int(round(seconds * self.fps)))
        self.n_frames = n_frames
        self.cameras = cams
        self.cals = {
            c: load_calibration(calib_dir / f"cam{c}.json") for c in cams if (calib_dir / f"cam{c}.json").exists()
        }

    def steps(self):
        """(frame, announcements) for each frame the source yields below n_frames, then
        (n_frames, finish announcements). The source may end early with source=detect."""
        rp = Replay(self.cals, self.cameras, self.mode, self.fps, self.moves)
        for f, dets in self._frames:
            if f >= self.n_frames:
                break
            yield f, rp.push(f, dets)
        yield self.n_frames, rp.finish(self.n_frames)
