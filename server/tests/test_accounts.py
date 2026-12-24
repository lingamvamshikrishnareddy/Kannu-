from fastapi.testclient import TestClient

from app.main import app
from app.services import notify
from tests.conftest import Api


def test_signup_signin_signout(api):
    assert api.call("GET", "/auth/me")["user"]["role"] == "owner"
    api.call("POST", "/auth/signout", 204)
    api.call("GET", "/auth/me", 401)
    api.call("POST", "/auth/signin", 401, json={"email": "owner@example.com", "password": "wrong password"})
    api.call("POST", "/auth/signin", json={"email": "OWNER@example.com", "password": "correct horse battery"})
    api.call("GET", "/auth/me")


def test_duplicate_email_and_weak_password(api):
    body = {"organization": "X", "name": "Y", "email": "owner@example.com", "password": "long enough pw"}
    Api().call("POST", "/auth/signup", 409, json=body)
    r = Api().call("POST", "/auth/signup", 422, json={**body, "email": "a@example.com", "password": "short"})
    assert "short" not in r["detail"].replace("shorter", "")


def test_writes_need_the_header(api):
    bare = TestClient(app, cookies=dict(api.c.cookies))
    assert bare.get("/api/auth/me").status_code == 200
    assert bare.post("/api/agents", json={"name": "x"}).status_code == 403


def test_signin_is_rate_limited(api):
    a = Api()
    for _ in range(8):
        a.call("POST", "/auth/signin", 401, json={"email": "owner@example.com", "password": "nope nope nope"})
    a.call("POST", "/auth/signin", 429, json={"email": "owner@example.com", "password": "correct horse battery"})


def invite(api, email, role):
    r = api.call("POST", "/team", 201, json={"email": email, "name": role.title(), "role": role})
    token = r["link"].split("#")[1]
    member = Api()
    member.call("POST", "/auth/set-password", json={"token": token, "password": "another long password"})
    member.call("POST", "/auth/set-password", 400, json={"token": token, "password": "another long password"})
    return member, r["member"]["id"]


def test_roles(api):
    viewer, viewer_id = invite(api, "v@example.com", "viewer")
    operator, _ = invite(api, "o@example.com", "operator")
    admin, admin_id = invite(api, "a@example.com", "admin")
    viewer.call("GET", "/cameras")
    viewer.call("GET", "/people", 403)
    viewer.call("POST", "/alerts/bulk", 403, json={"ids": ["x"], "status": "dismissed"})
    operator.call("GET", "/people")
    operator.call("POST", "/agents", 403, json={"name": "x"})
    admin.call("POST", "/agents", 201, json={"name": "x"})
    admin.call("POST", "/team", 403, json={"email": "b@example.com", "name": "B", "role": "admin"})
    admin.call("DELETE", f"/team/{admin_id}", 400)
    api.call("PATCH", f"/team/{viewer_id}", json={"active": False})
    viewer.call("GET", "/auth/me", 401)


def test_forgot_password(api, monkeypatch):
    sent = []
    api.call("POST", "/auth/forgot", 400, json={"email": "owner@example.com"})
    monkeypatch.setattr(
        "app.api.auth.get_settings",
        lambda: type(
            "S",
            (),
            {"smtp_host": "x", "public_url": "http://testserver", "session_days": 1, "cookie_secure": False},
        )(),
    )
    monkeypatch.setattr(notify, "send_email", lambda to, subject, text, image=None: sent.append((to, text)))
    a = Api()
    a.call("POST", "/auth/forgot", 202, json={"email": "nobody@example.com"})
    assert not sent
    a.call("POST", "/auth/forgot", 202, json={"email": "owner@example.com"})
    token = sent[0][1].split("#")[1].split()[0]
    a.call("POST", "/auth/set-password", json={"token": token, "password": "brand new password"})
    api.call("GET", "/auth/me", 401)  # every older session ended


def test_settings_and_audit(api):
    org = {
        "name": "Spice",
        "timezone": "Asia/Dubai",
        "retention_days": 7,
        "shift_start": "10:00",
        "grace_minutes": 5,
    }
    assert api.call("PUT", "/organization", json=org)["organization"]["shift_start"] == "10:00"
    api.call("PUT", "/organization", 422, json={**org, "timezone": "Mars/Base"})
    api.call("PUT", "/organization", 422, json={**org, "shift_start": "25:00"})
    actions = [e["action"] for e in api.call("GET", "/audit")["items"]]
    assert "Changed organization settings" in actions and "Created the organization" in actions
