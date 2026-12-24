"""Rules that need more than boxes: they ask the scene model several times before they speak."""

from collections import deque

import numpy as np

from .rules import Finding, Rule, inside, words
from .scene_ai import closest_pair, motion_grey, motion_share


class Votes:
    """Collects looks per person. One look proves nothing; several that agree do."""

    def __init__(self, seconds: float):
        self.seconds = seconds
        self.looks: dict = {}

    def add(self, key, now: float, value: float):
        self.looks.setdefault(key, deque(maxlen=40)).append((now, value))

    def recent(self, key, now: float) -> list[float]:
        return [v for t, v in self.looks.get(key, ()) if now - t <= self.seconds]

    def keep(self, keys):
        self.looks = {k: v for k, v in self.looks.items() if k in keys}

    def clear(self):
        self.looks.clear()


def pixels_high(scene, box) -> float:
    return (box[3] - box[1]) * scene.frame.shape[0]


def shape_of(scene, box) -> float:
    """Width divided by height as seen in the picture."""
    h, w = scene.frame.shape[:2]
    return (box[2] - box[0]) * w / max((box[3] - box[1]) * h, 1)


class PersonCheck(Rule):
    """Asks one question about everyone in the area; speaks once per person."""

    CHECK, PART, SURE, LOOKS, WITHIN, LEAST_PIXELS = "", "full", 0.9, 3, 4.0, 100
    TITLE = ""

    def __init__(self, spec):
        super().__init__(spec)
        self.votes, self.told = Votes(self.WITHIN), set()

    def reset(self):
        self.votes.clear()
        self.told.clear()

    def check(self, scene):
        alive = {t.id for t in scene.tracks}
        self.votes.keep(alive)
        self.told &= alive
        people = [
            t for t in scene.people() if t.seen == scene.now and t.id not in self.told and inside(self.zone, t.foot)
        ]
        # Whoever waited longest goes first, so that a crowd is worked through fairly.
        for t in sorted(people, key=lambda t: -scene.looker.waiting(t.id, self.PART)):
            if pixels_high(scene, t.box) < self.LEAST_PIXELS:
                continue
            p = scene.looker.ask(self.CHECK, t.id, t.box, self.PART)
            if p is None:
                continue
            self.votes.add(t.id, scene.now, p)
            seen = self.votes.recent(t.id, scene.now)
            yes = sum(v > self.SURE for v in seen)
            if yes >= self.LOOKS and yes >= 0.6 * len(seen):
                self.told.add(t.id)
                return Finding(self.TITLE, f"Look at the picture before acting. Rule: {self.name}", [t.box])
        return None


class Smoking(PersonCheck):
    CHECK, SURE, LOOKS, WITHIN, LEAST_PIXELS = "smoking", 0.8, 4, 8.0, 160
    TITLE = "Person may be smoking"


class Concealment(PersonCheck):
    CHECK, SURE, LOOKS, WITHIN, LEAST_PIXELS = "concealment", 0.85, 3, 5.0, 120
    TITLE = "Possible hiding of goods"


class Gun(PersonCheck):
    CHECK, TITLE = "gun", "Possible gun"


class Weapon(Rule):
    LABELS = {"knife": "knife", "bat": "baseball bat"}

    def __init__(self, spec):
        super().__init__(spec)
        self.gun = Gun(spec) if "gun" in self.params["items"] else None
        self.wanted = {v for k, v in self.LABELS.items() if k in self.params["items"]}
        self.told: set = set()

    def reset(self):
        self.told.clear()
        if self.gun:
            self.gun.reset()

    def check(self, scene):
        for t in scene.tracks:
            if t.label in self.wanted and t.id not in self.told and t.hits >= 3 and t.score > 0.5:
                if t.seen == scene.now and inside(self.zone, t.centre):
                    self.told.add(t.id)
                    name = "Knife" if t.label == "knife" else "Bat"
                    return Finding(f"{name} seen", f"Look at the picture before acting. Rule: {self.name}", [t.box])
        self.told &= {t.id for t in scene.tracks}
        return self.gun.check(scene) if self.gun else None


class Fall(Rule):
    def __init__(self, spec):
        super().__init__(spec)
        self.votes, self.since, self.told = Votes(max(4.0, self.seconds)), {}, set()

    def reset(self):
        self.votes.clear()
        self.since.clear()
        self.told.clear()

    def check(self, scene):
        alive = {t.id for t in scene.tracks}
        self.votes.keep(alive)
        self.since = {k: v for k, v in self.since.items() if k in alive}
        self.told &= alive
        for t in scene.people():
            if t.seen != scene.now or not inside(self.zone, t.centre):
                continue
            wide = shape_of(scene, t.box)
            if wide < 0.6:  # clearly upright, no need to ask
                self.votes.looks.pop(t.id, None)
                self.since.pop(t.id, None)
                self.told.discard(t.id)
                continue
            if t.id in self.told or pixels_high(scene, t.box) * max(wide, 1) < 60:
                continue
            p = scene.looker.ask("lying", t.id, t.box)
            if p is None:
                continue
            self.votes.add(t.id, scene.now, float(p > (0.35 if wide > 1.15 else 0.7)))
            looks = self.votes.recent(t.id, scene.now)
            if np.mean(looks) < 0.6:
                self.since.pop(t.id, None)
                continue
            down = scene.now - self.since.setdefault(t.id, scene.now)
            if len(looks) >= 3 and down >= self.seconds:
                self.told.add(t.id)
                return Finding(
                    "Person down", f"On the floor for {words(down)}. Go and check. Rule: {self.name}", [t.box]
                )
        return None


