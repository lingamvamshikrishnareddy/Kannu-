"""Tries rules on a recording, without a server: python tools/try_video.py VIDEO KIND [KIND...] [key=value...]

Example: python tools/try_video.py shop.mp4 fall fight sensitivity=high seconds=2
Prints each alert with its time in the video and saves the pictures next to it with --save.
"""

import json
import sys
from pathlib import Path

import cv2

from pehrio_agent.detector import Detector
from pehrio_agent.models import model_path
from pehrio_agent.scene_ai import SceneAI
from pehrio_agent.worker import ANALYSE_FPS, CameraWorker

DEFAULTS = {
    "sensitivity": "normal", "seconds": 3, "items": ["gun", "knife", "bat"], "classes": ["car"], "max_people": 5,
    "people": 5, "speed": 2, "distance": 0.5, "capacity": 5, "alert_on": "any", "what": "people", "metres": 20,
    "limit": 30, "vehicles": 5,
}  # fmt: skip
_loaded: dict = {}


def load(name: str, make):
    if name not in _loaded:
        _loaded[name] = make(model_path(name))
    return _loaded[name]


class Printer:
    def __init__(self):
        self.now, self.alerts = 0.0, []

    def put(self, path, body, picture=None):
        if path == "/agent/alerts":
            self.alerts.append((round(self.now, 1), body["kind"], body["title"], body["detail"], picture))


def try_frames(frames, fps: float, rules: list[dict]) -> CameraWorker:
    """Runs (kind, zone, params, cooldown) rules over pictures at the speed a live camera would have."""
    specs = [
        {"id": f"{i}-{r['kind']}", "name": r["kind"], "zone": r.get("zone", []), "schedule": None,
         "cooldown_seconds": r.get("cooldown", 5), "kind": r["kind"], "params": DEFAULTS | r.get("params", {})}
        for i, r in enumerate(rules)
    ]  # fmt: skip
    out = Printer()
    spec = {"id": "0" * 32, "name": "video", "rules": specs, "attendance": "off"}
    w = CameraWorker(spec, "UTC", lambda f: load("yolox_tiny", Detector)(f), None, out, None,
                     lambda: load("scene", SceneAI), None, start=False)  # fmt: skip
    step = max(1, round(fps / ANALYSE_FPS))
    for i, frame in enumerate(frames):
        if i % step == 0:
            out.now = i / fps
            w.process(frame, 1000 + i / fps)
    if w.problem:
        print(w.problem)
    return w


def read(path):
    cap = cv2.VideoCapture(str(path))
    while (got := cap.read())[0]:
        yield got[1]


if __name__ == "__main__":
    args = [a for a in sys.argv[2:] if a != "--save"]
    params = {
        k: json.loads(v) if v[:1] in '[{"-0123456789' else v for k, v in (a.split("=", 1) for a in args if "=" in a)
    }
    kinds = [a for a in args if "=" not in a]
    rate = cv2.VideoCapture(sys.argv[1]).get(cv2.CAP_PROP_FPS) or 25
    done = try_frames(read(sys.argv[1]), rate, [{"kind": k, "params": params} for k in kinds])
    for n, (t, kind, title, detail, picture) in enumerate(done.outbox.alerts):
        print(f"{t:7.1f} s  {title}. {detail}")
        if "--save" in sys.argv and picture:
            Path(f"{Path(sys.argv[1]).stem}-{n:03d}-{kind}.jpg").write_bytes(picture)
