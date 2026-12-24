import json

import httpx
from fastapi.testclient import TestClient

from app.core.db import SessionLocal
from app.main import app
from app.models import Phone, PhonePush
from app.services import jobs, notify
from tests.test_monitoring import alert_data

TOKEN = "ExponentPushToken[abcdefghijklmnop]"


def phone_app(server, email="owner@example.com"):
    c = TestClient(app, headers={"X-Pehrio": "1"})
    r = c.post("/api/auth/signin", json={"email": email, "password": "correct horse battery", "app": True})
    assert r.status_code == 200 and not r.cookies
    c.headers["Authorization"] = "Bearer " + r.json()["token"]
    return c


def test_app_signs_in_with_a_token(api, server):
    assert "token" not in api.call(
        "POST", "/auth/signin", json={"email": "owner@example.com", "password": "correct horse battery"}
    )
    c = phone_app(server)
    assert c.get("/api/auth/me").status_code == 200
    with c.websocket_connect("/api/live") as ws:
        ws.send_json({"type": "watch", "cameras": []})
    assert c.post("/api/auth/signout").status_code == 204
    assert c.get("/api/auth/me").status_code == 401


def test_alerts_reach_phones(site, server, monkeypatch):
    monkeypatch.setattr(jobs, "send_notifications", lambda: None)
    sent = []

    def post(url, json, timeout):
        sent.extend(json)
        gone = {"status": "error", "details": {"error": "DeviceNotRegistered"}}
        return httpx.Response(200, json={"data": [gone]}, request=httpx.Request("POST", url))

    monkeypatch.setattr(notify.httpx, "post", post)
    c = phone_app(server)
    assert c.put("/api/phone", json={"token": "nonsense"}).status_code == 422
    assert c.put("/api/phone", json={"token": TOKEN, "min_severity": "high"}).status_code == 204
    for severity in ("low", "high"):
        rule = site.add_rule(severity=severity)
        site.post("/alerts", data={"data": json.dumps(alert_data(site, rule))})
    with SessionLocal() as db:
        notify.push_to_phones(db)
        assert [m["to"] for m in sent] == [TOKEN] and sent[0]["body"] == "Door"
        assert db.query(PhonePush).count() == 0 and db.query(Phone).count() == 0
