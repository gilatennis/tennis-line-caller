"""Replay mode: line calls from detections pushed frame by frame, as if live.

Causal version of the offline chain (clean_rallies -> call_lines). Per pushed frame:
1. MotionFilter: static-spot filter and fast-ball test (exact, fixed delay).
2. RallyTracker gets the fast-ball flags of every camera, moved cameras included
   (batch builds rallies from all detections).
3. Moving rows minus moved cameras (match_settings.drop_moved) feed the open rally's
   per-camera TrackLinker (calibrated cameras only) and the rows buffer judge_event reads.
4. Bounces that can no longer change (bounce_2d.final_bounces) wait until the rally
   tracker has decided whether their frame is in a rally.
5. When a rally closes, batch linking re-runs on exactly [start, end) and replaces the
   bounces not yet announced (the live linker saw rows after the end).
6. A group of same-half bounces is announced once no later bounce can join it, the rows
   judge_event needs have arrived, and its rally is confirmed.

Events are numbered in announcement order, not in batch's global time order; the
`rally_start` flag marks the first event announced in each rally.
"""
import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from linecaller.core import court  # noqa: E402
from linecaller.core import rig  # noqa: E402
from linecaller.calls import line_judge  # noqa: E402
from linecaller.calls.bounce_2d import TrackLinker, _params, detect_bounces, final_bounces, link_tracks  # noqa: E402
from linecaller.core.match_settings import calibration_valid  # noqa: E402
from linecaller.calls.stream_motion import MotionFilter  # noqa: E402
from linecaller.calls.stream_rallies import RallyTracker  # noqa: E402
from linecaller.core.timebase import TUNED_FPS, scale_count, scale_window  # noqa: E402

STEP = 4  # frames between bounce searches (tuned at 30 fps; converted by timebase)
MOV_COLS = ["frame", "camera_id", "cx", "cy", "conf"]


@dataclass
class Announced:
    call: line_judge.BounceCall
    emit_frame: int
    fps: float = TUNED_FPS

    @property
    def delay_s(self):
        return (self.emit_frame - self.call.t) / self.fps


