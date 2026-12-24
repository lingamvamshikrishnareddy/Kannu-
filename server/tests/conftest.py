import os
import tempfile

tmp = tempfile.mkdtemp(prefix="pehrio-test-")
os.environ["PEHRIO_DATA_DIR"] = tmp
os.environ.setdefault("PEHRIO_DATABASE_URL", f"sqlite:///{tmp}/test.db")
os.environ["PEHRIO_PUBLIC_URL"] = "http://testserver"

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.core.db import Base, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.services.limits import limiter  # noqa: E402

JPEG = b"\xff\xd8\xff" + b"0" * 200


@pytest.fixture(scope="session", autouse=True)
def schema():
    # The real migrations, not create_all, so a missing migration fails the tests.
    command.upgrade(Config("alembic.ini"), "head")


@pytest.fixture(autouse=True)
def clean(schema):
    yield
    limiter._hits.clear()
    with engine.begin() as conn:
        for t in reversed(Base.metadata.sorted_tables):
            conn.execute(t.delete())


@pytest.fixture
def server():
    with TestClient(app) as c:
        yield c


class Api:
    """One browser: its own cookies, and the header the web app sends."""

    def __init__(self):
        self.c = TestClient(app, headers={"X-Pehrio": "1"})

    def call(self, method, path, expect=200, **kw):
        r = self.c.request(method, "/api" + path, **kw)
        assert r.status_code == expect, f"{method} {path}: {r.status_code} {r.text}"
        return r.json() if r.content and "json" in r.headers.get("content-type", "") else r

    def signup(self, email="owner@example.com", org="Spice House"):
        self.call(
            "POST",
            "/auth/signup",
            201,
            json={
                "organization": org,
                "name": "Asha",
                "email": email,
                "password": "correct horse battery",
                "timezone": "Asia/Kolkata",
            },
        )
        return self


@pytest.fixture
def api(server):
    return Api().signup()


@pytest.fixture
def other(server):
    return Api().signup("rival@example.com", "Rival Cafe")


class Site:
    """An organization with a paired connector, a recorder and two cameras."""

    def __init__(self, api, server):
        self.api, self.server = api, server
        r = api.call("POST", "/agents", 201, json={"name": "Back office PC"})
        self.agent_id = r["agent"]["id"]
        p = server.post("/api/agent/pair", json={"key": r["pairing_key"], "version": "1.0.0", "platform": "t"})
        assert p.status_code == 200, p.text
        self.auth = {"Authorization": "Bearer " + p.json()["token"]}
        self.recorder = api.call(
            "POST",
            "/recorders",
            201,
            json={
                "agent_id": self.agent_id,
                "name": "NVR",
                "brand": "hikvision",
                "host": "192.168.1.64",
                "username": "admin",
                "password": "p@ss/word",
                "cameras": [{"channel": 1, "name": "Door"}, {"channel": 2}],
            },
        )
        self.cams = [c["id"] for c in self.recorder["cameras"]]

    def add_rule(self, **kw):
        body = {"name": "After hours", "kind": "intrusion", "severity": "high", **kw}
        return self.api.call("POST", f"/cameras/{self.cams[0]}/rules", 201, json=body)

    def post(self, path, **kw):
        return self.server.post("/api/agent" + path, headers=self.auth, **kw)


@pytest.fixture
def site(api, server):
    return Site(api, server)
