"""Each rule looks at one camera and says when something deserves an alert.

Times are seconds on a clock that only moves forward, so a corrected system clock can't confuse a rule.
"""

from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

import cv2
import numpy as np

from .tracker import BAGS, Track
from .vision import FireSpotter, ItemGuard, TamperSpotter

EVERY_PICTURE = {"fire", "tamper"}  # the rest runs only on pictures the detector looked at
NEEDS_SCENE_AI = {"weapon", "fight", "fall", "ppe", "smoke", "smoking"}


@dataclass
class Scene:
    now: float
    frame: np.ndarray
    tracks: list[Track]  # confirmed; includes ones briefly out of sight
    looker: object = None  # scene_ai.Looker
    custom: object = None  # (model name, frame) -> detections
    people_boxes: list = field(default_factory=list)  # where people were at the last look, for every frame

    def people(self) -> list[Track]:
        return [t for t in self.tracks if t.label == "person"]

    def now_seen(self, labels) -> list[Track]:
        return [t for t in self.tracks if t.label in labels and t.seen == self.now]


@dataclass
class Finding:
    title: str
    detail: str = ""
    boxes: list = field(default_factory=list)  # drawn on the picture that goes with the alert
    frame: object = None  # another picture than the newest one, when that shows more


def inside(zone, point) -> bool:
    if not zone:
        return True
    poly = np.array(zone, np.float32).reshape(-1, 1, 2) * 1000
    return cv2.pointPolygonTest(poly, (point[0] * 1000, point[1] * 1000), False) >= 0


def in_schedule(schedule: dict | None, now: datetime) -> bool:
    """A window that ends before it starts runs past midnight and belongs to the day it started on."""
    if not schedule:
        return True
    clock, start, end = now.strftime("%H:%M"), schedule["start"], schedule["end"]
    today, yesterday = now.weekday(), (now.weekday() - 1) % 7
    if start == end:
        return today in schedule["days"]
    if start < end:
        return today in schedule["days"] and start <= clock < end
    return (today in schedule["days"] and clock >= start) or (yesterday in schedule["days"] and clock < end)


def words(seconds: float) -> str:
    s = int(seconds)
    if s < 90:
        return f"{s} seconds" if s != 1 else "1 second"
    return f"{s // 60} minutes"


class Rule:
    def __init__(self, spec: dict):
        self.id, self.name, self.kind = spec["id"], spec["name"], spec["kind"]
        self.zone, self.params, self.schedule = spec["zone"], spec["params"], spec["schedule"]
        self.cooldown = spec["cooldown_seconds"]
        self.seconds = float(self.params.get("seconds", 0))
        self.last_fired = -1e9

    def check(self, scene: Scene) -> Finding | None:
        raise NotImplementedError

    def may_speak(self, now: float) -> bool:
        return now - self.last_fired >= self.cooldown

    def reset(self):
        """Forgets anything timed. Called while the rule is off by schedule."""

    def step(self, scene: Scene, clock: datetime) -> Finding | None:
        if not in_schedule(self.schedule, clock):
            self.reset()
            return None
        found = self.check(scene)
        if found and scene.now - self.last_fired >= self.cooldown:
            self.last_fired = scene.now
            return found
        return None


class StayRule(Rule):
    """Something of a given kind stays inside the area long enough. Reported once per visit."""

    def __init__(self, spec):
        super().__init__(spec)
        self.entered: dict[int, float] = {}
        self.outside: dict[int, float] = {}
        self.told: set[int] = set()

    def reset(self):
        self.entered.clear()
        self.outside.clear()
        self.told.clear()

    def wanted(self, t: Track) -> bool:
        return t.label == "person"

    def finding(self, t: Track, stayed: float) -> Finding:
        raise NotImplementedError

    def check(self, scene):
        alive, found = {t.id for t in scene.tracks}, None
        for t in scene.tracks:
            if not self.wanted(t):
                continue
            if not inside(self.zone, t.foot):
                # One second of grace: boxes tremble at the edge of an area.
                if scene.now - self.outside.setdefault(t.id, scene.now) > 1.0:
                    self.entered.pop(t.id, None)
                    self.told.discard(t.id)
                continue
            self.outside.pop(t.id, None)
            stayed = scene.now - self.entered.setdefault(t.id, scene.now)
            if stayed >= self.seconds and t.id not in self.told and t.seen == scene.now:
                if scene.now - self.last_fired >= self.cooldown:
                    self.told.add(t.id)
                    found = found or self.finding(t, stayed)
        for gone in set(self.entered) - alive:
            self.entered.pop(gone)
        self.told &= alive
        self.outside = {k: v for k, v in self.outside.items() if k in alive}
        return found


