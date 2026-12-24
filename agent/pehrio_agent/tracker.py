"""Follows detections from frame to frame so that rules can reason about "the same person"."""

import itertools
from collections import deque
from dataclasses import dataclass, field

from .detector import Detection

BAGS = {"backpack", "handbag", "suitcase"}


def group(label: str) -> str:
    """Labels a detector often swaps between frames for one and the same thing."""
    return "vehicle" if label in {"car", "truck", "bus"} else "bag" if label in BAGS else label


def iou(a, b) -> float:
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    inter = w * h
    return inter / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter)


@dataclass
class Track:
    id: int
    label: str
    score: float
    box: tuple
    born: float
    seen: float
    hits: int = 1
    velocity: tuple = (0.0, 0.0)
    path: deque = field(default_factory=lambda: deque(maxlen=60))  # (time, foot x, foot y)

    @property
    def foot(self) -> tuple[float, float]:
        return (self.box[0] + self.box[2]) / 2, self.box[3]

    @property
    def centre(self) -> tuple[float, float]:
        return (self.box[0] + self.box[2]) / 2, (self.box[1] + self.box[3]) / 2

    def ahead(self, now: float) -> tuple:
        dt = min(now - self.seen, 1.0)
        dx, dy = self.velocity[0] * dt, self.velocity[1] * dt
        return self.box[0] + dx, self.box[1] + dy, self.box[2] + dx, self.box[3] + dy


class Tracker:
    """Two passes, as in ByteTrack: sure detections first, then weak ones, which may only continue a track
    and never start one. That keeps people followed through partial cover without inventing new ones."""

    def __init__(self, sure: float = 0.45, forget: float = 2.5):
        self.sure, self.forget = sure, forget
        self.tracks: list[Track] = []
        self._ids = itertools.count(1)

    @staticmethod
    def _affinity(track: Track, d: Detection, now: float) -> float:
        if group(track.label) != group(d.label):
            return 0.0
        a, b = track.ahead(now), d.box
        overlap = max(iou(a, b), iou(track.box, b))
        # Slow frame rates: a walker may not overlap their last box at all, so nearness counts as well.
        ha, hb = a[3] - a[1], b[3] - b[1]
        size = max(ha, hb, 1e-6)
        if min(ha, hb) / size < 0.5:
            return overlap
        dist = (((a[0] + a[2] - b[0] - b[2]) / 2) ** 2 + ((a[1] + a[3] - b[1] - b[3]) / 2) ** 2) ** 0.5
        return max(overlap, 0.45 * (1 - dist / (0.6 * size)))

    def _match(self, tracks, detections, now, least):
        pairs = sorted(
            ((s, t, d) for t in tracks for d in detections if (s := self._affinity(t, d, now)) > least),
            key=lambda p: -p[0],
        )
        used_t, used_d = set(), set()
        for _, t, d in pairs:
            if t.id in used_t or id(d) in used_d:
                continue
            used_t.add(t.id)
            used_d.add(id(d))
            dt = max(now - t.seen, 1e-3)
            cx, cy = t.centre
            nx, ny = (d.box[0] + d.box[2]) / 2, (d.box[1] + d.box[3]) / 2
            t.velocity = (0.5 * t.velocity[0] + 0.5 * (nx - cx) / dt, 0.5 * t.velocity[1] + 0.5 * (ny - cy) / dt)
            t.box, t.score, t.seen, t.hits = d.box, d.score, now, t.hits + 1
            if group(d.label) == d.label or d.score > 0.6:
                t.label = d.label
            t.path.append((now, *t.foot))
        return ([t for t in tracks if t.id not in used_t], [d for d in detections if id(d) not in used_d])

    def update(self, detections: list[Detection], now: float) -> list[Track]:
        """Returns tracks seen in this frame and confirmed by at least two sightings."""
        sure = [d for d in detections if d.score >= self.sure]
        weak = [d for d in detections if d.score < self.sure]
        left, fresh = self._match(self.tracks, sure, now, 0.12)
        self._match(left, weak, now, 0.3)
        for d in fresh:
            t = Track(next(self._ids), d.label, d.score, d.box, now, now)
            t.path.append((now, *t.foot))
            self.tracks.append(t)
        self.tracks = [t for t in self.tracks if now - t.seen <= (self.forget if t.hits > 2 else 1.0)]
        return [t for t in self.tracks if t.hits >= 2]
