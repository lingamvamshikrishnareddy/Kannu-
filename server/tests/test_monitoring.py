import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.core.db import SessionLocal, utcnow
from app.models import Agent, Alert, Delivery, FaceJob
from app.services import jobs, media, notify
from tests.conftest import JPEG


def iso(t=None):
    return (t or datetime.now(UTC)).isoformat()


def alert_data(site, rule, **kw):
    return {
        "uid": uuid.uuid4().hex,
        "camera_id": site.cams[0],
        "rule_id": rule["id"],
        "kind": rule["kind"],
        "title": "Person in a restricted area",
        "occurred_at": iso(),
        **kw,
    }


def test_alert_lifecycle(site, other):
    rule = site.add_rule()
    data = {"data": json.dumps(alert_data(site, rule))}
    assert site.post("/alerts", data=data, files={"snapshot": ("a.jpg", JPEG)}).json()["status"] == "stored"
    assert site.post("/alerts", data=data).json()["status"] == "duplicate"
    page = site.api.call("GET", "/alerts")
    assert page["total"] == 1 and page["counts"] == {"new": 1, "confirmed": 0, "dismissed": 0}
    a = page["items"][0]
    assert a["severity"] == "high" and a["source"] == "Door"
    assert site.api.call("GET", f"/alerts/{a['id']}/snapshot").content == JPEG
    other.call("GET", f"/alerts/{a['id']}/snapshot", 404)
    other.call("PATCH", f"/alerts/{a['id']}", 404, json={"status": "dismissed"})
    done = site.api.call("PATCH", f"/alerts/{a['id']}", json={"status": "confirmed", "note": "Called police"})
    assert done["handled_by"] == "Asha" and done["note"] == "Called police"
    assert site.api.call("GET", "/alerts")["total"] == 0
    assert site.api.call("GET", "/overview")["alerts"][0]["status"] == "confirmed"
    assert site.api.call("GET", "/insights")["kinds"] == [["intrusion", 1]]


def test_alert_for_a_deleted_rule_is_ignored(site):
    rule = site.add_rule()
    site.api.call("DELETE", f"/rules/{rule['id']}", 204)
    assert site.post("/alerts", data={"data": json.dumps(alert_data(site, rule))}).json()["status"] == "ignored"


def test_bad_uploads(site):
    rule = site.add_rule()
    assert site.post("/alerts", data={"data": "{}"}).status_code == 422
    r = site.post(
        "/alerts",
        data={"data": json.dumps(alert_data(site, rule))},
        files={"snapshot": ("a.jpg", b"<script>")},
    )
    assert r.json()["status"] == "stored"
    assert not site.api.call("GET", "/alerts")["items"][0]["has_snapshot"]
    assert site.server.post("/api/agent/counts", json={}).status_code == 401


def test_counts_add_up_once(site):
    body = {"uid": uuid.uuid4().hex, "camera_id": site.cams[0], "hour": iso(), "entered": 3, "exited": 1}
    assert site.post("/counts", json=body).json()["status"] == "stored"
    assert site.post("/counts", json=body).json()["status"] == "duplicate"
    site.post("/counts", json={**body, "uid": uuid.uuid4().hex, "entered": 2, "exited": 0})
    assert site.api.call("GET", "/overview")["footfall"] == {"entered": 5, "exited": 1}


def test_connector_offline_alert_once(site):
    with SessionLocal() as db:
        db.get(Agent, site.agent_id).last_seen_at = utcnow() - timedelta(minutes=5)
        db.commit()
    jobs.check_agents()
    jobs.check_agents()
    items = site.api.call("GET", "/alerts")["items"]
    assert [a["kind"] for a in items] == ["connector"]
    assert all(c["status"] == "offline" for c in site.api.call("GET", "/cameras"))


def test_retention_deletes_picture_and_row(site):
    rule = site.add_rule()
    site.post("/alerts", data={"data": json.dumps(alert_data(site, rule))}, files={"snapshot": ("a.jpg", JPEG)})
    with SessionLocal() as db:
        a = db.query(Alert).one()
        a.occurred_at = utcnow() - timedelta(days=31)
        rel = a.snapshot
        db.commit()
    assert media.resolve(rel)
    jobs.clean_up()
    assert not media.resolve(rel) and site.api.call("GET", "/alerts?status=all")["total"] == 0


# --- people and attendance ---------------------------------------------------------------
def person(site, code="E1", name="Ravi"):
    return site.api.call("POST", "/people", 201, json={"name": name, "code": code, "department": "Kitchen"})


