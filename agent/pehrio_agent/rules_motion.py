"""Rules about how people and vehicles move, or don't."""

from collections import deque
from dataclasses import dataclass

import numpy as np

from .rules import Finding, Rule, inside, words
from .scene_ai import motion_grey
from .tracker import iou

VEHICLES = {"car", "truck", "bus", "motorcycle"}


@dataclass
class Post:
    box: tuple
    since: float
    seen: float
    told: bool = False


class Posts:
    """Remembers by place, not by track: a parked car hidden by a passer-by is still the same parked car."""

    def __init__(self, forget: float):
        self.forget, self.posts = forget, []

    def update(self, boxes: list, now: float, stirred=lambda box: False) -> list[Post]:
        free = list(boxes)
        for p in self.posts:
            best = max(free, key=lambda b: iou(p.box, b), default=None)
            if best is None or iou(p.box, best) < 0.45:
                continue
            free.remove(best)
            if stirred(best):
                p.since, p.told = now, False
            p.seen = now
            # The first box stays the measure, so that slow creeping adds up to a move.
        self.posts = [p for p in self.posts if now - p.seen <= self.forget] + [Post(b, now, now) for b in free]
        return [p for p in self.posts if p.seen == now]


class Parking(Rule):
    def __init__(self, spec):
        super().__init__(spec)
        self.posts = Posts(forget=30)

    def reset(self):
        self.posts.posts.clear()

    def check(self, scene):
        here = [t.box for t in scene.now_seen(VEHICLES) if inside(self.zone, t.centre) or inside(self.zone, t.foot)]
        for p in self.posts.update(here, scene.now):
            if not p.told and scene.now - p.since >= self.seconds and self.may_speak(scene.now):
                p.told = True
                stayed = words(scene.now - p.since)
                return Finding(
                    "Vehicle parked where it shouldn't be", f"There for {stayed}. Rule: {self.name}", [p.box]
                )
        return None


class Still(Rule):
    def __init__(self, spec):
        super().__init__(spec)
        self.posts, self.greys = Posts(forget=20), deque(maxlen=12)

    def reset(self):
        self.posts.posts.clear()
        self.greys.clear()

    def check(self, scene):
        grey = motion_grey(scene.frame)
        old = self.greys[0][1] if self.greys and scene.now - self.greys[0][0] > 0.6 else None
        self.greys.append((scene.now, grey))

        def stirred(b):
            if old is None:
                return False
            part = np.s_[int(b[1] * 240) : int(b[3] * 240) + 1, int(b[0] * 320) : int(b[2] * 320) + 1]
            return bool((np.abs(grey[part].astype(int) - old[part]) > 16).mean() > 0.012)

        # Tiny far-away boxes are too often posts and signs to raise an alarm about someone's health.
        tall = 60 / scene.frame.shape[0]
        people = [t for t in scene.now_seen({"person"}) if t.box[3] - t.box[1] >= tall]
        here = [t.box for t in people if inside(self.zone, t.centre)]
        for p in self.posts.update(here, scene.now, stirred):
            if not p.told and scene.now - p.since >= self.seconds and self.may_speak(scene.now):
                p.told = True
                gone = words(scene.now - p.since)
                return Finding(
                    "No movement", f"A person has not moved for {gone}. Go and check. Rule: {self.name}", [p.box]
                )
        return None


def pace(track, scene, span: float = 1.0) -> float:
    """Speed over the last second in own heights per second; 0 when it can't be judged."""
    if track.box[3] > 0.985 or track.box[1] < 0.015:  # cut off by the edge: the foot point is not real
        return 0.0
    old = [p for p in track.path if 0.7 * span <= scene.now - p[0] <= 1.6 * span]
    if not old:
        return 0.0
    t, x, y = old[-1]
    h, w = scene.frame.shape[:2]
    tall = (track.box[3] - track.box[1]) * h
    return float(np.hypot((track.foot[0] - x) * w, (track.foot[1] - y) * h) / tall / (scene.now - t))


class Running(Rule):
    def __init__(self, spec):
        super().__init__(spec)
        self.since: dict = {}

    def reset(self):
        self.since.clear()

    def check(self, scene):
        alive = {t.id for t in scene.tracks}
        self.since = {k: v for k, v in self.since.items() if k in alive}
        riding = [t.box for t in scene.now_seen({"bicycle", "motorcycle"})]
        for t in scene.now_seen({"person"}):
            on_wheels = any(b[0] < t.centre[0] < b[2] and b[1] < t.box[3] for b in riding)
            if on_wheels or not inside(self.zone, t.foot) or pace(t, scene) < self.params["speed"]:
                self.since.pop(t.id, None)
            elif scene.now - self.since.setdefault(t.id, scene.now) >= self.seconds and self.may_speak(scene.now):
                return Finding("Person running", f"Rule: {self.name}", [t.box])
        return None


class Surge(Rule):
    def __init__(self, spec):
        super().__init__(spec)
        self.counts: deque = deque()

    def reset(self):
        self.counts.clear()

    def check(self, scene):
        here = [t.box for t in scene.people() if inside(self.zone, t.foot)]
        self.counts.append((scene.now, len(here)))
        while scene.now - self.counts[0][0] > self.seconds:
            self.counts.popleft()
        lately = [n for t, n in self.counts if scene.now - t <= 1.5]
        # Two calm seconds have to come first, or a camera that starts on a full hall would call it a rush.
        before = [n for t, n in self.counts if scene.now - t > 1.5]
        if len(lately) < 3 or len(before) < 5:
            return None
        grown = int(np.median(lately)) - int(np.percentile(before, 10))
        if grown < self.params["people"] or not self.may_speak(scene.now):
            return None
        self.counts.clear()
        return Finding("Sudden crowd", f"{grown} more people within {words(self.seconds)}. Rule: {self.name}", here)


