import json

import pytest
from fastapi import WebSocketDisconnect

from tests.conftest import JPEG


def test_live_video_goes_only_to_the_right_people(site, other, server):
    cam = site.cams[0]
    with server.websocket_connect("/api/agent/ws", headers=site.auth) as agent:
        assert agent.receive_json() == {"type": "watch", "cameras": []}
        origin = {"origin": "http://testserver"}

        def cookies(a):
            return {**origin, "cookie": "; ".join(f"{k}={v}" for k, v in a.c.cookies.items())}

        with (
            server.websocket_connect("/api/live", headers=cookies(site.api)) as mine,
            server.websocket_connect("/api/live", headers=cookies(other)) as theirs,
        ):
            theirs.send_json({"type": "watch", "cameras": [cam]})
            mine.send_json({"type": "watch", "cameras": [cam]})
            assert agent.receive_json() == {"type": "watch", "cameras": [cam]}
            agent.send_bytes(b"f" * 32 + JPEG)  # not this connector's camera: dropped
            agent.send_bytes(cam.encode() + JPEG)
            while True:
                m = mine.receive()
                if m.get("bytes"):
                    break
            assert m["bytes"] == cam.encode() + JPEG
            agent.send_text("not json")  # must not break the connection
            agent.send_json({"type": "status", "version": "1.2", "cameras": [{"id": cam, "status": "online"}]})
            while True:
                m = json.loads(mine.receive()["text"])
                if m["type"] == "cameras":
                    break
            assert site.api.call("GET", f"/cameras/{cam}")["status"] == "online"
            assert site.api.call("GET", "/agents")[0]["online"] is True
            other.call("GET", "/auth/me")


def test_sockets_need_sign_in(server, site):
    for path, headers in (
        ("/api/agent/ws", {"authorization": "Bearer nope"}),
        ("/api/live", {"origin": "http://testserver"}),
        (
            "/api/live",
            {
                "origin": "https://evil.example",
                "cookie": "; ".join(f"{k}={v}" for k, v in site.api.c.cookies.items()),
            },
        ),
    ):
        with pytest.raises(WebSocketDisconnect), server.websocket_connect(path, headers=headers) as ws:
            ws.receive_json()
