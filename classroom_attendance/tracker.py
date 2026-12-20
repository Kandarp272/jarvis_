"""IoU + constant-velocity tracker. Recognition is attached to tracks, not frames."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


def iou(a, b) -> float:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    area_b = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    return inter / max(area_a + area_b - inter, 1e-9)


@dataclass
class Track:
    id: int
    bbox: tuple[float, float, float, float]
    landmarks: Any = None
    score: float = 0.0
    velocity: tuple[float, float] = (0.0, 0.0)
    age: int = 0
    hits: int = 0
    missed: int = 0
    first_seen: float = 0.0
    last_seen: float = 0.0
    last_recognised: float = -1e9
    identity: str | None = None
    similarity: float = 0.0
    margin: float = 0.0
    status: str = "new"
    votes: list = field(default_factory=list)
    best_crops: list = field(default_factory=list)
    embedding: Any = None
    liveness: float | None = None

    def predicted(self, dt: float):
        x1, y1, x2, y2 = self.bbox
        dx, dy = self.velocity[0] * dt, self.velocity[1] * dt
        return (x1 + dx, y1 + dy, x2 + dx, y2 + dy)


class Tracker:
    """Greedy IoU association with a short coasting period for missed faces."""

    def __init__(self, iou_threshold: float = 0.3, max_missed: int = 15, max_tracks: int = 80):
        self.iou_threshold = iou_threshold
        self.max_missed = max_missed
        self.max_tracks = max_tracks
        self._tracks: dict[int, Track] = {}
        self._next = 1

    def update(self, detections: list, now: float) -> list[Track]:
        """Associate this frame's detections. Returns the tracks matched now."""
        for t in self._tracks.values():
            t.age += 1
        pairs = []
        for tid, tr in self._tracks.items():
            for di, det in enumerate(detections):
                pairs.append((iou(tr.predicted(1.0), det.bbox), tid, di))
        pairs.sort(reverse=True)
        used_t, used_d, active = set(), set(), []
        for overlap, tid, di in pairs:
            if overlap < self.iou_threshold or tid in used_t or di in used_d:
                continue
            tr, det = self._tracks[tid], detections[di]
            dt = max(1e-3, now - tr.last_seen) if tr.last_seen else 1.0
            dx = (det.bbox[0] - tr.bbox[0]) / max(1, tr.missed + 1)
            dy = (det.bbox[1] - tr.bbox[1]) / max(1, tr.missed + 1)
            tr.velocity = (0.5 * tr.velocity[0] + 0.5 * dx, 0.5 * tr.velocity[1] + 0.5 * dy)
            tr.bbox, tr.landmarks, tr.score = det.bbox, det.landmarks, det.score
            tr.hits += 1
            tr.missed = 0
            tr.last_seen = now
            used_t.add(tid)
            used_d.add(di)
            active.append(tr)
        for tid, tr in list(self._tracks.items()):
            if tid not in used_t:
                tr.missed += 1
        for di, det in enumerate(detections):
            if di in used_d or len(self._tracks) >= self.max_tracks:
                continue
            tr = Track(id=self._next, bbox=det.bbox, landmarks=det.landmarks,
                       score=det.score, first_seen=now, last_seen=now, hits=1)
            self._next += 1
            self._tracks[tr.id] = tr
            active.append(tr)
        for tid, tr in list(self._tracks.items()):
            if tr.missed > self.max_missed:
                self._tracks.pop(tid, None)
        return active

    def all(self) -> list[Track]:
        return list(self._tracks.values())

    def reset(self) -> None:
        self._tracks.clear()
        self._next = 1
