"""Live calling: camera frame groups in, ball positions per frame out, into the same engine as replay.

The cameras send 60 fps; the grid synchronizer gives one group {cam: Frame | None} per 1/60 s slot.
Live calling keeps every `every`-th slot (30 fps, the rate the engine was tuned at). When the ball
finder falls behind, only the newest kept slot of a batch is searched; the older ones still reach
the engine as frames with no ball, so frame numbers have no gaps and the delay cannot grow.
"""

import time
from dataclasses import dataclass, field
from pathlib import Path

from linecaller.calls.replay import Replay
from linecaller.core.calibration import load_calibration

LIVE_FPS = 30.0


@dataclass
class LiveStats:
    frames: int = 0  # frames given to the engine
    dropped: int = 0  # of those, frames not searched because the ball finder was behind
    lag_s: float | None = None  # now minus the capture time of the last searched slot
    cams_seen: set = field(default_factory=set)  # cameras with an image in the last searched slot
    clock_off: dict = field(default_factory=dict)  # camera -> its Pi clock is off (CameraLink.clock_off)


def live_frames(batches, cams, detect, every=2, stats=None, clock_ns=time.time_ns, record=None):
    """(frame, {cam: [(cx, cy, conf)]}) for each kept slot of the batches of grid groups.

    detect(images) -> one [(cx, cy, conf)] list per image. Only cameras in `cams` are searched.
    record(f, capture_ns, searched, cams, dets), if given, is called once per yielded frame, before the yield:
    capture_ns is the latest capture time of the slot's cameras with an image (None if none), cams those cameras."""
    stats = stats if stats is not None else LiveStats()
    slot = f = 0
    for batch in batches:
        kept = []
        for group in batch:
            if slot % every == 0:
                kept.append(group)
            slot += 1
        for i, group in enumerate(kept):
            stats.frames += 1
            present = [(c, group[c]) for c in cams if group.get(c) is not None and group[c].data is not None]
            times = [fr.capture_ns for _, fr in present if fr.capture_ns]
            searched = i == len(kept) - 1
            if searched:
                res = detect([fr.data for _, fr in present]) if present else []
                stats.cams_seen = {c for c, _ in present}
                if times:
                    stats.lag_s = (clock_ns() - max(times)) / 1e9
                dets = {c: list(d) for (c, _), d in zip(present, res) if d}
            else:
                stats.dropped += 1
                dets = {}
            if record is not None:
                record(f, max(times) if times else None, searched, [c for c, _ in present], dets)
            yield f, dets
            f += 1


class LiveSession:
    """The live counterpart of ReplaySession: same fps, mode, cameras, cals, n_frames and steps()."""

    def __init__(self, calib_dir, cameras, frames, mode="singles", fps=LIVE_FPS):
        calib_dir = Path(calib_dir)
        self.fps, self.mode = float(fps), mode
        self.cameras = sorted(int(c) for c in cameras)
        self.cals = {
            c: load_calibration(calib_dir / f"cam{c}.json") for c in self.cameras if (calib_dir / f"cam{c}.json").exists()
        }
        self.n_frames = 0  # unknown while live
        self._frames = frames

    def steps(self):
        """(frame, announcements) for each frame until the source ends, then (end, finish announcements)."""
        rp = Replay(self.cals, self.cameras, self.mode, self.fps)
        end = 0
        for f, dets in self._frames:
            end = f + 1
            yield f, rp.push(f, dets)
        yield end, rp.finish(end)