class Intrusion(StayRule):
    def finding(self, t, stayed):
        return Finding("Person in a restricted area", f"Rule: {self.name}", [t.box])


class Loitering(StayRule):
    def finding(self, t, stayed):
        return Finding("Person staying too long", f"In the area for {words(stayed)}. Rule: {self.name}", [t.box])


class ObjectSeen(StayRule):
    def wanted(self, t):
        return t.label in self.params["classes"]

    def finding(self, t, stayed):
        name = {"cell phone": "mobile phone"}.get(t.label, t.label).capitalize()
        return Finding(f"{name} seen", f"In the area for {words(stayed)}. Rule: {self.name}", [t.box])


class Unattended(StayRule):
    def __init__(self, spec):
        super().__init__(spec)
        self.anchor: dict[int, tuple] = {}

    def reset(self):
        super().reset()
        self.anchor.clear()

    def wanted(self, t):
        return t.label in BAGS

    def check(self, scene):
        people = scene.people()
        for t in scene.tracks:
            if t.label not in BAGS:
                continue
            w, h = t.box[2] - t.box[0], t.box[3] - t.box[1]
            cx, cy = t.centre
            ax, ay = self.anchor.setdefault(t.id, (cx, cy))
            moved = abs(cx - ax) > max(0.6 * w, 0.01) or abs(cy - ay) > max(0.6 * h, 0.01)
            # "Near" is measured in body widths, which follows the perspective of the picture.
            near = any(
                p.box[0] - (p.box[2] - p.box[0]) < cx < p.box[2] + (p.box[2] - p.box[0])
                and p.box[1] < cy < p.box[3] + 0.3 * (p.box[3] - p.box[1])
                for p in people
            )
            if moved or near:
                self.anchor[t.id] = (cx, cy)
                self.entered[t.id] = scene.now
                self.told.discard(t.id)
        alive = {t.id for t in scene.tracks}
        self.anchor = {k: v for k, v in self.anchor.items() if k in alive}
        return super().check(scene)

    def finding(self, t, stayed):
        return Finding("Bag left behind", f"Nobody near it for {words(stayed)}. Rule: {self.name}", [t.box])


class Crowd(Rule):
    since = None

    def reset(self):
        self.since = None

    def check(self, scene):
        here = [t for t in scene.people() if inside(self.zone, t.foot)]
        if len(here) <= self.params["max_people"]:
            self.since = None
            return None
        self.since = self.since if self.since is not None else scene.now
        if scene.now - self.since < self.seconds:
            return None
        return Finding(
            "Too many people",
            f"{len(here)} people, the limit is {self.params['max_people']}. Rule: {self.name}",
            [t.box for t in here],
        )


class Unstaffed(Rule):
    since, told = None, False

    def reset(self):
        self.since, self.told = None, False

    def check(self, scene):
        # Someone behind a counter is often visible only from the waist up: any overlap of the
        # person's middle with the area counts, not only their feet.
        if any(inside(self.zone, t.foot) or inside(self.zone, t.centre) for t in scene.people()):
            self.since, self.told = None, False
            return None
        self.since = self.since if self.since is not None else scene.now
        gone = scene.now - self.since
        if self.told or gone < self.seconds:
            return None
        self.told = True
        return Finding("Counter left empty", f"Nobody there for {words(gone)}. Rule: {self.name}")


