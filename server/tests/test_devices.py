import io
import zipfile

from app.services.streams import recorder_url


def test_pairing_key_works_once(api, server):
    key = api.call("POST", "/agents", 201, json={"name": "PC"})["pairing_key"]
    body = {"key": key.lower(), "version": "1", "platform": "x"}
    assert server.post("/api/agent/pair", json=body).status_code == 200
    assert server.post("/api/agent/pair", json=body).status_code == 400


def test_repairing_ends_the_old_token(site, server):
    key = site.api.call("POST", f"/agents/{site.agent_id}/pairing-key")["pairing_key"]
    assert site.server.get("/api/agent/config", headers=site.auth).status_code == 200  # until it is used
    server.post("/api/agent/pair", json={"key": key, "version": "1", "platform": "x"})
    assert site.server.get("/api/agent/config", headers=site.auth).status_code == 401


def test_password_reaches_only_the_connector(site):
    assert "p@ss" not in str(site.api.call("GET", "/recorders")) and "p%40ss" not in str(
        site.api.call("GET", "/cameras")
    )
    cfg = site.server.get("/api/agent/config", headers=site.auth).json()
    assert cfg["cameras"][0]["url"] == "rtsp://admin:p%40ss%2Fword@192.168.1.64:554/Streaming/Channels/102"
    assert {r["kind"] for r in cfg["cameras"][0]["rules"]} == {"offline", "tamper"}


def test_attendance_camera_uses_main_stream(site):
    site.api.call("PATCH", f"/cameras/{site.cams[0]}", json={"attendance": "in"})
    cfg = site.server.get("/api/agent/config", headers=site.auth).json()
    assert cfg["cameras"][0]["url"].endswith("/101")


def test_brand_urls():
    assert recorder_url("dahua", "10.0.0.5", 554, "u", "p", 3, True) == (
        "rtsp://u:p@10.0.0.5:554/cam/realmonitor?channel=3&subtype=1"
    )
    assert recorder_url("uniview", "h", 554, "", "", 2, False) == "rtsp://h:554/unicast/c2/s0/live"


def test_changing_the_address_needs_the_password_again(site):
    path = f"/recorders/{site.recorder['id']}"
    body = {"name": "NVR", "host": "10.9.9.9", "username": "admin"}
    site.api.call("PUT", path, 422, json=body)
    site.api.call("PUT", path, json={**body, "password": "new"})
    site.api.call("PUT", path, json={**body, "name": "Renamed"})
    assert "admin:new@" in site.server.get("/api/agent/config", headers=site.auth).json()["cameras"][0]["url"]


def test_custom_recorder(site):
    body = {
        "agent_id": site.agent_id,
        "name": "IP cam",
        "brand": "custom",
        "username": "u",
        "password": "p",
        "cameras": [{"channel": 1}],
    }
    site.api.call("POST", "/recorders", 422, json=body)
    site.api.call(
        "POST",
        "/recorders",
        422,
        json={**body, "cameras": [{"channel": 1, "stream_url": "file:///etc/passwd"}]},
    )
    site.api.call(
        "POST",
        "/recorders",
        201,
        json={**body, "cameras": [{"channel": 1, "stream_url": "rtsp://10.0.0.7/live"}]},
    )
    urls = [c["url"] for c in site.server.get("/api/agent/config", headers=site.auth).json()["cameras"]]
    assert "rtsp://u:p@10.0.0.7/live" in urls


def test_rule_checks(site):
    path = f"/cameras/{site.cams[0]}/rules"
    site.api.call("POST", path, 422, json={"name": "x", "kind": "telepathy"})
    site.api.call("POST", path, 422, json={"name": "x", "kind": "removed", "zone": []})
    site.api.call("POST", path, 422, json={"name": "x", "kind": "line", "zone": [[0, 0]]})
    site.api.call("POST", path, 422, json={"name": "x", "kind": "intrusion", "zone": [[0, 0], [2, 0], [1, 1]]})
    site.api.call("POST", path, 422, json={"name": "x", "kind": "crowd", "params": {"max_people": 0}})
    r = site.add_rule(
        kind="object",
        params={"classes": ["dog"]},
        schedule={"days": [0, 1], "start": "22:00", "end": "06:00"},
    )
    assert r["params"] == {"classes": ["dog"], "seconds": 2}
    site.api.call("DELETE", f"/rules/{r['id']}", 204)


def test_other_organizations_see_nothing(site, other):
    cam, rec, agent = site.cams[0], site.recorder["id"], site.agent_id
    assert other.call("GET", "/cameras") == []
    other.call("GET", f"/cameras/{cam}", 404)
    other.call("PATCH", f"/cameras/{cam}", 404, json={"name": "mine"})
    other.call("DELETE", f"/recorders/{rec}", 404)
    other.call("POST", f"/agents/{agent}/pairing-key", 404)
    other.call(
        "POST",
        "/recorders/probe",
        404,
        json={"agent_id": agent, "brand": "custom", "stream_url": "rtsp://10.0.0.1/x"},
    )


def test_probe_needs_a_live_connector(site):
    r = site.api.call(
        "POST",
        "/recorders/probe",
        409,
        json={"agent_id": site.agent_id, "brand": "hikvision", "host": "192.168.1.64"},
    )
    assert "offline" in r["detail"]


def test_connector_download(api):
    r = api.call("GET", "/agent-package")
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert "pehrio-connector/pehrio_agent/__main__.py" in names and "pehrio-connector/install.ps1" in names
    assert not any("__pycache__" in n for n in names)


def test_deleting_a_recorder_keeps_its_alerts(site):
    import json

    from tests.test_monitoring import alert_data

    rule = site.add_rule()
    site.post("/alerts", data={"data": json.dumps(alert_data(site, rule))})
    site.api.call("DELETE", f"/recorders/{site.recorder['id']}", 204)
    assert site.api.call("GET", "/alerts")["items"][0]["source"] == "Door"
