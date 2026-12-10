from typing import Optional

import numpy as np
from filterpy.kalman import KalmanFilter
from scipy.optimize import linear_sum_assignment

from linecaller.detect.detection_types import Detection


class Track:
    def __init__(self, track_id: int, bbox: list[float], confidence: float):
        self.track_id = track_id
        self.status = "tentative"
        self.age = 0
        self.hit_streak = 1
        self.coast_count = 0
        self.last_conf = confidence

        cx = (bbox[0] + bbox[2]) / 2.0
        cy = (bbox[1] + bbox[3]) / 2.0
        self.w = bbox[2] - bbox[0]
        self.h = bbox[3] - bbox[1]

        self.kf = KalmanFilter(dim_x=4, dim_z=2)
        self.kf.x = np.array([cx, cy, 0.0, 0.0])
        self.kf.F = np.eye(4)
        self.kf.H = np.array([[1, 0, 0, 0], [0, 1, 0, 0]], dtype=np.float64)
        self.kf.P *= 1000.0
        self.kf.R = np.diag([10.0, 10.0])
        self.kf.Q = np.eye(4) * 1.0

    def predict(self, dt: float) -> None:
        self.kf.F = np.array([[1, 0, dt, 0], [0, 1, 0, dt], [0, 0, 1, 0], [0, 0, 0, 1]], dtype=np.float64)
        self.kf.predict()
        self.age += 1
        self.coast_count += 1

    def update(self, bbox: list[float], confidence: float) -> None:
        cx = (bbox[0] + bbox[2]) / 2.0
        cy = (bbox[1] + bbox[3]) / 2.0
        self.kf.update(np.array([cx, cy]))
        self.w = bbox[2] - bbox[0]
        self.h = bbox[3] - bbox[1]
        self.last_conf = confidence
        self.coast_count = 0
        self.hit_streak += 1

    def bbox(self) -> list[float]:
        cx, cy = self.kf.x[0], self.kf.x[1]
        hw = self.w / 2.0
        hh = self.h / 2.0
        return [cx - hw, cy - hh, cx + hw, cy + hh]

    def velocity(self) -> tuple[float, float]:
        return float(self.kf.x[2]), float(self.kf.x[3])