class Line(Rule):
    """Counts crossings of the line from A to B. "In" is towards the right-hand side when walking from A to B
    on the picture; the web app draws an arrow for it."""

    MARGIN = 0.012  # how far past the line a person must get, so that standing on it counts nothing

    def __init__(self, spec):
        super().__init__(spec)
        self.side: dict[int, tuple[int, tuple]] = {}
        self.entered = self.exited = 0

    def distance(self, p) -> float:
        (ax, ay), (bx, by) = self.zone
        dx, dy = bx - ax, by - ay
        return (dx * (p[1] - ay) - dy * (p[0] - ax)) / (dx * dx + dy * dy) ** 0.5

    def crosses(self, p, q) -> bool:
        """Whether the way from p to q passes between the ends of the line."""
        (ax, ay), (bx, by) = self.zone
        dp, dq = self.distance(p), self.distance(q)
        if dp == dq:
            return False
        k = dp / (dp - dq)
        x, y = p[0] + (q[0] - p[0]) * k, p[1] + (q[1] - p[1]) * k
        dx, dy = bx - ax, by - ay
        return -0.02 <= ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy) <= 1.02

    def check(self, scene):
        found, vehicles = None, self.params.get("what") == "vehicles"
        for t in scene.now_seen({"car", "truck", "bus", "motorcycle"} if vehicles else {"person"}):
            d = self.distance(t.foot)
            if abs(d) < self.MARGIN:
                continue
            side, before = (1 if d > 0 else -1), self.side.get(t.id)
            if before and before[0] != side and self.crosses(before[1], t.foot):
                way = "in" if side > 0 else "out"
                self.entered += side > 0
                self.exited += side < 0
                if self.params["alert_on"] in (way, "any"):
                    found = Finding(f"{'Vehicle' if vehicles else 'Person'} went {way}", f"Rule: {self.name}", [t.box])
            self.side[t.id] = (side, t.foot)
        alive = {t.id for t in scene.tracks}
        self.side = {k: v for k, v in self.side.items() if k in alive}
        return found

    def take_counts(self) -> tuple[int, int]:
        out = self.entered, self.exited
        self.entered = self.exited = 0
        return out


class Removed(Rule):
    def __init__(self, spec):
        super().__init__(spec)
        self.guard = ItemGuard(self.zone)
        self.visit = None  # (time, picture, boxes) of the last person at the spot

    def reset(self):
        self.guard.accept()
        self.visit = None

    def check(self, scene):
        here = [t.box for t in scene.now_seen({"person"}) if self.guard.covered_by(t.box)]
        if here and self.guard.changed_since is None:
            # Once the spot has changed, later passers-by must not replace the person who was there.
            self.visit = (scene.now, scene.frame, here)
        gone = self.guard.update(scene.frame, [t.box for t in scene.people()], scene.now)
        if gone < self.seconds:
            return None
        self.guard.accept()
        visit, self.visit = self.visit, None
        if visit and scene.now - visit[0] < self.seconds + 60:
            detail = f"The picture shows who was at the spot last, which is not proof. Rule: {self.name}"
            return Finding("Item taken from its place", detail, [self.guard.box, *visit[2]], visit[1])
        return Finding(
            "Item taken from its place", f"The marked spot looks different. Rule: {self.name}", [self.guard.box]
        )


class Fire(Rule):
    def __init__(self, spec):
        super().__init__(spec)
        self.spotter = FireSpotter(self.zone, self.params["sensitivity"])
        self.since, self.last = None, -1e9
        self.looks = self.hits = 0

    def reset(self):
        self.since = None

    def check(self, scene):
        box = self.spotter.update(scene.frame, scene.now, scene.people_boxes)
        self.looks += 1
        if box is None:
            if scene.now - self.last > 1.5:
                self.since = None
            return None
        self.last = scene.now
        if self.since is None:
            self.since, self.looks, self.hits = scene.now, 1, 0
        self.hits += 1
        if scene.now - self.since < self.seconds or self.hits < 0.6 * self.looks:
            return None
        return Finding("Visible flames", f"Check now, and call the fire service if needed. Rule: {self.name}", [box])


class Tamper(Rule):
    def __init__(self, spec):
        super().__init__(spec)
        self.spotter, self.told = TamperSpotter(), False

    def check(self, scene):
        wrong, lasted = self.spotter.update(scene.frame, scene.now)
        if not wrong:
            self.told = False
        elif lasted >= self.seconds and not self.told:
            self.told = True
            return Finding("Camera covered or moved", wrong)
        return None


KINDS = {
    "intrusion": Intrusion, "loitering": Loitering, "object": ObjectSeen, "unattended": Unattended, "crowd": Crowd,
    "unstaffed": Unstaffed, "line": Line, "removed": Removed, "fire": Fire, "tamper": Tamper,
}  # fmt: skip


def build(specs: list[dict]) -> list[Rule]:
    """ "offline" is missing here on purpose: it is about having no picture, see worker.py."""
    from . import rules_ai, rules_motion

    kinds = KINDS | rules_ai.KINDS | rules_motion.KINDS
    return [kinds[s["kind"]](s) for s in specs if s["kind"] in kinds]


def local_now(timezone: str) -> datetime:
    return datetime.now(ZoneInfo(timezone))
