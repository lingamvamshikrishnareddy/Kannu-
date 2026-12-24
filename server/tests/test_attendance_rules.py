from datetime import UTC, date, datetime
from types import SimpleNamespace as NS

from app.services.attendance import summarize

ORG = NS(timezone="UTC", shift_start="09:30", grace_minutes=10)
DAY = date(2026, 1, 5)


def marks(*items):
    return [NS(direction=d, occurred_at=datetime(2026, 1, 5, *map(int, t.split(":")), tzinfo=UTC)) for d, t in items]


def test_absent():
    assert summarize([], ORG, DAY)["status"] == "absent"


def test_within_grace_then_late():
    assert summarize(marks(("in", "9:40")), ORG, DAY)["status"] == "present"
    late = summarize(marks(("in", "9:41")), ORG, DAY)
    assert late["status"] == "late" and late["late_minutes"] == 11


def test_out_camera_never_counts_as_arrival():
    r = summarize(marks(("out", "8:00"), ("in", "9:00"), ("out", "17:00")), ORG, DAY)
    assert r["first_in"].hour == 9 and r["minutes"] == 480


def test_back_on_site_after_lunch():
    r = summarize(marks(("in", "9:00"), ("out", "13:00"), ("in", "14:00")), ORG, DAY)
    assert r["last_out"] is None and r["minutes"] == 0


def test_two_way_camera_uses_first_and_last():
    r = summarize(marks(("both", "9:00"), ("both", "12:00"), ("both", "18:30")), ORG, DAY)
    assert r["minutes"] == 570
