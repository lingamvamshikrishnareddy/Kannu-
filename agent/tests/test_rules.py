from datetime import datetime

import cv2
import numpy as np
from scenes import Stage, flames, noisy, person, room

from pehrio_agent.rules import build, in_schedule
from pehrio_agent.vision import FireSpotter, TamperSpotter

LEFT = [[0, 0], [0.5, 0], [0.5, 1], [0, 1]]


def rule(kind, zone=(), cooldown=5, schedule=None, **params):
    spec = {"id": "r", "name": "Test", "kind": kind, "zone": list(zone), "params": params, "schedule": schedule,
            "cooldown_seconds": cooldown}  # fmt: skip
    return build([spec])[0]


def walk(a, b, **kw):
    return lambda k: [person(a + (b - a) * k, **kw)]


def test_intrusion_once_per_visit():
    s = Stage(rule("intrusion", LEFT, seconds=1))
    assert not s.play(5, [person(0.8)])
    s.play(3, walk(0.8, 0.2))
    assert len(s.play(30, [person(0.2)])) == 1
    s.play(4, walk(0.2, 0.8))
    s.play(3, [person(0.8)])
    s.play(3, walk(0.8, 0.2))
    assert len(s.play(5, [person(0.2)])) == 2


def test_one_stray_detection_is_not_an_intruder():
    s = Stage(rule("intrusion", LEFT, seconds=0))
    assert not s.play(0.2, [person(0.2)]) and not s.play(3, [])


def test_loitering_waits():
    s = Stage(rule("loitering", LEFT, seconds=20))
    assert not s.play(19, [person(0.2)])
    assert len(s.play(3, [person(0.2)])) == 1


def test_short_loss_of_sight_does_not_restart_the_clock():
    s = Stage(rule("loitering", LEFT, seconds=20))
    s.play(12, [person(0.2)])
    s.play(1.4, [])
    assert len(s.play(9, [person(0.2)])) == 1


def test_crowd():
    s = Stage(rule("crowd", [], max_people=2, seconds=3))
    assert not s.play(10, [person(0.2), person(0.5)])
    found = s.play(5, [person(0.2), person(0.5), person(0.8)])
    assert "3 people" in found[0][1].detail and len(found[0][1].boxes) == 3


def test_unstaffed_reports_once_until_someone_returns():
    s = Stage(rule("unstaffed", LEFT, seconds=10))
    assert not s.play(20, [person(0.2)])
    assert not s.play(9, [person(0.8)])
    assert len(s.play(60, [])) == 1
    s.play(3, [person(0.2)])
    assert len(s.play(20, [])) == 2


def test_line_counts_both_ways_and_ignores_hovering():
    r = rule("line", [[0.5, 0.1], [0.5, 0.95]], alert_on="out")
    s = Stage(r)
    s.play(4, walk(0.7, 0.3))
    s.play(3, [])
    s.play(4, walk(0.3, 0.7))
    s.play(3, [])
    assert r.take_counts() == (1, 1) and [f.title for _, f in s.found] == ["Person went out"]
    s.play(10, lambda k: [person(0.5 + 0.008 * np.sin(k * 60))])
    assert r.take_counts() == (0, 0)


def test_line_ignores_people_walking_past_its_end():
    r = rule("line", [[0.5, 0.0], [0.5, 0.4]], alert_on="any")
    assert not Stage(r).play(4, walk(0.7, 0.3, foot=0.9))
    assert r.take_counts() == (0, 0)


def test_line_direction_matches_the_arrow_in_the_web_app():
    # A left, B right: "in" is down the picture, towards the viewer.
    r = rule("line", [[0.1, 0.5], [0.9, 0.5]], alert_on="never")
    Stage(r).play(4, lambda k: [person(0.5, foot=0.35 + 0.35 * k)])
    assert r.take_counts() == (1, 0)


def test_bag_left_behind():
    bag = person(0.5, foot=0.8, h=0.08, w=0.06, label="suitcase")
    s = Stage(rule("unattended", [], seconds=10))
    assert not s.play(20, [bag, person(0.55)])
    s.play(3, lambda k: [bag, person(0.55 + 0.4 * k)])
    assert not s.play(6, [bag])
    assert len(s.play(30, [bag])) == 1


def test_objects():
    s = Stage(rule("object", [], classes=["car"], seconds=5))
    assert not s.play(20, [person(0.3), person(0.6, label="bicycle")])
    assert s.play(7, [person(0.6, label="car")])[0][1].title == "Car seen"


SHELF = [[0.3, 0.3], [0.7, 0.3], [0.7, 0.6], [0.3, 0.6]]


def shelf(items):
    img = room()
    cv2.rectangle(img, (180, 130), (460, 300), (120, 130, 140), -1)
    for i in items:
        cv2.rectangle(img, (210 + i * 60, 190), (245 + i * 60, 280), (40, 60 + 40 * i, 200 - 40 * i), -1)
    return img


