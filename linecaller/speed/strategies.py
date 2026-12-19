"""Detection strategies: per six-camera frame set, which images go to the detector.

  FullFrame        every camera's full frame, one batched call (what replay does today)
  CropsRoundRobin  a crop around each moving ball a camera is tracking, plus one full frame per
                   reacquire_every sets for the next camera in turn that tracks nothing
  CropsSeeded      like CropsRoundRobin, but a camera that tracks nothing gets crops where the other
                   cameras' tracks put the ball (Seeder: triangulated, or along one camera's ray)
  CropsMotion      like CropsRoundRobin, but a camera that tracks nothing gets crops at the CPU
                   motion pre-filter's candidates; a full frame every full_every sets as a safety net

step() returns {cam: [(cx, cy, conf)]} in frame pixels, for the cameras that had a frame.
"""

import cv2
import numpy as np

from linecaller.speed.crops import crop_box, dedupe, to_frame

Dets = list[tuple[float, float, float]]


class FullFrame:
    def __init__(self, det_full):
        self.det_full = det_full
        self._full = self._calls = 0

    def step(self, frame_idx, frames) -> dict[int, Dets]:
        cams = [c for c in sorted(frames) if frames[c] is not None]
        if not cams:
            return {}
        res = self.det_full.detect([frames[c] for c in cams])
        self._full += len(cams)
        self._calls += 1
        return dict(zip(cams, res))

    def stats(self) -> dict:
        return {"full_images": self._full, "crop_images": 0, "detector_calls": self._calls}


class _Track:
    __slots__ = ("x", "y", "vx", "vy", "last", "slow")

    def __init__(self, x, y, f):
        self.x, self.y, self.vx, self.vy, self.last, self.slow = x, y, 0.0, 0.0, f, 0

    def at(self, f):
        k = f - self.last
        return self.x + self.vx * k, self.y + self.vy * k


class _Tracks:
    """Constant-velocity tracks for one camera, used only to place crops.

    A track is live while it was seen within max_miss frames; it is parked (gets no crop) after
    park_frames consecutive updates slower than park_speed px/frame. A detection below start_conf
    may continue a track but never starts one."""

    def __init__(self, gate_px, max_miss, park_speed, park_frames, start_conf=0.0):
        self.gate_px, self.max_miss, self.start_conf = gate_px, max_miss, start_conf
        self.park_speed, self.park_frames = park_speed, park_frames
        self.tracks: list[_Track] = []

    def crop_centres(self, f, limit) -> list[tuple[float, float]]:
        live = [t for t in self.tracks if f - t.last <= self.max_miss and t.slow < self.park_frames]
        live.sort(key=lambda t: (f - t.last, -(t.vx * t.vx + t.vy * t.vy)))
        return [t.at(f) for t in live[:limit]]

    def has_live(self, f) -> bool:
        return bool(self.crop_centres(f, 1))

    def update(self, f, dets: Dets):
        free = list(self.tracks)
        for x, y, conf in sorted(dets, key=lambda d: -d[2]):
            best, bd = None, None
            for t in free:
                px, py = t.at(f)
                d = ((px - x) ** 2 + (py - y) ** 2) ** 0.5
                if d <= self.gate_px + (t.vx * t.vx + t.vy * t.vy) ** 0.5 and (bd is None or d < bd):
                    best, bd = t, d
            if best is None:
                if conf >= self.start_conf:
                    self.tracks.append(_Track(x, y, f))
                continue
            free.remove(best)
            k = max(f - best.last, 1)
            best.vx, best.vy = (x - best.x) / k, (y - best.y) / k
            best.x, best.y, best.last = x, y, f
            best.slow = best.slow + 1 if (best.vx**2 + best.vy**2) ** 0.5 < self.park_speed else 0
        # parked tracks are kept longer: a ball lying still is seen only by full frames
        keep = self.max_miss * 10
        self.tracks = [t for t in self.tracks if f - t.last <= (keep if t.slow >= self.park_frames else self.max_miss)]