class TooClose(Rule):
    def __init__(self, spec):
        super().__init__(spec)
        self.since: dict = {}

    def reset(self):
        self.since.clear()

    def check(self, scene):
        h, w = scene.frame.shape[:2]
        near = {}
        for t in scene.now_seen({"person"}):
            if not inside(self.zone, t.foot):
                continue
            tall = (t.box[3] - t.box[1]) * h
            for v in scene.now_seen(VEHICLES - {"motorcycle"}):
                # A driver sits inside the vehicle's box with the feet well above its wheels.
                if t.box[0] > v.box[0] and t.box[2] < v.box[2] and t.box[3] < v.box[3] - 0.12 * (v.box[3] - v.box[1]):
                    continue
                side = max(0.0, v.box[0] - t.box[2], t.box[0] - v.box[2]) * w
                depth = max(0.0, abs(t.box[3] - v.box[3]) * h - 0.25 * tall)
                if np.hypot(side, 2 * depth) < self.params["distance"] * tall:
                    near[t.id] = [t.box, v.box]
        self.since = {k: self.since.get(k, scene.now) for k in near}
        for k, boxes in near.items():
            if scene.now - self.since[k] >= self.seconds and self.may_speak(scene.now):
                return Finding("Person too close to a vehicle", f"Rule: {self.name}", boxes)
        return None


class Jam(Rule):
    since = None

    def reset(self):
        self.since = None

    def check(self, scene):
        slow = [t.box for t in scene.now_seen(VEHICLES) if inside(self.zone, t.foot) and pace(t, scene) < 0.25]
        if len(slow) < self.params["vehicles"]:
            self.since = None
            return None
        self.since = self.since if self.since is not None else scene.now
        if scene.now - self.since < self.seconds:
            return None
        return Finding("Traffic jam", f"{len(slow)} vehicles standing or crawling. Rule: {self.name}", slow)


class Spaces(Rule):
    def __init__(self, spec):
        super().__init__(spec)
        self.counts, self.full = deque(maxlen=9), False
        self.level: dict | None = None

    def check(self, scene):
        here = [t.box for t in scene.now_seen(VEHICLES) if inside(self.zone, t.centre) or inside(self.zone, t.foot)]
        self.counts.append(len(here))
        n, room = int(np.median(self.counts)), int(self.params["capacity"])
        self.level = {"count": n, "capacity": room}
        was, self.full = self.full, len(self.counts) == 9 and n >= room
        if self.full and not was and self.params["alert_on"] == "full":
            return Finding("Parking is full", f"{n} vehicles, {room} spaces. Rule: {self.name}", here)
        return None


class Lane(Rule):
    """An arrow along a road. Vehicles are followed by how far along the arrow they are: 0 at its tail, 1 at its tip."""

    WIDTH = 0.35  # how far beside the arrow a vehicle still counts, in arrow lengths

    def __init__(self, spec):
        super().__init__(spec)
        self.trips: dict[int, list] = {}
        self.told: set = set()

    def reset(self):
        self.trips.clear()
        self.told.clear()

    def along(self, scene, point) -> tuple[float, float]:
        h, w = scene.frame.shape[:2]
        (ax, ay), (bx, by) = self.zone
        dx, dy = (bx - ax) * w, (by - ay) * h
        px, py = (point[0] - ax) * w, (point[1] - ay) * h
        length = dx * dx + dy * dy
        return (px * dx + py * dy) / length, (px * dy - py * dx) / length

    def follow(self, scene):
        alive = {t.id for t in scene.tracks}
        self.trips = {k: v for k, v in self.trips.items() if k in alive}
        self.told &= alive
        for t in scene.now_seen(VEHICLES):
            if t.box[0] < 0.004 or t.box[2] > 0.996 or t.box[3] > 0.996:
                continue  # half out of the picture: its middle is not its middle
            k, side = self.along(scene, t.foot)
            if abs(side) <= self.WIDTH and -0.3 <= k <= 1.3 and t.id not in self.told:
                trip = self.trips.setdefault(t.id, [])
                trip.append((scene.now, k))
                yield t, trip


class WrongWay(Lane):
    def check(self, scene):
        for t, trip in self.follow(scene):
            back = max(k for _, k in trip) - trip[-1][1]
            falling = [b <= a + 0.02 for (_, a), (_, b) in zip(trip, trip[1:], strict=False)]
            if back > 0.35 and len(trip) >= 4 and np.mean(falling[-6:]) > 0.7 and self.may_speak(scene.now):
                self.told.add(t.id)
                return Finding("Vehicle going the wrong way", f"Rule: {self.name}", [t.box])
        return None


class Speeding(Lane):
    A, B = 0.15, 0.85

    @staticmethod
    def passed(trip, at: float) -> float | None:
        for (t0, a), (t1, b) in zip(trip, trip[1:], strict=False):
            if a != b and min(a, b) <= at <= max(a, b):
                return t0 + (t1 - t0) * (at - a) / (b - a)
        return None

    def check(self, scene):
        for t, trip in self.follow(scene):
            a, b = self.passed(trip, self.A), self.passed(trip, self.B)
            if a is None or b is None or a == b:
                continue
            self.told.add(t.id)
            kmh = (self.B - self.A) * self.params["metres"] / abs(b - a) * 3.6
            if kmh > self.params["limit"] and self.may_speak(scene.now):
                return Finding("Vehicle too fast", f"About {kmh:.0f} km/h, an estimate. Rule: {self.name}", [t.box])
        return None


KINDS = {"parking": Parking, "still": Still, "running": Running, "surge": Surge, "too_close": TooClose, "jam": Jam,
         "spaces": Spaces, "wrong_way": WrongWay, "speeding": Speeding}  # fmt: skip
