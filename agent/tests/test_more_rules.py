"""Rules about movement and traffic with drawn scenes, and the scene model's rules with scripted answers."""

import numpy as np
from scenes import Stage, noisy, person, room
from test_rules import SHELF, played, rule, shelf, walk

from pehrio_agent.detector import Detection
from pehrio_agent.rules import Scene
from pehrio_agent.rules_ai import Votes


def car(x, foot=0.8, w=0.16, h=0.12, label="car"):
    return Detection(label, 0.9, (x - w / 2, foot - h, x + w / 2, foot))


def titles(found):
    return [f.title for _, f in found]


def test_running_but_not_walking():
    # 640 by 480 picture, person 144 pixels tall: crossing half the width is 320 pixels, 2.2 heights.
    assert not Stage(rule("running", [], speed=1.8, seconds=0.6)).play(3, walk(0.2, 0.7))
    assert titles(Stage(rule("running", [], speed=1.8, seconds=0.6)).play(1.6, walk(0.1, 0.9))) == ["Person running"]


def test_someone_on_a_bicycle_is_not_running():
    ride = lambda k: [person(0.1 + 0.8 * k), Detection("bicycle", 0.9, (0.0 + 0.8 * k, 0.6, 0.2 + 0.8 * k, 0.85))]  # noqa: E731
    assert not Stage(rule("running", [], speed=1.8, seconds=0.6)).play(1.6, ride)


def test_sudden_crowd_only_when_it_is_sudden():
    s = Stage(rule("surge", [], people=4, seconds=20))
    five = [person(0.1 + 0.18 * i, w=0.08) for i in range(5)]
    assert not s.play(15, five)  # already there when the camera starts
    s = Stage(rule("surge", [], people=4, seconds=20))
    s.play(10, [person(0.1, w=0.08)])
    assert titles(s.play(5, five)) == ["Sudden crowd"]


def test_no_movement():
    rng, s = np.random.default_rng(0), Stage(rule("still", [], seconds=20))
    calm = room()
    for _ in range(18):
        s.play(1, [person(0.5)], frame=noisy(calm, rng, 2))
    assert not s.found
    stirring = calm.copy()
    stirring[250:330, 300:340] = 255
    s.play(1, [person(0.5)], frame=stirring)
    for _ in range(18):
        s.play(1, [person(0.5)], frame=noisy(calm, rng, 2))
    assert not s.found  # moving an arm starts the clock again
    for _ in range(8):
        s.play(1, [person(0.5)], frame=noisy(calm, rng, 2))
    assert titles(s.found) == ["No movement"]


def test_too_close_to_a_vehicle():
    s = Stage(rule("too_close", [], distance=0.5, seconds=1))
    assert not s.play(3, [car(0.7), person(0.3)])
    assert titles(s.play(3, [car(0.7), person(0.55)])) == ["Person too close to a vehicle"]


def test_driver_and_far_person_are_not_too_close():
    truck = Detection("truck", 0.9, (0.4, 0.3, 0.8, 0.8))
    driver = Detection("person", 0.9, (0.5, 0.4, 0.55, 0.55))
    behind = person(0.6, foot=0.35, h=0.12, w=0.04)
    assert not Stage(rule("too_close", [], distance=0.5, seconds=1)).play(4, [truck, driver])
    assert not Stage(rule("too_close", [], distance=0.5, seconds=1)).play(4, [car(0.6, foot=0.9), behind])


def test_parking_survives_a_passer_by():
    area = [[0.3, 0.4], [0.9, 0.4], [0.9, 1], [0.3, 1]]
    s = Stage(rule("parking", area, seconds=30))
    s.play(18, [car(0.6)])
    s.play(6, [])  # hidden behind a bus for longer than a track lives
    assert not s.found
    assert len(s.play(40, [car(0.6)])) == 1


def test_driving_through_is_not_parking():
    assert not Stage(rule("parking", [[0, 0], [1, 0], [1, 1], [0, 1]], seconds=5)).play(
        8, lambda k: [car(0.1 + 0.8 * k)]
    )


def test_free_spaces():
    r = rule("spaces", [[0, 0], [1, 0], [1, 1], [0, 1]], capacity=2, alert_on="full")
    s = Stage(r)
    s.play(3, [car(0.2)])
    assert r.level == {"count": 1, "capacity": 2} and not s.found
    assert titles(s.play(5, [car(0.2), car(0.7)])) == ["Parking is full"]


LANE = [[0.1, 0.8], [0.9, 0.8]]


def drive(a, b, foot=0.8):
    return lambda k: [car(a + (b - a) * k, foot=foot)]


def test_wrong_way():
    assert not Stage(rule("wrong_way", LANE)).play(5, drive(0.15, 0.85))
    assert titles(Stage(rule("wrong_way", LANE)).play(5, drive(0.85, 0.15))) == ["Vehicle going the wrong way"]
    assert not Stage(rule("wrong_way", LANE)).play(5, drive(0.85, 0.15, foot=0.35))  # the other lane


