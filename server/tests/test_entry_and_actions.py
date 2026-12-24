import json
from datetime import UTC, datetime, timedelta

from app.core.db import SessionLocal
from app.models import Delivery
from app.services import jobs
from tests.conftest import JPEG
from tests.test_accounts import invite
from tests.test_monitoring import alert_data


def span():
    d = datetime.now(UTC).date()
    return f"start={d - timedelta(days=1)}&end={d + timedelta(days=1)}"


def test_draw_is_fair_and_counted(api):
    picked = sum(api.call("POST", "/entry-checks/draw", 201, json={"one_in": 4})["picked"] for _ in range(200))
    assert 25 < picked < 80
    page = api.call("GET", f"/entry-checks?{span()}")
    assert page["people"] == 200 and page["counts"]["open"] == picked and len(page["items"]) <= 30


def test_check_with_a_finding(api, other):
    e = api.call("POST", "/entry-checks", 201, json={"gate": "Main", "reason": "alarm"})
    url = f"/entry-checks/{e['id']}"
    api.call("POST", url + "/photo", files={"photo": ("p.jpg", JPEG)})
    other.call("GET", url + "/photo", 404)
    other.call("POST", url + "/decide", 404, json={"result": "cleared"})
    api.call("POST", url + "/decide", 422, json={"result": "tobacco"})
    done = api.call("POST", url + "/decide", json={"result": "tobacco", "subject": "R. Kumar", "note": "2 packets"})
    assert done["has_photo"] and done["guard"] == "Asha"
    api.call("POST", url + "/decide", 409, json={"result": "cleared"})
    text = api.call("GET", f"/entry-checks/export.csv?{span()}").text
    assert "Gutka or tobacco" in text and "2 packets" in text


def test_cleared_people_leave_no_trace(api):
    e = api.call("POST", "/entry-checks", 201, json={"reason": "request"})
    api.call("POST", f"/entry-checks/{e['id']}/photo", files={"photo": ("p.jpg", JPEG)})
    done = api.call("POST", f"/entry-checks/{e['id']}/decide", json={"result": "cleared", "subject": "Someone"})
    assert done["subject"] == "" and not done["has_photo"]


def test_viewers_do_not_see_checks(api):
    viewer, _ = invite(api, "v2@example.com", "viewer")
    viewer.call("GET", f"/entry-checks?{span()}", 403)


def test_doors_wait_for_a_person(site, monkeypatch):
    monkeypatch.setattr(jobs, "send_notifications", lambda: None)
    door = {"kind": "webhook", "name": "Side door", "target": "https://door.example.com/lock", "min_severity": "low",
            "kinds": ["weapon"], "moment": "confirmed"}  # fmt: skip
    site.api.call("POST", "/channels", 201, json=door)
    site.api.call("POST", "/channels", 422, json={**door, "kinds": ["nonsense"]})

    def waiting():
        with SessionLocal() as db:
            return db.query(Delivery).count()

    for kind in ("weapon", "intrusion"):
        rule = site.add_rule(kind=kind)
        site.post("/alerts", data={"data": json.dumps(alert_data(site, rule))})
    assert waiting() == 0
    ids = {a["kind"]: a["id"] for a in site.api.call("GET", "/alerts")["items"]}
    site.api.call("PATCH", f"/alerts/{ids['intrusion']}", json={"status": "confirmed"})
    assert waiting() == 0
    site.api.call("PATCH", f"/alerts/{ids['weapon']}", json={"status": "confirmed"})
    site.api.call("PATCH", f"/alerts/{ids['weapon']}", json={"status": "confirmed"})
    assert waiting() == 1


def test_every_kind_can_be_saved_with_its_defaults(site):
    from app.catalog import GROUPS, KINDS

    shapes = {"area": [[0.1, 0.1], [0.9, 0.1], [0.5, 0.9]], "line": [[0, 0.5], [1, 0.5]], "none": []}
    shapes["lane"] = shapes["line"]
    for name, k in KINDS.items():
        assert k["group"] in GROUPS
        params = {"model": "gutka-v1"} if name == "custom" else {}
        site.add_rule(kind=name, name=name, zone=shapes[k["shape"]], params=params)
    path = f"/cameras/{site.cams[1]}/rules"
    site.api.call("POST", path, 422, json={"name": "x", "kind": "custom", "params": {"model": "../../etc/passwd"}})


def test_vehicle_counts_stay_apart_from_people(site):
    import uuid

    base = {"camera_id": site.cams[0], "hour": datetime.now(UTC).isoformat(), "exited": 0}
    site.post("/counts", json={**base, "uid": uuid.uuid4().hex, "entered": 4})
    site.post("/counts", json={**base, "uid": uuid.uuid4().hex, "entered": 9, "what": "vehicles"})
    assert site.api.call("GET", "/overview")["footfall"]["entered"] == 4
    days = site.api.call("GET", "/insights")["days"]
    assert sum(d["vehicles"] for d in days) == 9 and sum(d["entered"] for d in days) == 4