class BallTracker:
    def __init__(
        self,
        max_coast: int = 10,
        confirmation_frames: int = 3,
        max_distance: float = 150.0,
        min_track_conf: float = 0.3,
        verbose: bool = False,
    ):
        self.max_coast = max_coast
        self.confirmation_frames = confirmation_frames
        self.max_distance = max_distance
        self.min_track_conf = min_track_conf
        self.verbose = verbose
        self._next_id = 0
        self._tracks: dict[int, list[Track]] = {}
        self._tick_counter: dict[int, int] = {}

    def _tracks_for(self, cam_id: int) -> list[Track]:
        if cam_id not in self._tracks:
            self._tracks[cam_id] = []
        return self._tracks[cam_id]

    def predict(self, cam_id: int, dt: float = 1.0) -> list[Detection]:
        tracks = self._tracks_for(cam_id)
        for t in tracks:
            t.predict(dt)
        tracks = self._remove_dead(cam_id)
        return [self._to_detection(t, cam_id) for t in tracks if t.status != "tentative"]

    def update(
        self,
        cam_id: int,
        detections: list[Detection],
        dt: float = 1.0,
    ) -> list[Detection]:
        if cam_id not in self._tick_counter:
            self._tick_counter[cam_id] = 0
        self._tick_counter[cam_id] += 1
        tick = self._tick_counter[cam_id]

        tracks = self._tracks_for(cam_id)

        for t in tracks:
            t.predict(dt)

        if self.verbose and (detections or tracks):
            print(f"\n--- cam={cam_id} tick={tick} (tracks={len(tracks)} dets={len(detections)}) ---")

        if not detections:
            if self.verbose and tracks:
                for t in tracks:
                    b = t.bbox()
                    print(
                        f"  track #{t.track_id} {t.status} coast={t.coast_count} pred=({b[0]:.0f},{b[1]:.0f},{b[2]:.0f},{b[3]:.0f}) v=({t.velocity()[0]:.1f},{t.velocity()[1]:.1f})"
                    )
            tracks = self._remove_dead(cam_id)
            return [self._to_detection(t, cam_id) for t in tracks if t.status != "tentative"]

        if self.verbose:
            print("  [DETECTIONS]")
            for j, d in enumerate(detections):
                cx = (d.bbox_xyxy[0] + d.bbox_xyxy[2]) / 2
                cy = (d.bbox_xyxy[1] + d.bbox_xyxy[3]) / 2
                w = d.bbox_xyxy[2] - d.bbox_xyxy[0]
                h = d.bbox_xyxy[3] - d.bbox_xyxy[1]
                print(f"    det[{j}] center=({cx:.0f},{cy:.0f}) size=({w:.1f}x{h:.1f}) conf={d.confidence:.3f}")
            if tracks:
                print("  [TRACK PREDICTIONS]")
                for i, t in enumerate(tracks):
                    b = t.bbox()
                    print(
                        f"    track #{t.track_id} {t.status} coast={t.coast_count} pred=({b[0]:.0f},{b[1]:.0f},{b[2]:.0f},{b[3]:.0f})"
                    )

        matched_tracks, matched_dets, unmatched_tracks, unmatched_dets = self._associate(
            tracks, detections, verbose=self.verbose
        )

        if self.verbose:
            print("  [ASSOCIATION RESULT]")
            for t, d in zip(matched_tracks, matched_dets):
                dcx = (d.bbox_xyxy[0] + d.bbox_xyxy[2]) / 2
                dcy = (d.bbox_xyxy[1] + d.bbox_xyxy[3]) / 2
                pb = t.bbox()
                pcx = (pb[0] + pb[2]) / 2
                pcy = (pb[1] + pb[3]) / 2
                dist = ((dcx - pcx) ** 2 + (dcy - pcy) ** 2) ** 0.5
                print(f"    MATCHED track #{t.track_id} -> det center=({dcx:.0f},{dcy:.0f}) dist={dist:.0f}px")
            for t in unmatched_tracks:
                print(f"    UNMATCHED track #{t.track_id} {t.status}")
            for d in unmatched_dets:
                dcx = (d.bbox_xyxy[0] + d.bbox_xyxy[2]) / 2
                dcy = (d.bbox_xyxy[1] + d.bbox_xyxy[3]) / 2
                print(f"    UNMATCHED det center=({dcx:.0f},{dcy:.0f}) -> NEW TRACK #{self._next_id}")

        for track, det in zip(matched_tracks, matched_dets):
            track.update(det.bbox_xyxy, det.confidence)

        for det in unmatched_dets:
            if det.confidence < self.min_track_conf:
                if self.verbose:
                    print(f"    REJECTED low-conf det ({det.confidence:.2f} < {self.min_track_conf})")
                continue
            track = Track(self._next_id, det.bbox_xyxy, det.confidence)
            self._next_id += 1
            tracks.append(track)

        # Delete unmatched tentative tracks immediately — no coast for ghosts
        deleted_tentative = [t for t in unmatched_tracks if t.status == "tentative"]
        for t in deleted_tentative:
            tracks.remove(t)
        if self.verbose and deleted_tentative:
            ids = [t.track_id for t in deleted_tentative]
            print(f"  => tracks DELETED (unmatched tentative): {ids}")

        tracks = self._remove_dead(cam_id)

        for t in tracks:
            if t.status == "tentative" and t.hit_streak >= self.confirmation_frames:
                if self.verbose:
                    print(f"  => track #{t.track_id} CONFIRMED (hit_streak={t.hit_streak})")
                t.status = "confirmed"

        return [self._to_detection(t, cam_id) for t in tracks if t.status != "tentative"]

    def _associate(
        self,
        tracks: list[Track],
        detections: list[Detection],
        verbose: bool = False,
    ) -> tuple[list[Track], list[Detection], list[Track], list[Detection]]:
        if not tracks or not detections:
            return [], [], list(tracks), list(detections)

        n_tracks = len(tracks)
        n_dets = len(detections)
        cost = np.zeros((n_tracks, n_dets))

        for i, track in enumerate(tracks):
            pb = track.bbox()
            pcx = (pb[0] + pb[2]) / 2
            pcy = (pb[1] + pb[3]) / 2
            for j, det in enumerate(detections):
                dcx = (det.bbox_xyxy[0] + det.bbox_xyxy[2]) / 2
                dcy = (det.bbox_xyxy[1] + det.bbox_xyxy[3]) / 2
                cost[i, j] = ((pcx - dcx) ** 2 + (pcy - dcy) ** 2) ** 0.5

        row_ind, col_ind = linear_sum_assignment(cost)

        if verbose:
            print("  [DISTANCE MATRIX] (px)")
            header = "       "
            for j in range(n_dets):
                header += f"  det[{j}]"
            print(header)
            for i in range(n_tracks):
                line = f"  trk[{i}] "
                for j in range(n_dets):
                    line += f"  {cost[i, j]:5.0f}"
                print(line)
            print(f"  Hungarian assignments: {list(zip(row_ind, col_ind))}")

        matched_tracks: list[Track] = []
        matched_dets: list[Detection] = []
        matched_t_idx: set[int] = set()
        matched_d_idx: set[int] = set()

        for r, c in zip(row_ind, col_ind):
            if cost[r, c] < self.max_distance:
                matched_tracks.append(tracks[r])
                matched_dets.append(detections[c])
                matched_t_idx.add(r)
                matched_d_idx.add(c)

        unmatched_t = [t for i, t in enumerate(tracks) if i not in matched_t_idx]
        unmatched_d = [d for i, d in enumerate(detections) if i not in matched_d_idx]
        return matched_tracks, matched_dets, unmatched_t, unmatched_d

    def _remove_dead(self, cam_id: int) -> list[Track]:
        """Drop tracks past max_coast; returns the surviving list (callers must use it)."""
        self._tracks[cam_id] = [t for t in self._tracks_for(cam_id) if t.coast_count <= self.max_coast]
        return self._tracks[cam_id]

    def _to_detection(self, track: Track, cam_id: int) -> Detection:
        bbox = track.bbox()
        vx, vy = track.velocity()
        return Detection(
            camera_id=cam_id,
            bbox_xyxy=bbox,
            confidence=track.last_conf,
            class_id=0,
            track_id=track.track_id,
            vx=vx,
            vy=vy,
            status="coasting" if track.coast_count > 0 else track.status,
            age=track.age,
        )
