"""Causal version of clean_rallies' static-spot filter and fast-ball test.

Both offline tests look at a fixed window of frames around each detection, so a
streaming version that waits for the window's future part reproduces them exactly:
- moving detections of frame f are released once frame f + static_delay is pushed
  (static_mask: +-WIN frames, neighbours counted whether static or not, frame f excluded);
- the per-camera "fast ball seen" flag of frame f is released once frame
  f + seen_delay is pushed (fast_frames on the moving detections: a point at f marks
  f..f+k for the smallest k in 1..3 with a partner moving FAST_MIN..FAST_MAX px/frame).

Frames must be pushed in order, one call per frame, empty frames included.
"""
import os
import sys
from collections import deque

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools"))
from clean_rallies import FAST_MAX, FAST_MIN, STILL_N, STILL_PX, WIN  # noqa: E402
from timebase import scale_count, scale_rate  # noqa: E402


class MotionFilter:
    def __init__(self, cameras, fps=30.0):
        self.cameras = list(cameras)
        self._idx = {c: i for i, c in enumerate(self.cameras)}
        self.win = scale_count(WIN, fps)
        self.still_n = scale_count(STILL_N, fps)
        self.look = scale_count(3, fps)
        self.lo, self.hi = scale_rate(FAST_MIN, fps), scale_rate(FAST_MAX, fps)
        self.static_delay = self.win
        self.seen_delay = self.win + self.look
        self._raw = {}                       # frame -> {cam: [(x, y, conf)]}
        self._mov = {}                       # frame -> {cam: [(x, y)]}
        self._fast = {}                      # frame -> set(cam index)
        self._last = None                    # last pushed frame
        self._next_static = None             # next frame to classify
        self._next_fast = None               # next frame whose points get the fast test
        self._pending_seen = deque()

    def push(self, frame, dets):
        frame = int(frame)
        if self._last is None:
            self._next_static = self._next_fast = frame
        elif frame != self._last + 1:
            raise ValueError(f"frames must be pushed in order: got {frame} after {self._last}")
        self._last = frame
        self._raw[frame] = {int(c): list(v) for c, v in dets.items() if v}
        return self._advance(frame - self.win, frame - self.win - self.look)

    def finish(self):
        if self._last is None:
            return [], []
        return self._advance(self._last, self._last)

    def _advance(self, static_to, fast_to):
        moving, seen = [], []
        while self._next_static <= static_to:
            moving += self._classify(self._next_static)
            self._next_static += 1
        while self._next_fast <= min(fast_to, self._next_static - 1):
            q = self._next_fast
            self._fast_test(q)
            v = np.zeros(len(self.cameras), bool)
            for i in self._fast.pop(q, ()):
                v[i] = True
            seen.append((q, v))
            self._next_fast += 1
            self._mov.pop(q - self.look, None)
        for f in [f for f in self._raw if f < self._next_static - self.win]:
            del self._raw[f]
        return moving, seen

    def _classify(self, r):
        out = []
        for c, pts in self._raw.get(r, {}).items():
            keep = []
            for x, y, p in pts:
                n = 0
                for k in range(r - self.win, r + self.win + 1):
                    if k == r:
                        continue
                    for a, b, _ in self._raw.get(k, {}).get(c, ()):
                        if abs(a - x) < STILL_PX and abs(b - y) < STILL_PX:
                            n += 1
                if n < self.still_n:
                    keep.append((x, y))
                    out.append((r, c, x, y, p))
            if keep:
                self._mov.setdefault(r, {})[c] = keep
        return out

    def _fast_test(self, q):
        for c, pts in self._mov.get(q, {}).items():
            i = self._idx[c]
            for x, y in pts:
                for k in range(1, self.look + 1):
                    nxt = self._mov.get(q + k, {}).get(c, ())
                    if any(self.lo * k <= np.hypot(a - x, b - y) <= self.hi * k for a, b in nxt):
                        for g in range(q, q + k + 1):
                            self._fast.setdefault(g, set()).add(i)
                        break