def enrol(site, p, vector):
    url = f"/people/{p['id']}/photos"
    site.api.call("POST", url + "?consent=true", 202, files={"photo": ("p.jpg", JPEG)})
    job = site.server.get("/api/agent/config", headers=site.auth).json()["face_jobs"][0]
    assert site.server.get(f"/api/agent/face-jobs/{job}/photo", headers=site.auth).content == JPEG
    site.post(f"/face-jobs/{job}", json={"ok": True, "model": "sface", "embedding": vector})
    return next(x for x in site.api.call("GET", "/people") if x["id"] == p["id"])


def test_enrolment_needs_consent_and_deletes_the_photo(site):
    p = person(site)
    site.api.call("POST", f"/people/{p['id']}/photos", 400, files={"photo": ("p.jpg", JPEG)})
    done = enrol(site, p, [1.0] + [0.0] * 127)
    assert done["faces"] == 1 and done["pending"] == 0 and done["consent_by"] == "Asha"
    with SessionLocal() as db:
        assert db.query(FaceJob).one().photo == ""
    cfg = site.server.get("/api/agent/config", headers=site.auth).json()
    assert cfg["faces"] == []  # no attendance camera: the site computer has no use for them
    site.api.call("PATCH", f"/cameras/{site.cams[0]}", json={"attendance": "in"})
    cfg = site.server.get("/api/agent/config", headers=site.auth).json()
    assert cfg["faces"][0]["person_id"] == p["id"] and len(cfg["faces"][0]["embedding"]) == 128
    gone = site.api.call("DELETE", f"/people/{p['id']}/faces")
    assert gone["faces"] == 0 and gone["consent_at"] is None


def test_same_face_for_two_people_is_refused(site):
    enrol(site, person(site), [1.0] + [0.0] * 127)
    twin = enrol(site, person(site, "E2", "Meena"), [0.99, 0.1] + [0.0] * 126)
    assert twin["faces"] == 0 and "Ravi" in twin["failed"][0]["error"]


def test_employee_codes_are_unique(site):
    person(site)
    site.api.call("POST", "/people", 409, json={"name": "X", "code": "E1"})


def test_day_register(site):
    p = person(site, name="=cmd()")
    site.api.call("PATCH", f"/cameras/{site.cams[0]}", json={"attendance": "both"})
    now = datetime.now(UTC)
    for back in (30, 10):
        r = site.post(
            "/marks",
            json={
                "uid": uuid.uuid4().hex,
                "camera_id": site.cams[0],
                "person_id": p["id"],
                "score": 0.71,
                "occurred_at": iso(now - timedelta(minutes=back)),
            },
        )
        assert r.json()["status"] == "stored"
    from zoneinfo import ZoneInfo

    days = sorted({(now - timedelta(minutes=b)).astimezone(ZoneInfo("Asia/Kolkata")).date() for b in (30, 10)})
    rows = site.api.call("GET", f"/attendance?start={days[0]}&end={days[-1]}")["rows"]
    if len(days) == 1:
        assert rows[0]["minutes"] == 20 and rows[0]["status"] in ("present", "late")
    text = site.api.call("GET", f"/attendance.csv?start={days[0]}&end={days[-1]}").text
    assert "'=cmd()" in text


def test_manual_mark(site):
    p = person(site)
    body = {"person_id": p["id"], "direction": "in", "occurred_at": iso(), "note": "Camera was off"}
    site.api.call("POST", "/attendance/marks", 201, json=body)
    late = iso(datetime.now(UTC) + timedelta(hours=1))
    site.api.call("POST", "/attendance/marks", 422, json={**body, "occurred_at": late})


# --- notifications ---------------------------------------------------------------------------
def test_webhook_refuses_private_addresses():
    for url in (
        "https://127.0.0.1/x",
        "https://localhost/x",
        "https://169.254.169.254/latest",
        "https://10.0.0.1/",
    ):
        with pytest.raises(notify.DeliveryError, match="private"):
            notify.send_webhook(url, "s", {})
    with pytest.raises(notify.DeliveryError, match="https"):
        notify.send_webhook("http://example.com", "s", {})


def test_delivery_retries_then_fails(site, monkeypatch):
    monkeypatch.setattr(jobs, "send_notifications", lambda: None)
    ch = {"kind": "email", "name": "Manager", "target": "boss@example.com", "min_severity": "high"}
    site.api.call("POST", "/channels", 201, json=ch)
    site.api.call("POST", "/channels", 422, json={**ch, "target": "not an email"})
    low = site.add_rule(severity="low")
    high = site.add_rule()
    for r in (low, high):
        site.post("/alerts", data={"data": json.dumps(alert_data(site, r))})
    with SessionLocal() as db:
        assert db.query(Delivery).count() == 1
        for _ in range(len(notify.RETRY_AFTER) + 1):
            db.query(Delivery).update({"next_at": utcnow() - timedelta(seconds=1)})
            db.commit()
            notify.run_due(db)
            db.expire_all()
        d = db.query(Delivery).one()
        assert d.status == "failed" and d.attempts == 5 and "not set up" in d.error