def played(stage, seconds, img, detections=(), seed=0):
    rng = np.random.default_rng(seed)
    for _ in range(round(seconds)):
        stage.play(1, list(detections), frame=noisy(img, rng))
    return stage.found


def test_item_taken():
    s = Stage(rule("removed", SHELF, seconds=5))
    assert not played(s, 20, shelf([0, 1, 2, 3]))
    thief = person(0.5, foot=0.9, h=0.7, w=0.2)
    hidden = shelf([0, 1, 2, 3])
    hidden[60:440, 260:380] = 30
    assert not played(s, 8, hidden, [thief])
    found = played(s, 15, shelf([0, 1, 3]))
    assert len(found) == 1 and found[0][1].title == "Item taken from its place"
    assert len(played(s, 30, shelf([0, 1, 3]))) == 1  # the new look is accepted, no endless alarm


def test_light_changes_are_not_theft():
    s = Stage(rule("removed", SHELF, seconds=5))
    played(s, 20, shelf([0, 1, 2, 3]))
    dim = (shelf([0, 1, 2, 3]) * 0.6).astype(np.uint8)
    bright = np.clip(shelf([0, 1, 2, 3]).astype(int) * 1.2 + 10, 0, 255).astype(np.uint8)
    assert not played(s, 20, dim) and not played(s, 20, bright)


def test_flames_of_every_size():
    for h, w in ((240, 140), (120, 70), (50, 30), (30, 18)):
        spotter = FireSpotter([], "normal")
        hits = sum(spotter.update(f, i / 5) is not None for i, f in enumerate(flames(50, 5, h, w)))
        assert hits > 30, (h, w, hits)


def test_not_flames():
    rng = np.random.default_rng(0)
    cone, lamp, sign = room(), room(), room()
    cv2.fillPoly(cone, [np.array([[300, 380], [340, 380], [320, 300]])], (0, 130, 255))
    cv2.circle(lamp, (320, 200), 40, (210, 245, 255), -1)
    cv2.rectangle(sign, (250, 150), (400, 260), (20, 200, 250), -1)

    def beacon(i):
        img = room()
        cv2.circle(img, (320, 200), 25, (60, 210, 255) if i % 6 < 3 else (20, 40, 60), -1)
        return img

    def vest(i):
        img = room()
        cv2.rectangle(img, (100 + i * 8, 200), (160 + i * 8, 300), (20, 120, 255), -1)
        return img

    for name, make in {"cone": lambda i: cone, "lamp": lambda i: lamp, "sign": lambda i: sign, "beacon": beacon,
                       "vest": vest}.items():  # fmt: skip
        spotter = FireSpotter([], "high")
        assert not any(spotter.update(noisy(make(i), rng, 5), i / 5) for i in range(50)), name


def test_fire_outside_the_area_is_ignored():
    spotter = FireSpotter([[0, 0], [0.3, 0], [0.3, 1], [0, 1]], "high")
    assert not any(spotter.update(f, i / 5) for i, f in enumerate(flames(40, 5)))


def test_tamper():
    rng, view = np.random.default_rng(0), room()
    turned = cv2.flip(room(9), 1)
    for name, bad in {
        "dark": np.full_like(view, 5),
        "covered": np.full_like(view, 120),
        "blurred": cv2.GaussianBlur(view, (0, 0), 14),
        "moved": turned,
    }.items():
        t = TamperSpotter()
        for i in range(150):
            assert t.update(noisy(view, rng), i / 5) == ("", 0.0)
        for i in range(150, 200):
            wrong, lasted = t.update(noisy(bad, rng), i / 5)
        assert wrong and lasted > 8, name
        assert t.update(view, 40.2)[0] == "", name


def test_plain_road_is_not_a_covered_camera():
    rng, t = np.random.default_rng(0), TamperSpotter()
    road = np.full((480, 640, 3), 120, np.uint8)
    road[:, 300:310] = 150
    road[200:230, :] = 100
    assert all(t.update(noisy(road, rng, 4), i / 5)[0] == "" for i in range(300))


def test_schedule_past_midnight():
    night = {"days": [4], "start": "22:00", "end": "06:00"}  # Friday night
    friday, saturday = datetime(2026, 1, 9), datetime(2026, 1, 10)
    assert in_schedule(night, friday.replace(hour=23)) and in_schedule(night, saturday.replace(hour=5))
    assert not in_schedule(night, friday.replace(hour=5)) and not in_schedule(night, saturday.replace(hour=23))
    day = {"days": [4], "start": "09:00", "end": "17:00"}
    assert in_schedule(day, friday.replace(hour=9)) and not in_schedule(day, friday.replace(hour=17))
    assert in_schedule(None, friday)


def test_rule_sleeps_outside_its_hours():
    s = Stage(rule("intrusion", LEFT, seconds=0, schedule={"days": [0], "start": "22:00", "end": "23:00"}))
    monday = datetime(2026, 1, 5)
    assert not s.play(5, [person(0.2)], clock=monday.replace(hour=12))
    assert s.play(2, [person(0.2)], clock=monday.replace(hour=22))
