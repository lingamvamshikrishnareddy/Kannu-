"""One camera from picture to alert."""

import logging
import threading
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import cv2

from .capture import Capture
from .faces import AttendanceDesk, FaceEngine
from .rules import EVERY_PICTURE, NEEDS_SCENE_AI, Finding, Line, Scene, build, local_now
from .scene_ai import Looker
from .tracker import BAGS, Tracker
from .vision import MotionGate, shrink

log = logging.getLogger("pehrio.worker")
MARIGOLD = (0, 165, 245)
ANALYSE_FPS = 6.0  # flames need quick looks; the detector is far slower and sets its own pace
DETECT_EVERY = 0.2
IDLE_DETECT_EVERY = 1.0
FACE_EVERY = 0.4
LIVE_FPS = 8.0


def jpeg(frame, width: int, quality: int) -> bytes:
    ok, buf = cv2.imencode(".jpg", shrink(frame, width), [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise ValueError("The picture could not be encoded")
    return buf.tobytes()


def draw(frame, boxes, thickness: int = 2):
    h, w = frame.shape[:2]
    for x1, y1, x2, y2 in boxes:
        cv2.rectangle(frame, (int(x1 * w), int(y1 * h)), (int(x2 * w), int(y2 * h)), MARIGOLD, thickness, cv2.LINE_AA)
    return frame


class CameraWorker:
    def __init__(
        self,
        spec: dict,
        timezone: str,
        detector: Callable,
        faces: FaceEngine | None,
        outbox,
        send_live,
        scene_ai: Callable | None = None,
        custom: Callable | None = None,
        start: bool = True,
    ):
        self.spec, self.id, self.name, self.timezone = spec, spec["id"], spec["name"], timezone
        self.detector, self.faces, self.outbox, self.send_live = detector, faces, outbox, send_live
        self.rules = build(spec["rules"])
        self.offline_rule = next((r for r in spec["rules"] if r["kind"] == "offline"), None)
        self.offline_told = False
        self.need_objects = any(r.kind != "tamper" for r in self.rules)
        self.scene_ai, self.custom, self.looker, self.problem = scene_ai, custom, None, ""
        self.need_ai = any(r.kind in NEEDS_SCENE_AI for r in self.rules)
        self.tracker, self.gate, self.desk = Tracker(), MotionGate(), AttendanceDesk()
        self.watched = threading.Event()
        self.boxes: list = []
        self.busy = False
        # The live view marks people and vehicles, and whatever else a rule asks for. Not every bowl on a shelf.
        self.shown = {"person", "car", "truck", "bus", "motorcycle", "bicycle", "knife", "baseball bat"} | BAGS
        self.shown |= {c for r in spec["rules"] for c in r["params"].get("classes", [])}
        self.tracks: list = []
        self.fps = 0.0
        self._detected = self._faced = -1e9
        self._counts_sent = time.monotonic()
        self._stop = threading.Event()
        if not start:  # tools/try_video.py feeds pictures itself
            return
        self.capture = Capture(spec["url"], self.name)
        self.threads = [
            threading.Thread(target=self._analyse, name=f"analyse-{self.name}", daemon=True),
            threading.Thread(target=self._live, name=f"live-{self.name}", daemon=True),
        ]
        for t in self.threads:
            t.start()

    def stop(self):
        self._stop.set()
        self.capture.stop()
        self.watched.set()
        self._flush_counts()

    def state(self) -> dict:
        silent = time.monotonic() - (self.capture.stamp or self.capture.started)
        status = "online" if self.capture.stamp and silent < 15 else "waiting" if silent < 15 else "offline"
        at = datetime.now(UTC) - timedelta(seconds=silent) if self.capture.stamp else None
        return {
            "id": self.id,
            "status": status,
            "detail": (self.problem if status == "online" else self.capture.error)[:255],
            "levels": {r.id: r.level for r in self.rules if getattr(r, "level", None)},
            "last_frame_at": at.isoformat() if at else None,
        }

    def snapshot(self) -> bytes | None:
        frame = self.capture.frame
        return jpeg(frame, 1280, 80) if frame is not None else None

    # --- analysis -----------------------------------------------------------------------
    def _analyse(self):
        number, due = 0, 0.0
        while not self._stop.is_set():
            try:
                time.sleep(max(0.0, min(due - time.monotonic(), 1.0)))
                got = self.capture.next(number, 2.0)
                if not got:
                    self._check_offline()
                    continue
                self.offline_told = False
                number, now, frame = got
                due = time.monotonic() + 1 / ANALYSE_FPS
                self.process(frame, now)
                self.fps = 0.9 * self.fps + 0.1 / max(time.monotonic() - due + 1 / ANALYSE_FPS, 1 / ANALYSE_FPS)
                if time.monotonic() - self._counts_sent > 60:
                    self._flush_counts()
            except Exception:  # one bad picture must never end the watch
                log.exception("%s: analysis failed", self.name)
                self._stop.wait(1)

    def process(self, frame, now: float):
        looked = False
        if self.need_objects:
            moved = self.gate.update(frame)
            every = DETECT_EVERY if moved or self.busy else IDLE_DETECT_EVERY
            if now - self._detected >= every - 0.01:
                self._detected, looked = now, True
                self.tracks = self.tracker.update(self.detector(frame), now)
                self.boxes = [t.box for t in self.tracks if now - t.seen < 1.0 and t.label in self.shown]
                self.busy = bool(self.tracks)
        people = [t.box for t in self.tracks if t.label == "person"]
        if looked and self.need_ai:
            self.looker = self.looker or Looker(self.scene_ai())
            self.looker.begin(frame, now)
        scene = Scene(now, frame, self.tracks, self.looker, self.custom, people)
        clock = local_now(self.timezone)
        for rule in self.rules:
            if rule.kind not in EVERY_PICTURE and not looked:
                continue
            try:
                found = rule.step(scene, clock)
            except Exception as e:  # one broken rule, such as a missing custom model, must not stop the others
                if not self.problem:
                    log.exception("%s: rule %s failed", self.name, rule.name)
                self.problem = f"Rule {rule.name} can't run: {e}"
                continue
            if found:
                self._alert(rule.id, rule.kind, found, frame if found.frame is None else found.frame)
        if self.spec["attendance"] != "off" and self.faces and now - self._faced >= FACE_EVERY:
            self._faced = now
            self._look_for_faces(frame, now)

    def _alert(self, rule_id: str, kind: str, found: Finding, frame):
        log.info("%s: %s. %s", self.name, found.title, found.detail)
        picture = None
        if frame is not None:
            picture = jpeg(draw(shrink(frame, 1280).copy(), found.boxes), 1280, 85)
        body = {
            "uid": uuid.uuid4().hex, "camera_id": self.id, "rule_id": rule_id, "kind": kind, "title": found.title,
            "detail": found.detail[:500], "occurred_at": datetime.now(UTC).isoformat(),
        }  # fmt: skip
        self.outbox.put("/agent/alerts", body, picture)

    def _check_offline(self):
        r = self.offline_rule
        silent = time.monotonic() - (self.capture.stamp or self.capture.started)
        if r and not self.offline_told and silent >= r["params"]["seconds"]:
            self.offline_told = True
            self._alert(r["id"], "offline", Finding("Camera stopped sending video", self.capture.error), None)

    def _look_for_faces(self, frame, now: float):
        img, faces = self.faces.find(frame)
        for face in faces:
            if self.faces.usable(img, face):
                continue
            who = self.faces.identify(self.faces.embed(img, face))
            if not who:
                continue
            score = self.desk.vote(who[0], who[2], now)
            if score is not None:
                log.info("%s: attendance mark", self.name)
                body = {
                    "uid": uuid.uuid4().hex, "camera_id": self.id, "person_id": who[0], "score": score,
                    "occurred_at": datetime.now(UTC).isoformat(),
                }  # fmt: skip
                self.outbox.put("/agent/marks", body)

    def _flush_counts(self):
        self._counts_sent = time.monotonic()
        totals: dict[str, list[int]] = {}
        for r in self.rules:
            if isinstance(r, Line):
                t = totals.setdefault(r.params.get("what", "people"), [0, 0])
                entered, exited = r.take_counts()
                t[0] += entered
                t[1] += exited
        for what, (entered, exited) in totals.items():
            if entered or exited:
                body = {
                    "uid": uuid.uuid4().hex, "camera_id": self.id, "hour": datetime.now(UTC).isoformat(), "what": what,
                    "entered": entered, "exited": exited,
                }  # fmt: skip
                self.outbox.put("/agent/counts", body)

    # --- live view: only while somebody is looking -----------------------------------------
    def _live(self):
        number = 0
        while True:
            self.watched.wait()
            if self._stop.is_set():
                return
            start = time.monotonic()
            got = self.capture.next(number, 1.0)
            if got:
                number = got[0]
                try:
                    small = shrink(got[2], 960)
                    small = small.copy() if small is got[2] else small
                    self.send_live(self.id, jpeg(draw(small, self.boxes), 960, 68))
                except Exception:
                    log.exception("%s: live view failed", self.name)
                    self._stop.wait(1)
            self._stop.wait(max(0.0, 1 / LIVE_FPS - (time.monotonic() - start)))