def test_speed_is_close_to_the_truth():
    # The arrow is 40 m long and 0.8 of the picture; 0.7 of the picture in 5 s is 35 m, so 25 km/h.
    found = Stage(rule("speeding", LANE, metres=40, limit=20)).play(5, drive(0.15, 0.85))
    assert abs(int(found[0][1].detail.split()[1]) - 25) <= 1
    assert not Stage(rule("speeding", LANE, metres=40, limit=30)).play(5, drive(0.15, 0.85))


def test_jam_needs_slow_vehicles():
    queue = [car(0.1 + 0.2 * i, w=0.14) for i in range(4)]
    s = Stage(rule("jam", [], vehicles=4, seconds=10))
    assert titles(s.play(14, queue)) == ["Traffic jam"]


def test_vehicle_counting():
    r = rule("line", [[0.5, 0.1], [0.5, 0.95]], alert_on="never", what="vehicles")
    Stage(r).play(4, lambda k: [car(0.8 - 0.6 * k), person(0.2 + 0.6 * k, foot=0.6)])
    assert sum(r.take_counts()) == 1


def test_theft_picture_shows_the_visitor():
    s = Stage(rule("removed", SHELF, seconds=5))
    played(s, 20, shelf([0, 1, 2, 3]))
    thief = person(0.5, foot=0.9, h=0.7, w=0.2)
    hidden = shelf([0, 1, 2, 3])
    hidden[60:440, 260:380] = 30
    played(s, 6, hidden, [thief])
    found = played(s, 15, shelf([0, 1, 3]))[0][1]
    assert found.frame is not None and (found.frame[200, 300] < 60).all() and len(found.boxes) == 2


# --- scripted answers instead of the scene model ---------------------------------------------
class Script:
    """Stands in for scene_ai.Looker: answers from a table, a look every half second."""

    def __init__(self, answers):
        self.answers, self.last, self.now = answers, {}, 0.0

    def waiting(self, key, part):
        return self.now - self.last.get((key, part), -99)

    def ask(self, check, key, box, part="full"):
        if self.waiting((key, check), part) < 0.5:
            return None
        self.last[((key, check), part)] = self.now
        return self.answers[check]


def ask(r, answers, seconds, detections):
    s = Stage(r)
    looker = Script(answers)
    from datetime import datetime

    for i in range(int(seconds * 5)):
        s.now += 0.2
        looker.now = s.now
        d = detections(i / (seconds * 5)) if callable(detections) else detections
        found = r.step(Scene(s.now, s.frame, s.tracker.update(d, s.now), looker), datetime(2026, 1, 5, 12))
        if found:
            s.found.append((s.now, found))
    return titles(s.found)


UP = person(0.5, foot=0.9, h=0.6, w=0.2)
DOWN = Detection("person", 0.9, (0.3, 0.75, 0.75, 0.9))


def test_fall():
    assert ask(rule("fall", [], seconds=3), {"lying": 0.9}, 10, [DOWN]) == ["Person down"]
    assert not ask(rule("fall", [], seconds=3), {"lying": 0.9}, 10, [person(0.5, h=0.6, w=0.12)])
    assert not ask(rule("fall", [], seconds=3), {"lying": 0.1}, 10, [DOWN])  # crawling under a table, say
    assert not ask(rule("fall", [], seconds=8), {"lying": 0.9}, 5, [DOWN])


def test_safety_gear():
    def gear(helmet, vest):
        return ask(rule("ppe", [], items=["helmet", "vest"]), {"helmet": helmet, "vest": vest}, 10, [UP])

    assert not gear(0.99, 0.99)
    assert gear(0.02, 0.99) == ["No hard hat"]
    assert gear(0.02, 0.05) == ["No hard hat and no safety vest"]


def test_weapons():
    r = rule("weapon", [], items=["gun", "knife"])
    assert ask(r, {"gun": 0.97}, 6, [UP]) == ["Possible gun"]
    assert not ask(rule("weapon", [], items=["gun", "knife"]), {"gun": 0.6}, 6, [UP])
    knife = Detection("knife", 0.8, (0.6, 0.5, 0.64, 0.56))
    assert ask(rule("weapon", [], items=["knife"]), {}, 3, [UP, knife]) == ["Knife seen"]
    assert not ask(rule("weapon", [], items=["bat"]), {}, 3, [UP, knife])


def test_smoke_has_to_last():
    assert ask(rule("smoke", [], seconds=4), {"smoke": 0.95}, 9, []) == ["Visible smoke"]
    assert not ask(rule("smoke", [], seconds=4), {"smoke": 0.95}, 3, [])
    assert not ask(rule("smoke", [], seconds=4), {"smoke": 0.5}, 9, [])


def test_votes_forget_old_looks():
    v = Votes(4)
    v.add("a", 0, 1.0)
    v.add("a", 10, 0.5)
    assert v.recent("a", 11) == [0.5]


def test_custom_model():
    r = rule("custom", [], model="packets", labels="gutka, bidi", score=50)
    seen = [Detection("Gutka", 0.8, (0.4, 0.4, 0.5, 0.5)), Detection("biscuit", 0.9, (0.1, 0.1, 0.2, 0.2))]
    out = [r.check(Scene(t, None, [], custom=lambda m, f: seen)) for t in (1.0, 2.0)]
    assert out[0] is None and out[1].title == "Gutka seen" and len(out[1].boxes) == 1