class CropsRoundRobin:
    def __init__(
        self,
        det_full,
        det_crop,
        crop: int = 384,
        reacquire_every: int = 1,
        max_tracks_per_cam: int = 2,
        max_miss: int = 6,
        gate_px: float = 100.0,
        park_speed: float = 1.5,
        park_frames: int = 15,
        full_per_set: int = 1,
        start_conf: float = 0.0,
    ):
        self.det_full, self.det_crop, self.crop = det_full, det_crop, crop
        self.reacquire_every, self.max_tracks = reacquire_every, max_tracks_per_cam
        self._track_args = (gate_px, max_miss, park_speed, park_frames, start_conf)
        self.tracks: dict[int, _Tracks] = {}
        self.full_per_set = full_per_set
        self.last_full_cams: list[int] = []  # cameras given a full-frame search in the latest step
        self._rr = 0  # round-robin cursor over sorted cameras
        self._sets = 0
        self._full = self._crops = self._calls = 0

    def _t(self, cam) -> _Tracks:
        if cam not in self.tracks:
            self.tracks[cam] = _Tracks(*self._track_args)
        return self.tracks[cam]

    # which cameras get a full frame this set: up to full_per_set untracked ones, round-robin
    def _full_cams(self, f, cams) -> list[int]:
        if self._sets % self.reacquire_every:
            return []
        order = cams[self._rr % len(cams) :] + cams[: self._rr % len(cams)]
        picked = [c for c in order if not self._t(c).has_live(f)][: self.full_per_set]
        if picked:
            self._rr = cams.index(picked[-1]) + 1
        return picked

    def _extra_crops(self, f, cam, img) -> list[tuple[float, float]]:
        return []

    def _tracked_extra(self, f, cam, tracked) -> list[tuple[float, float]]:
        return []  # crops added on top of a tracking camera's own (CropsSeeded with seed_tracked)

    def step(self, frame_idx, frames) -> dict[int, Dets]:
        f = frame_idx
        cams = [c for c in sorted(frames) if frames[c] is not None]
        out: dict[int, Dets] = {c: [] for c in cams}
        if not cams:
            return out
        full_cams = self._full_cams(f, cams)
        self.last_full_cams = full_cams
        self._sets += 1
        jobs = []  # (cam, x0, y0, image)
        for c in cams:
            img = frames[c]
            extra = self._extra_crops(f, c, img)
            if c in full_cams:
                continue
            h, w = img.shape[:2]
            tracked = self._t(c).crop_centres(f, self.max_tracks)
            centres = tracked + self._tracked_extra(f, c, tracked) if tracked else extra
            for cx, cy in centres:
                x0, y0 = crop_box(cx, cy, self.crop, w, h)
                jobs.append((c, x0, y0, img[y0 : y0 + self.crop, x0 : x0 + self.crop]))
        if jobs:
            res = self.det_crop.detect([j[3] for j in jobs])
            self._crops += len(jobs)
            self._calls += 1
            for (c, x0, y0, _), dets in zip(jobs, res):
                out[c] += to_frame(dets, x0, y0)
        if full_cams:
            for c, dets in zip(full_cams, self.det_full.detect([frames[c] for c in full_cams])):
                out[c] = dets
            self._full += len(full_cams)
            self._calls += 1
        for c in cams:
            out[c] = dedupe(out[c])
            self._t(c).update(f, out[c])
        return out

    def stats(self) -> dict:
        return {"full_images": self._full, "crop_images": self._crops, "detector_calls": self._calls}


class CropsMotion(CropsRoundRobin):
    def __init__(self, det_full, det_crop, prefilter, crop: int = 384, full_every: int = 30, **kw):
        super().__init__(det_full, det_crop, crop=crop, reacquire_every=full_every, **kw)
        self.prefilter = prefilter

    def _full_cams(self, f, cams):
        if self._sets % self.reacquire_every:
            return []
        c = cams[self._rr % len(cams)]
        self._rr += 1
        return [c]

    def _extra_crops(self, f, cam, img):
        # every frame goes through the pre-filter so its previous-frame reference stays current
        gray = img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        return self.prefilter.push(cam, gray)


class CropsSeeded(CropsRoundRobin):
    def __init__(self, det_full, det_crop, seeder, crop: int = 384, reacquire_every: int = 1,
                 full_per_set: int = 1, max_seed_total: int = 6, seed_tracked: bool = False, **kw):
        super().__init__(det_full, det_crop, crop=crop, reacquire_every=reacquire_every,
                         full_per_set=full_per_set, **kw)
        self.seeder, self.max_seed_total, self.seed_tracked = seeder, max_seed_total, seed_tracked
        self._plan: dict[int, list[tuple[float, float]]] = {}
        self._seed_rr = 0
        self._seeds = 0

    # runs first in step(), before any detection: plan this set's seed crops from the tracks as they are
    def _full_cams(self, f, cams):
        full = super()._full_cams(f, cams)
        obs = {c: cc for c in cams if (cc := self._t(c).crop_centres(f, self.max_tracks))}
        targets = [c for c in cams if c not in full and c in self.seeder.poses
                   and (c not in obs or self.seed_tracked) and any(k != c for k in obs)]
        seeds = self.seeder.plan(obs, targets) if targets else {}
        gate = self._track_args[0]
        want = {}
        for c, ss in seeds.items():
            if c not in obs:
                want[c] = [(x, y) for x, y, _ in ss]
            else:  # seed_tracked: only a triangulated ball away from all of this camera's tracks
                want[c] = [(x, y) for x, y, k in ss
                           if k == "tri" and all(np.hypot(x - a, y - b) > gate for a, b in obs[c])]
        order = sorted(want)
        if order:
            r = self._seed_rr % len(order)
            order = order[r:] + order[:r]
            self._seed_rr += 1
        plan, n, i = {c: [] for c in want}, 0, 0
        while n < self.max_seed_total and any(i < len(want[c]) for c in order):
            for c in order:
                if i < len(want[c]) and n < self.max_seed_total:
                    plan[c].append(want[c][i])
                    n += 1
            i += 1
        self._plan = plan
        self._seeds += n
        return full

    def _extra_crops(self, f, cam, img):
        return self._plan.get(cam, [])

    def _tracked_extra(self, f, cam, tracked):
        return self._plan.get(cam, [])

    def stats(self) -> dict:
        return {**super().stats(), "seed_crops": self._seeds}