class SafetyGear(Rule):
    GEAR = {"helmet": ("helmet", "head", "hard hat"), "vest": ("vest", "torso", "safety vest"),
            "goggles": ("goggles", "head", "safety goggles")}  # fmt: skip
    LOOKS = 5

    def __init__(self, spec):
        super().__init__(spec)
        self.votes, self.told = Votes(12.0), set()

    def reset(self):
        self.votes.clear()
        self.told.clear()

    def check(self, scene):
        alive = {t.id for t in scene.tracks}
        self.votes.keep({(i, g) for i in alive for g in self.GEAR})
        self.told &= alive
        people = scene.people()
        for t in sorted(people, key=lambda t: -scene.looker.waiting(t.id, "head")):
            if t.id in self.told or t.seen != scene.now or not inside(self.zone, t.foot):
                continue
            least = 220 if "goggles" in self.params["items"] else 90
            if pixels_high(scene, t.box) < least or t.box[1] < 0.005 or shape_of(scene, t.box) > 0.8:
                continue  # too far, head cut off, or sitting and bending
            if any(o is not t and o.box[0] < t.centre[0] < o.box[2] and o.box[3] > t.box[3] for o in people):
                continue  # someone stands in front
            missing, ready = [], True
            for g in self.params["items"]:
                check, part, name = self.GEAR[g]
                p = scene.looker.ask(check, t.id, t.box, part)
                if p is not None:
                    self.votes.add((t.id, g), scene.now, p)
                seen = self.votes.recent((t.id, g), scene.now)
                ready &= len(seen) >= self.LOOKS
                if seen and np.mean(seen) < 0.3:
                    missing.append(name)
            if ready and missing:
                self.told.add(t.id)
                return Finding(f"No {' and no '.join(missing)}", f"Rule: {self.name}", [t.box])
        return None


class Fight(Rule):
    LEVELS = {"low": 0.75, "normal": 0.65, "high": 0.5}  # measured, see docs/ACCURACY.md
    WINDOW = 4

    def __init__(self, spec):
        super().__init__(spec)
        self.limit = self.LEVELS[self.params["sensitivity"]]
        self.reset()

    def reset(self):
        self.seen: deque = deque(maxlen=self.WINDOW)
        self.greys: deque = deque(maxlen=3)
        self.pair, self.pair_at, self.since = None, -1e9, None

    def check(self, scene):
        self.greys.append((scene.now, motion_grey(scene.frame)))
        people = [t for t in scene.people() if t.seen == scene.now]
        pair = closest_pair([t.box for t in people if inside(self.zone, t.foot)])
        if pair:
            self.pair, self.pair_at = pair, scene.now
        elif scene.now - self.pair_at > 1.5:  # people who grapple often melt into one box for a moment
            self.seen.clear()
            self.since = None
            return None
        before = next((g for t, g in self.greys if 0.1 <= scene.now - t <= 0.5), None)
        if before is None:
            return None
        v = scene.looker.look("pair", self.pair)
        if v is None:
            return None
        self.seen.append((v, *motion_share(before, self.greys[-1][1], self.pair), float(pair is not None)))
        if len(self.seen) < self.WINDOW:
            return None
        m = np.array([s[1:3] for s in self.seen])
        motion = np.r_[m.mean(0), m[:, 0].max(), np.mean([s[3] for s in self.seen])]
        if scene.looker.ai.struggle(np.mean([s[0] for s in self.seen], 0), motion) < self.limit:
            self.since = None
            return None
        self.since = self.since if self.since is not None else scene.now
        if scene.now - self.since < self.seconds:
            return None
        return Finding("Possible fight", f"Look at the live picture now. Rule: {self.name}", [self.pair])


class Smoke(Rule):
    def __init__(self, spec):
        super().__init__(spec)
        self.votes = Votes(max(4.0, self.seconds + 1))
        xs, ys = [p[0] for p in self.zone] or [0, 1], [p[1] for p in self.zone] or [0, 1]
        self.box = (min(xs), min(ys), max(xs), max(ys))

    def reset(self):
        self.votes.clear()

    def check(self, scene):
        p = scene.looker.ask("smoke", f"smoke-{self.id}", self.box, "view")
        if p is None:
            return None
        self.votes.add(0, scene.now, float(p > 0.8))
        looks = [(t, v) for t, v in self.votes.looks[0] if scene.now - t <= self.votes.seconds]
        if len(looks) < 4 or looks[-1][0] - looks[0][0] < self.seconds or np.mean([v for _, v in looks]) < 0.8:
            return None
        return Finding(
            "Visible smoke", f"Check now, and call the fire service if needed. Rule: {self.name}", [self.box]
        )


class Custom(Rule):
    def __init__(self, spec):
        super().__init__(spec)
        self.labels = {s.strip().lower() for s in self.params["labels"].split(",") if s.strip()}
        self.last, self.hits = -1e9, deque(maxlen=3)

    def check(self, scene):
        if scene.now - self.last < 0.5:
            return None
        self.last = scene.now
        found = [
            d
            for d in scene.custom(self.params["model"], scene.frame)
            if d.score * 100 >= self.params["score"]
            and (not self.labels or d.label.lower() in self.labels)
            and inside(self.zone, ((d.box[0] + d.box[2]) / 2, (d.box[1] + d.box[3]) / 2))
        ]
        self.hits.append(bool(found))
        if not found or sum(self.hits) < 2:
            return None
        best = max(found, key=lambda d: d.score)
        return Finding(f"{best.label.capitalize()[:80]} seen",
                       f"By your model {self.params['model']}, {best.score:.0%} certain. Rule: {self.name}",
                       [d.box for d in found])  # fmt: skip


KINDS = {"weapon": Weapon, "fight": Fight, "fall": Fall, "ppe": SafetyGear, "smoke": Smoke, "smoking": Smoking,
         "concealment": Concealment, "custom": Custom}  # fmt: skip
