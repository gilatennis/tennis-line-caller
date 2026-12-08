"""Causal version of clean_rallies.find_rallies.

Feed it the per-camera "fast ball seen" vector of each frame, in order. A frame is
active when, after +-SMOOTH smoothing, at least min_cams cameras saw a fast ball;
active(f) is decided once seen reaches f + SMOOTH (`delay`).

- open: the first active frame;
- gap_merged: activity resumed less than MAX_GAP frames after the last active frame;
- close: MAX_GAP inactive frames have passed (end = last active frame + 1, exclusive);
- confirm: the first time the rally is >= MIN_LEN frames long and >= min_rally_cams
  cameras saw a fast ball in >= 10% of its frames so far; a rally stays confirmed;
- discard: a rally closed unconfirmed.

Batch checks coverage over the whole rally, this tracker as the rally goes, so it can
only add rallies (a strong start followed by a weak tail), never lose one.
"""
import os
import sys
from dataclasses import dataclass

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools"))
from clean_rallies import MAX_GAP, MIN_LEN, SMOOTH, rally_thresholds  # noqa: E402
from timebase import scale_count  # noqa: E402


@dataclass
class RallyEvent:
    kind: str        # open | gap_merged | confirm | close | discard
    rally_id: int    # assigned at confirm; -1 before
    start: int
    end: int         # exclusive; last active frame + 1 so far


class RallyTracker:
    def __init__(self, n_cams, fps=30.0):
        self.n_cams = n_cams
        self.delay = scale_count(SMOOTH, fps)
        self.max_gap = scale_count(MAX_GAP, fps)
        self.min_len = scale_count(MIN_LEN, fps)
        self.min_cams, self.min_rally_cams = rally_thresholds(n_cams)
        self._seen = []                  # per frame, bool vector
        self._cum = [np.zeros(n_cams)]   # cumulative seen counts, _cum[f] = sum over [0, f)
        self.decided_through = -1
        self.open = None                 # (start, confirmed) of the open rally
        self._end = None                 # open rally's last active frame + 1
        self._id = -1
        self._next_id = 1
        self.closed = []                 # (start, end, confirmed, rally_id)

    def push(self, frame, seen_vec):
        if frame != len(self._seen):
            raise ValueError(f"frames must be pushed in order from 0: got {frame}")
        v = np.asarray(seen_vec, bool)
        self._seen.append(v)
        self._cum.append(self._cum[-1] + v)
        return self._decide_to(frame - self.delay, len(self._seen))

    def finish(self, n_frames):
        while len(self._seen) < n_frames:
            self.push(len(self._seen), np.zeros(self.n_cams, bool))
        ev = self._decide_to(n_frames - 1, n_frames)
        if self.open is not None:
            ev += self._close()
        return ev

    def rally_at(self, t):
        """Start frame of the rally holding frame floor(t), False if none, None if undecided."""
        f = int(np.floor(t))
        for s, e, _, _ in self.closed:
            if s <= f < e:
                return s
        if self.open is not None:
            s = self.open[0]
            if s <= f < self._end:
                return s
            if f >= self._end:
                return None  # inside a gap that may still merge
        return None if f > self.decided_through else False

    def is_confirmed(self, start):
        if self.open is not None and self.open[0] == start:
            return self.open[1]
        return any(s == start and c for s, _, c, _ in self.closed)

    def rally_id(self, start):
        if self.open is not None and self.open[0] == start:
            return self._id
        return next((i for s, _, _, i in self.closed if s == start), -1)

    def _active(self, a, n):
        lo, hi = max(0, a - self.delay), min(n, a + self.delay + 1)
        smooth = (self._cum[hi] - self._cum[lo]) > 0
        return int(smooth.sum()) >= self.min_cams

    def _decide_to(self, upto, n):
        ev = []
        while self.decided_through < upto:
            a = self.decided_through + 1
            self.decided_through = a
            if self._active(a, n):
                if self.open is None:
                    self.open, self._end, self._id = (a, False), a + 1, -1
                    ev.append(RallyEvent("open", -1, a, a + 1))
                else:
                    if a > self._end:
                        ev.append(RallyEvent("gap_merged", self._id, self.open[0], a + 1))
                    self._end = a + 1
                ev += self._maybe_confirm()
            elif self.open is not None and a - self._end + 1 >= self.max_gap:
                ev += self._close()
        return ev

    def _maybe_confirm(self):
        s, confirmed = self.open
        e = self._end
        if confirmed or e - s < self.min_len:
            return []
        cov = (self._cum[e] - self._cum[s]) / (e - s)
        if int((cov >= 0.10).sum()) < self.min_rally_cams:
            return []
        self.open, self._id = (s, True), self._next_id
        self._next_id += 1
        return [RallyEvent("confirm", self._id, s, e)]

    def _close(self):
        s, confirmed = self.open
        e = self._end
        self.closed.append((s, e, confirmed, self._id))
        kind = "close" if confirmed else "discard"
        ev = [RallyEvent(kind, self._id, s, e)]
        self.open, self._end, self._id = None, None, -1
        return ev
