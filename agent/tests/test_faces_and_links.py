import os
import socket
import threading

import cv2
import httpx
import numpy as np
import pytest

from pehrio_agent.capture import diagnose, hide_login
from pehrio_agent.discovery import parse
from pehrio_agent.faces import MODEL, AttendanceDesk, FaceEngine
from pehrio_agent.outbox import Outbox


@pytest.fixture(scope="module")
def engine():
    if not os.environ.get("PEHRIO_MODELS"):
        pytest.skip("set PEHRIO_MODELS to a folder to test with the real models")
    from pehrio_agent.models import model_path

    return FaceEngine(model_path("yunet"), model_path("sface"))


@pytest.fixture(scope="module")
def portrait():
    from skimage import data  # NASA portrait, public domain

    return cv2.cvtColor(data.astronaut(), cv2.COLOR_RGB2BGR)


def png(img):
    return cv2.imencode(".png", img)[1].tobytes()


def test_enrol_and_recognize_under_other_light_and_size(engine, portrait):
    v, why = engine.enrol(png(portrait))
    assert why == "" and v.shape == (128,)
    engine.set_people([{"person_id": "p1", "name": "A", "model": MODEL, "embedding": v.tolist()},
                       {"person_id": "p2", "name": "B", "model": MODEL,
                        "embedding": np.random.default_rng(0).normal(size=128).tolist()}])  # fmt: skip
    scene = np.full((720, 1280, 3), 90, np.uint8)
    scene[100:484, 400:784] = np.clip(cv2.resize(portrait, (384, 384)) * 0.7, 0, 255)
    img, faces = engine.find(cv2.GaussianBlur(scene, (3, 3), 0))
    assert len(faces) == 1 and engine.usable(img, faces[0]) == ""
    pid, _, score = engine.identify(engine.embed(img, faces[0]))
    assert pid == "p1" and score > 0.6


def test_poor_photos_are_explained(engine, portrait):
    assert "No face" in engine.enrol(png(np.full((300, 300, 3), 128, np.uint8)))[1]
    assert "could not be read" in engine.enrol(b"not a picture")[1]
    assert "More than one" in engine.enrol(png(np.hstack([portrait, portrait])))[1]
    assert "small" in engine.enrol(png(cv2.resize(portrait, (200, 200))))[1]


def test_strangers_are_not_matched(engine):
    engine.set_people([{"person_id": "p", "name": "A", "model": MODEL, "embedding": [1.0] + [0.0] * 127}])
    assert engine.identify(np.eye(128, dtype=np.float32)[5]) is None


def test_two_agreeing_looks_make_one_mark():
    d = AttendanceDesk()
    assert d.vote("p", 0.5, 0) is None
    assert d.vote("p", 0.6, 1) == 0.6
    assert d.vote("p", 0.9, 5) is None
    assert d.vote("p", 0.9, 200) is None  # one look alone, long after
    assert d.vote("q", 0.9, 0) is None and d.vote("q", 0.9, 10) is None  # too far apart


def test_outbox_keeps_order_and_survives(tmp_path):
    got, online = [], threading.Event()

    def server(request):
        if not online.is_set():
            raise httpx.ConnectError("down")
        got.append(request.url.path)
        return httpx.Response(422 if "bad" in request.url.path else 200, json={})

    http = httpx.Client(transport=httpx.MockTransport(server), base_url="http://x/api")
    first = Outbox(tmp_path / "o.db", http)
    for p in ("/a", "/bad", "/b"):
        first.put(p, {})
    first.stop()
    assert first.waiting() == 3
    online.set()
    again = Outbox(tmp_path / "o.db", http)
    for _ in range(100):
        if not again.waiting():
            break
        threading.Event().wait(0.05)
    assert got[:3] == ["/api/a", "/api/bad", "/api/b"]


def rtsp_server(answers):
    s = socket.create_server(("127.0.0.1", 0))

    def run():
        c, _ = s.accept()
        for a in answers:
            c.recv(4096)
            c.sendall(a.encode())
        c.close()

    threading.Thread(target=run, daemon=True).start()
    return s.getsockname()[1]


def test_failures_are_explained():
    ask = 'RTSP/1.0 401 Unauthorized\r\nCSeq: 1\r\nWWW-Authenticate: Digest realm="r", nonce="n"\r\n\r\n'
    url = "rtsp://admin:secret@127.0.0.1:{}/x"
    assert "password is wrong" in diagnose(url.format(rtsp_server([ask, "RTSP/1.0 401 Unauthorized\r\n\r\n"])))
    assert "no such channel" in diagnose(url.format(rtsp_server([ask, "RTSP/1.0 404 Not Found\r\n\r\n"])))
    assert diagnose(url.format(rtsp_server([ask, "RTSP/1.0 200 OK\r\n\r\n"]))) == ""
    closed = socket.create_server(("127.0.0.1", 0))
    port = closed.getsockname()[1]
    closed.close()
    assert str(port) in diagnose(url.format(port))
    assert hide_login("rtsp://admin:secret@10.0.0.1/x") == "rtsp://10.0.0.1/x"


def test_discovery_answer():
    xml = ("<d:Scopes>onvif://www.onvif.org/name/Front%20Door onvif://www.onvif.org/hardware/DS-7608</d:Scopes>"
           "<d:XAddrs>http://192.168.1.64/onvif/device_service http://[fe80::1]/onvif</d:XAddrs>")  # fmt: skip
    assert parse(xml, "192.168.1.64") == {"host": "192.168.1.64", "name": "Front Door", "model": "DS-7608"}
    assert parse("<x/>", "1.2.3.4") is None
