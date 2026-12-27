"""ByteTrack-style multi-object tracker (Kalman filter + two-stage IoU association).

This is a self-contained implementation of the core ByteTrack ideas:
- high-confidence detections drive the first association against tracked + lost tracks;
- low-confidence detections are used in a second association for still-unmatched tracks;
- a constant-velocity Kalman filter predicts lost tracks so they keep their ID after short occlusions;
- lost tracks are dropped after a bounded buffer.

Only numpy and scipy are required. It is designed for person tracking (single class)
but class mismatches are rejected in the cost matrix.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.optimize import linear_sum_assignment

from store_assistant.domain import BBox, Detection, TrackedObject


def bbox_to_cxcyah(bbox: BBox) -> np.ndarray:
    w = max(bbox.width, 1e-6)
    h = max(bbox.height, 1e-6)
    return np.array([bbox.cx, bbox.cy, w / h, h], dtype=float)


def cxcyah_to_bbox(state: np.ndarray) -> BBox:
    cx, cy, aspect, height = (float(state[0]), float(state[1]), float(state[2]), float(state[3]))
    height = max(height, 1.0)
    width = max(aspect * height, 1.0)
    return BBox(cx - width / 2.0, cy - height / 2.0, cx + width / 2.0, cy + height / 2.0)


class KalmanFilter:
    """Constant-velocity Kalman filter on state [cx, cy, aspect, height, vx, vy, va, vh]."""

    def __init__(self) -> None:
        self.motion_mat = np.eye(8, dtype=float)
        for i in range(4):
            self.motion_mat[i, i + 4] = 1.0
        self.update_mat = np.eye(4, 8, dtype=float)
        self.std_weight_position = 1.0 / 20.0
        self.std_weight_velocity = 1.0 / 160.0

    def initiate(self, measurement: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        measurement = np.asarray(measurement, dtype=float)
        h = max(float(measurement[3]), 1.0)
        mean = np.r_[measurement, np.zeros(4, dtype=float)]
        std = [
            2 * self.std_weight_position * h,
            2 * self.std_weight_position * h,
            1e-2,
            2 * self.std_weight_position * h,
            10 * self.std_weight_velocity * h,
            10 * self.std_weight_velocity * h,
            10 * self.std_weight_velocity * h,
            10 * self.std_weight_velocity * h,
        ]
        covariance = np.diag(np.square(std))
        return mean, covariance

    def predict(self, mean: np.ndarray, covariance: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        h = max(float(mean[3]), 1.0)
        std_pos = [
            self.std_weight_position * h,
            self.std_weight_position * h,
            1e-2,
            self.std_weight_position * h,
        ]
        std_vel = [
            self.std_weight_velocity * h,
            self.std_weight_velocity * h,
            self.std_weight_velocity * h,
            self.std_weight_velocity * h,
        ]
        motion_cov = np.diag(np.square(np.r_[std_pos, std_vel]))
        mean = self.motion_mat @ mean
        covariance = self.motion_mat @ covariance @ self.motion_mat.T + motion_cov
        return mean, covariance

    def project(self, mean: np.ndarray, covariance: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        h = max(float(mean[3]), 1.0)
        std = [
            self.std_weight_position * h,
            self.std_weight_position * h,
            1e-2,
            self.std_weight_position * h,
        ]
        innovation_cov = np.diag(np.square(std))
        projected_mean = self.update_mat @ mean
        projected_cov = self.update_mat @ covariance @ self.update_mat.T + innovation_cov
        return projected_mean, projected_cov

    def update(
        self, mean: np.ndarray, covariance: np.ndarray, measurement: np.ndarray
    ) -> tuple[np.ndarray, np.ndarray]:
        measurement = np.asarray(measurement, dtype=float)
        projected_mean, projected_cov = self.project(mean, covariance)
        # K = P H^T S^-1  (S symmetric) = solve(S, H P)^T
        kalman_gain = np.linalg.solve(projected_cov, self.update_mat @ covariance).T
        innovation = measurement - projected_mean
        new_mean = mean + kalman_gain @ innovation
        new_covariance = covariance - kalman_gain @ projected_cov @ kalman_gain.T
        return new_mean, new_covariance


@dataclass(slots=True)
class STrack:
    track_id: int
    mean: np.ndarray
    covariance: np.ndarray
    score: float
    class_id: int
    label: str
    state: str
    start_frame: int
    frame_id: int
    hits: int = 1
    age: int = 0
    time_since_update: int = 0

    @classmethod
    def from_detection(
        cls, track_id: int, detection: Detection, frame_id: int, kalman: KalmanFilter
    ) -> "STrack":
        mean, covariance = kalman.initiate(bbox_to_cxcyah(detection.bbox))
        return cls(
            track_id=track_id,
            mean=mean,
            covariance=covariance,
            score=float(detection.confidence),
            class_id=int(detection.class_id),
            label=detection.label,
            state="tracked",
            start_frame=frame_id,
            frame_id=frame_id,
            hits=1,
            age=0,
            time_since_update=0,
        )

    @property
    def bbox(self) -> BBox:
        return cxcyah_to_bbox(self.mean)

    def predict(self, kalman: KalmanFilter) -> None:
        self.mean, self.covariance = kalman.predict(self.mean, self.covariance)
        self.age += 1
        self.time_since_update += 1

    def update(self, detection: Detection, frame_id: int, kalman: KalmanFilter) -> None:
        self.mean, self.covariance = kalman.update(
            self.mean, self.covariance, bbox_to_cxcyah(detection.bbox)
        )
        self.score = float(detection.confidence)
        self.class_id = int(detection.class_id)
        self.label = detection.label
        self.state = "tracked"
        self.frame_id = frame_id
        self.hits += 1
        self.time_since_update = 0

    def mark_lost(self) -> None:
        self.state = "lost"

    def mark_removed(self) -> None:
        self.state = "removed"

    def to_tracked(self) -> TrackedObject:
        return TrackedObject(
            track_id=self.track_id,
            bbox=self.bbox,
            confidence=self.score,
            class_id=self.class_id,
            label=self.label,
            state="tracked",
            age=self.age,
            hits=self.hits,
            frames_since_update=self.time_since_update,
        )


class ByteTrack:
    """Two-stage IoU tracker with Kalman prediction for occlusions."""

    def __init__(
        self,
        *,
        track_thresh: float = 0.5,
        low_thresh: float = 0.1,
        match_thresh: float = 0.8,
        second_match_thresh: float = 0.5,
        track_buffer: int = 30,
        min_box_area: float = 10.0,
        frame_rate: float = 30.0,
    ) -> None:
        if not (0.0 <= low_thresh <= track_thresh <= 1.0):
            raise ValueError("Expected 0 <= low_thresh <= track_thresh <= 1")
        if not (0.0 <= match_thresh <= 1.0) or not (0.0 <= second_match_thresh <= 1.0):
            raise ValueError("match thresholds must be in [0, 1]")
        if track_buffer < 0:
            raise ValueError("track_buffer must be >= 0")
        self.track_thresh = float(track_thresh)
        self.low_thresh = float(low_thresh)
        self.match_thresh = float(match_thresh)
        self.second_match_thresh = float(second_match_thresh)
        self.track_buffer = int(track_buffer)
        self.min_box_area = float(min_box_area)
        self.frame_rate = float(frame_rate) if frame_rate and frame_rate > 0 else 30.0
        self.kalman = KalmanFilter()
        self.tracked_tracks: list[STrack] = []
        self.lost_tracks: list[STrack] = []
        self.frame_id = 0
        self._next_id = 1
        self._update_max_time_lost()

    def _update_max_time_lost(self) -> None:
        self.max_time_lost = max(1, int(self.frame_rate / 30.0 * self.track_buffer))

    def set_frame_rate(self, frame_rate: float) -> None:
        if frame_rate and frame_rate > 0:
            self.frame_rate = float(frame_rate)
            self._update_max_time_lost()

    def reset(self) -> None:
        self.tracked_tracks = []
        self.lost_tracks = []
        self.frame_id = 0
        self._next_id = 1

    def _iou_cost(self, tracks: list[STrack], detections: list[Detection]) -> np.ndarray:
        cost = np.ones((len(tracks), len(detections)), dtype=float)
        for i, track in enumerate(tracks):
            track_box = track.bbox
            for j, det in enumerate(detections):
                if track.class_id != det.class_id:
                    cost[i, j] = 1.0
                else:
                    cost[i, j] = 1.0 - track_box.iou(det.bbox)
        return cost

    @staticmethod
    def _assign(
        cost: np.ndarray, threshold: float
    ) -> tuple[list[tuple[int, int]], list[int], list[int]]:
        rows, cols = cost.shape
        if rows == 0 or cols == 0:
            return [], list(range(rows)), list(range(cols))
        row_ind, col_ind = linear_sum_assignment(cost)
        matches: list[tuple[int, int]] = []
        matched_rows: set[int] = set()
        matched_cols: set[int] = set()
        for r, c in zip(row_ind, col_ind):
            if cost[r, c] <= threshold:
                matches.append((int(r), int(c)))
                matched_rows.add(int(r))
                matched_cols.add(int(c))
        unmatched_rows = [r for r in range(rows) if r not in matched_rows]
        unmatched_cols = [c for c in range(cols) if c not in matched_cols]
        return matches, unmatched_rows, unmatched_cols

    def update(
        self, detections: list[Detection], frame_rate: float | None = None
    ) -> list[TrackedObject]:
        self.frame_id += 1
        if frame_rate is not None and frame_rate > 0 and abs(frame_rate - self.frame_rate) > 1e-9:
            self.set_frame_rate(frame_rate)

        valid = [
            det
            for det in detections
            if det.bbox.area >= self.min_box_area and det.confidence >= self.low_thresh
        ]
        high = [det for det in valid if det.confidence >= self.track_thresh]
        low = [det for det in valid if det.confidence < self.track_thresh]

        for track in self.tracked_tracks:
            track.predict(self.kalman)
        for track in self.lost_tracks:
            track.predict(self.kalman)

        pool = self.tracked_tracks + self.lost_tracks
        cost_first = self._iou_cost(pool, high)
        matches1, unmatched_pool_idx, unmatched_high_idx = self._assign(cost_first, self.match_thresh)

        updated: list[STrack] = []
        for track_idx, det_idx in matches1:
            track = pool[track_idx]
            track.update(high[det_idx], self.frame_id, self.kalman)
            updated.append(track)

        unmatched_tracked = [
            pool[idx] for idx in unmatched_pool_idx if pool[idx].state == "tracked"
        ]
        unmatched_lost = [pool[idx] for idx in unmatched_pool_idx if pool[idx].state == "lost"]

        cost_second = self._iou_cost(unmatched_tracked, low)
        matches2, unmatched_tracked_idx, _ = self._assign(cost_second, self.second_match_thresh)
        for track_idx, det_idx in matches2:
            track = unmatched_tracked[track_idx]
            track.update(low[det_idx], self.frame_id, self.kalman)
            updated.append(track)

        newly_lost: list[STrack] = []
        for idx in unmatched_tracked_idx:
            track = unmatched_tracked[idx]
            track.mark_lost()
            newly_lost.append(track)

        still_lost: list[STrack] = []
        for track in unmatched_lost:
            if track.time_since_update > self.max_time_lost:
                track.mark_removed()
            else:
                still_lost.append(track)

        new_tracks: list[STrack] = []
        for det_idx in unmatched_high_idx:
            track = STrack.from_detection(self._next_id, high[det_idx], self.frame_id, self.kalman)
            self._next_id += 1
            new_tracks.append(track)
            updated.append(track)

        updated.sort(key=lambda t: t.track_id)
        self.tracked_tracks = updated
        self.lost_tracks = still_lost + newly_lost
        return [track.to_tracked() for track in updated]

    @property
    def active_track_ids(self) -> list[int]:
        return [t.track_id for t in self.tracked_tracks]