class Replay:
    def __init__(self, cals, cameras, mode="singles", fps=TUNED_FPS, camera_moves=None):
        court.half_width(mode)
        self.cals, self.mode, self.fps = dict(cals), mode, float(fps)
        self.cameras = sorted(int(c) for c in cameras)
        self.moves = dict(camera_moves or {})
        self.mf = MotionFilter(self.cameras, fps)
        self.rt = RallyTracker(len(self.cameras), fps)
        self.prm = _params(fps)
        self.step = scale_count(STEP, fps)
        self.w_group = scale_window(4.0, fps)
        self.w_rows = max(scale_window(5, fps), scale_window(line_judge.GROUND_WINDOW, fps))
        self.tol = scale_window(2, fps)
        self.rows = []            # moving rows (frame, cam, cx, cy, conf), frame order
        self.mov_through = -1     # last frame whose moving rows are released
        self.linkers = None       # {cam: TrackLinker} of the open rally
        self.horizon = {}         # cam -> earliest t a not-yet-final bounce could have
        self.emitted = {}         # cam -> [t] of bounces already taken from the live linker
        self.pending = []         # final bounces whose rally membership is undecided
        self.cands = []           # (bounce, rally_start) waiting to be grouped
        self.announced = []       # (bounce, rally_start) already part of an announced event
        self.rally_seen = set()
        self.n = 0
        self.frame = -1

    # --- public ---------------------------------------------------------------

    def push(self, frame, dets):
        self.frame = int(frame)
        moving, seen = self.mf.push(frame, dets)
        self._ingest(moving, seen)
        if self.linkers and frame % self.step == 0:
            self._search(self.mov_through)
        return self._resolve(final=False)

    def finish(self, n_frames):
        moving, seen = self.mf.finish()
        self._ingest(moving, seen, rally_events=False)
        for ev in self.rt.finish(n_frames):
            self._on_rally(ev)
        return self._resolve(final=True)

    # --- ingest ---------------------------------------------------------------

    def _ingest(self, moving, seen, rally_events=True):
        by_frame = {}
        for f, c, x, y, p in moving:
            self.mov_through = max(self.mov_through, f)
            if not calibration_valid(self.moves, c, f):
                continue
            self.rows.append((f, c, x, y, p))
            by_frame.setdefault(f, []).append((c, x, y))
        if moving:
            self.mov_through = max(self.mov_through, max(r[0] for r in moving))
        if self.linkers:
            for f in sorted(by_frame):
                self._feed(f, by_frame[f])
        if self.mf._next_static - 1 > self.mov_through:  # empty frames were released too
            self.mov_through = self.mf._next_static - 1
        for f, v in seen:
            for ev in self.rt.push(f, v):
                self._on_rally(ev)

    def _feed(self, f, pts):
        for c, lk in self.linkers.items():
            zs = [(x, y) for cc, x, y in pts if cc == c]
            if zs:
                lk.feed(f, np.array(zs, float))

    def _on_rally(self, ev):
        if ev.kind == "open":
            self.linkers = {c: TrackLinker(self.fps) for c in self.cameras if c in self.cals}
            self.emitted = {c: [] for c in self.linkers}
            by_frame = {}
            for f, c, x, y, _ in self.rows:
                if f >= ev.start:
                    by_frame.setdefault(f, []).append((c, x, y))
            for f in sorted(by_frame):
                self._feed(f, by_frame[f])
        elif ev.kind == "close":
            self._search(self.mov_through)
            self._reconcile(ev.start, ev.end)
            self.linkers, self.horizon = None, {}
        elif ev.kind == "discard":
            self.cands = [(b, s) for b, s in self.cands if s != ev.start]
            self.pending = [b for b in self.pending if b.t < ev.start]
            self.linkers, self.horizon = None, {}

    # --- bounces --------------------------------------------------------------

    def _search(self, now):
        for c, lk in self.linkers.items():
            tracks = lk.snapshot()
            for b in final_bounces(tracks, c, now, self.fps):
                if not any(abs(b.t - t) <= self.tol for t in self.emitted[c]):
                    self.emitted[c].append(b.t)
                    self.pending.append(b)
            self.horizon[c] = self._horizon(tracks, now)

    def _horizon(self, tracks, now):
        """Earliest t a bounce not yet final on these tracks could have."""
        prm, h = self.prm, now + 1.0
        for tr in tracks:
            if now - tr[-1, 0] > prm.max_gap + 1 + prm.dv_k:
                continue  # ended: all its bounces are final
            if len(tr) < prm.min_track:
                h = min(h, tr[0, 0])
            else:
                h = min(h, tr[max(0, len(tr) - 1 - prm.fit_points), 0] - 1.0)
        return h

    def _reconcile(self, start, end):
        """Batch linking on exactly [start, end) replaces this rally's unannounced bounces."""
        df = pd.DataFrame([r for r in self.rows if start <= r[0] < end], columns=MOV_COLS)
        batch = []
        for c in self.linkers:
            for tr in link_tracks(df[df.camera_id == c], self.fps):
                batch += detect_bounces(tr, c, self.fps)
        done = [b for b, s in self.announced if s == start]
        self.cands = [(b, s) for b, s in self.cands if s != start]
        # every pending bounce came from this rally's live linker; batch is authoritative now
        self.pending = [b for b in self.pending if b.t < start]
        for b in batch:
            if not any(d.camera_id == b.camera_id and abs(d.t - b.t) <= self.tol for d in done):
                self.cands.append((b, start))

    # --- events ---------------------------------------------------------------

    def _resolve(self, final):
        keep = []
        for b in self.pending:
            r = self.rt.rally_at(b.t) if not final else (self.rt.rally_at(b.t) or False)
            if r is None:
                keep.append(b)
            elif r is not False:
                self.cands.append((b, r))
        self.pending = keep
        out = []
        for half in ("near", "far"):
            out += self._close_groups(half, final)
        self._prune()
        return out

    def _half_horizon(self, half):
        h = math.inf
        if self.linkers:
            for c, v in self.horizon.items():
                if rig.half_of_camera(c) == half:
                    h = min(h, v)
            if any(rig.half_of_camera(c) == half and c not in self.horizon for c in self.linkers):
                h = -math.inf  # not searched yet
        for b in self.pending:
            if rig.half_of_camera(b.camera_id) == half:
                h = min(h, b.t)
        return h

    def _close_groups(self, half, final):
        cs = sorted((x for x in self.cands if rig.half_of_camera(x[0].camera_id) == half),
                    key=lambda x: x[0].t)
        if not cs:
            return []
        h = math.inf if final else self._half_horizon(half)
        groups, cur = [], [cs[0]]
        for x in cs[1:]:
            if x[0].t - cur[-1][0].t > self.w_group:
                groups.append(cur)
                cur = []
            cur.append(x)
        groups.append(cur)
        out = []
        for g in groups:
            last = g[-1][0].t
            start = g[0][1]
            ready = final or (last + self.w_group < h and self.mov_through >= last + self.w_rows + 1)
            if not ready:
                break  # later groups wait too, so events come out in time order per half
            if not self.rt.is_confirmed(start):
                if final or self._rally_closed(start):
                    self._drop(g)  # rally discarded
                    continue
                break
            out += self._announce(g, start)
        return out

    def _rally_closed(self, start):
        return any(s == start for s, *_ in self.rt.closed)

    def _drop(self, g):
        ids = {id(x[0]) for x in g}
        self.cands = [x for x in self.cands if id(x[0]) not in ids]

    def _announce(self, g, start):
        self._drop(g)
        self.announced += g
        bounces = [b for b, _ in g]
        entries = line_judge.event_entries(bounces, self.cals, self.w_group)
        out = []
        for t, grp, x, z, spread, per in entries:
            self.n += 1
            first = start not in self.rally_seen
            self.rally_seen.add(start)
            mov = self._mov_near(t)
            call = line_judge.judge_event(self.n, t, grp, x, z, spread, per, mov,
                                          self.rt.rally_id(start), first, self.cals, self.mode,
                                          fps=self.fps)
            out.append(Announced(call, self.frame, self.fps))
        return out

    def _mov_near(self, t):
        lo, hi = t - self.w_rows - 1, t + self.w_rows + 1
        rows = [r for r in self.rows if lo <= r[0] <= hi]
        return pd.DataFrame(rows, columns=MOV_COLS)

    def _prune(self):
        keep_from = self.rt.decided_through - 1
        if self.rt.open is not None:
            keep_from = min(keep_from, self.rt.open[0])
        for b in self.pending + [x[0] for x in self.cands]:
            keep_from = min(keep_from, b.t - self.w_rows - 2)
        if self.rows and self.rows[0][0] < keep_from:
            i = 0
            while i < len(self.rows) and self.rows[i][0] < keep_from:
                i += 1
            del self.rows[:i]
        self.announced = [x for x in self.announced if x[1] == (self.rt.open or (None,))[0]]
