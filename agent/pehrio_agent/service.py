"""Keeps the connector running: one link to the server, one worker per camera."""

import base64
import json
import logging
import os
import platform
import queue
import threading
import time
from urllib.parse import urlsplit

import httpx
from websockets.exceptions import ConnectionClosed, InvalidStatus, WebSocketException
from websockets.sync.client import connect

from . import __version__
from .capture import grab_one
from .discovery import discover
from .faces import MODEL, FaceEngine
from .models import model_path
from .outbox import Outbox
from .state import read_json, state_dir, write_private
from .worker import CameraWorker, jpeg

log = logging.getLogger("pehrio.service")


class NotPaired(Exception):
    pass


class Service:
    def __init__(self):
        self.dir = state_dir()
        cred = read_json(self.dir / "credentials.json")
        if not cred:
            raise NotPaired("This computer is not paired yet. Run: pehrio-connector pair")
        self.server, self.token = cred["server"], cred["token"]
        self.http = httpx.Client(
            base_url=self.server + "/api",
            timeout=30,
            headers={"Authorization": f"Bearer {self.token}", "User-Agent": f"pehrio-connector/{__version__}"},
        )
        self.outbox = Outbox(self.dir / "outbox.db", self.http)
        self.workers: dict[str, CameraWorker] = {}
        self.specs: dict[str, str] = {}
        self.watching: set[str] = set()
        self.outgoing: queue.Queue = queue.Queue(maxsize=60)
        self.reload = threading.Event()
        self.stopping = threading.Event()
        self.revoked = False
        self.detector = None
        self.faces: FaceEngine | None = None
        self.scene_ai = None
        self.custom: dict = {}
        self.loading = threading.Lock()
        self.jobs_failed: dict[str, int] = {}

    # --- configuration ----------------------------------------------------------------------
    def _detector(self):
        with self.loading:
            if self.detector is None:
                from .detector import Detector

                self.detector = Detector(model_path(os.environ.get("PEHRIO_MODEL", "yolox_tiny")))
            return self.detector

    def _faces(self) -> FaceEngine:
        if self.faces is None:
            self.faces = FaceEngine(model_path("yunet"), model_path("sface"))
        return self.faces

    def _scene_ai(self):
        with self.loading:
            if self.scene_ai is None:
                from .scene_ai import SceneAI

                self.scene_ai = SceneAI(model_path("scene"))
            return self.scene_ai

    def _custom(self, name: str, frame):
        """Runs a model that the owner put into the custom-models folder as NAME.onnx and NAME.txt."""
        with self.loading:
            if name not in self.custom:
                from .detector import Detector

                base = self.dir / "custom-models" / name
                model, names = base.with_suffix(".onnx"), base.with_suffix(".txt")
                if not model.is_file() or not names.is_file():
                    raise FileNotFoundError(f"put {name}.onnx and {name}.txt into {base.parent}")
                labels = [s.strip() for s in names.read_text(encoding="utf-8").splitlines() if s.strip()]
                self.custom[name] = Detector(str(model), names=labels)
            detector = self.custom[name]
        return detector(frame)

    def fetch_config(self) -> dict | None:
        """The current settings, or the last known ones when the server can't be reached."""
        cache = self.dir / "config.json"
        try:
            r = self.http.get("/agent/config")
            if r.status_code == 401:
                self.revoked = True
                cache.unlink(missing_ok=True)
                return None
            r.raise_for_status()
            write_private(cache, r.json())
            return r.json()
        except (httpx.HTTPError, ValueError) as e:
            log.warning("No settings from the server (%s), using the last ones", type(e).__name__)
            return read_json(cache) if not self.workers else None

    def apply(self, cfg: dict):
        wanted = {c["id"]: c for c in cfg["cameras"]}
        needs_faces = any(c["attendance"] != "off" for c in wanted.values())
        if needs_faces:
            self._faces().set_people(cfg["faces"])
        for cid in list(self.workers):
            spec = json.dumps([wanted.get(cid), cfg["timezone"]], sort_keys=True)
            if spec != self.specs[cid]:
                self.workers.pop(cid).stop()
        for cid, c in wanted.items():
            if cid not in self.workers:
                log.info("Watching %s", c["name"])
                self.specs[cid] = json.dumps([c, cfg["timezone"]], sort_keys=True)
                faces = self.faces if c["attendance"] != "off" else None
                w = CameraWorker(
                    c,
                    cfg["timezone"],
                    lambda f: self._detector()(f),
                    faces,
                    self.outbox,
                    self.send_live,
                    self._scene_ai,
                    self._custom,
                )
                self.workers[cid] = w
        self._apply_watch()
        for job in cfg["face_jobs"]:
            self._enrol(job)

    def _enrol(self, job: str):
        if self.jobs_failed.get(job, 0) >= 3:
            return
        try:
            r = self.http.get(f"/agent/face-jobs/{job}/photo")
            if r.status_code == 404:
                return
            r.raise_for_status()
            v, why = self._faces().enrol(r.content)
            body = {"ok": v is not None, "error": why, "model": MODEL, "embedding": v.tolist() if v is not None else []}
            self.http.post(f"/agent/face-jobs/{job}", json=body).raise_for_status()
        except Exception:
            self.jobs_failed[job] = self.jobs_failed.get(job, 0) + 1
            log.exception("Face enrolment failed")

    def _config_loop(self):
        while not self.stopping.is_set():
            self.reload.clear()
            try:
                cfg = self.fetch_config()
                if self.revoked:
                    log.error("This connector was removed or paired on another computer. Pair it again.")
                    self.stop()
                    return
                if cfg:
                    self.apply(cfg)
                    self.send({"type": "config_loaded"})
                    self.send(self.status())
            except Exception:
                log.exception("Could not apply the settings")
            self.reload.wait(300)

    # --- live link ------------------------------------------------------------------------------
    def send(self, msg: dict):
        try:
            self.outgoing.put_nowait(json.dumps(msg))
        except queue.Full:
            log.warning("The live link is behind, a message was dropped")

    def send_live(self, camera_id: str, data: bytes):
        if self.outgoing.qsize() < 12:  # skip pictures on a slow line instead of falling behind
            self.outgoing.put(camera_id.encode() + data)

    def _apply_watch(self):
        for cid, w in list(self.workers.items()):
            if cid in self.watching:
                w.watched.set()
            else:
                w.watched.clear()

    def status(self) -> dict:
        ws = list(self.workers.values())
        stats = {
            "cameras": len(ws),
            "detect_ms": round(self.detector.ms) if self.detector else None,
            "analysis_fps": round(sum(w.fps for w in ws) / len(ws), 1) if ws else None,
            "waiting_uploads": self.outbox.waiting(),
        }
        return {
            "type": "status", "version": __version__, "platform": f"{platform.system()} {platform.release()}"[:120],
            "stats": stats, "cameras": [w.state() for w in ws],
        }  # fmt: skip

    def _handle(self, msg: dict):
        kind, rid = msg.get("type"), msg.get("request_id")
        if kind == "config_changed":
            self.reload.set()
        elif kind == "watch":
            self.watching = set(msg["cameras"])
            self._apply_watch()
        elif kind == "probe":
            threading.Thread(target=self._probe, args=(rid, msg["url"]), daemon=True).start()
        elif kind == "discover":
            threading.Thread(
                target=lambda: self.send({"type": "reply", "request_id": rid, "devices": discover()}), daemon=True
            ).start()

    def _probe(self, rid: str, url: str):
        try:
            frame, why = grab_one(url)
        except Exception as e:
            log.exception("Probe failed")
            frame, why = None, f"The test failed: {type(e).__name__}"
        out = {"type": "reply", "request_id": rid, "ok": frame is not None, "error": why}
        if frame is not None:
            out |= {
                "image": base64.b64encode(jpeg(frame, 640, 75)).decode(),
                "width": frame.shape[1],
                "height": frame.shape[0],
            }
        self.send(out)

    def _link_loop(self):
        u = urlsplit(self.server)
        url = f"{'wss' if u.scheme == 'https' else 'ws'}://{u.netloc}{u.path}/api/agent/ws"
        wait = 1.0
        while not self.stopping.is_set():
            try:
                headers = {"Authorization": f"Bearer {self.token}"}
                with connect(url, additional_headers=headers, open_timeout=15, max_size=1_000_000) as ws:
                    log.info("Connected to %s", self.server)
                    wait = 1.0
                    while not self.outgoing.empty():  # old pictures are of no use
                        self.outgoing.get_nowait()
                    self.reload.set()
                    gone = threading.Event()

                    def writer(ws=ws, gone=gone):
                        last = 0.0
                        while not gone.is_set() and not self.stopping.is_set():
                            try:
                                if time.monotonic() - last > 20:
                                    last = time.monotonic()
                                    ws.send(json.dumps(self.status()))
                                ws.send(self.outgoing.get(timeout=1))
                            except queue.Empty:
                                continue
                            except (ConnectionClosed, OSError):
                                return
                            except Exception:
                                log.exception("Sending failed")

                    t = threading.Thread(target=writer, name="link-writer", daemon=True)
                    t.start()
                    try:
                        for raw in ws:
                            try:
                                self._handle(json.loads(raw))
                            except (ValueError, KeyError):
                                log.warning("Unknown message from the server")
                            if self.stopping.is_set():
                                break
                    finally:
                        gone.set()
            except InvalidStatus as e:
                log.warning("The server refused the link: %s", e.response.status_code)
                self.reload.set()  # asks for the settings, which tells whether the pairing is still good
            except (OSError, WebSocketException) as e:
                log.warning("No link to the server (%s)", type(e).__name__)
            self.watching = set()
            self._apply_watch()
            self.stopping.wait(wait)
            wait = min(wait * 2, 60)

    def _snapshot_loop(self):
        """A still per camera every five minutes, and right after it first shows a picture."""
        sent: dict[str, float] = {}
        while not self.stopping.wait(3):
            for cid, w in list(self.workers.items()):
                if time.monotonic() - sent.get(cid, -1e9) < 300 or w.state()["status"] != "online":
                    continue
                try:
                    data = w.snapshot()
                    if data:
                        self.http.post(
                            f"/agent/cameras/{cid}/snapshot", files={"snapshot": ("s.jpg", data, "image/jpeg")}
                        )
                        sent[cid] = time.monotonic()
                        self.send(self.status())
                except httpx.HTTPError:
                    sent[cid] = time.monotonic() - 270  # again in half a minute

    def stop(self):
        self.stopping.set()
        self.reload.set()

    def run(self):
        loops = (self._config_loop, self._link_loop, self._snapshot_loop)
        for fn in loops:
            threading.Thread(target=fn, name=fn.__name__, daemon=True).start()
        try:
            while not self.stopping.wait(1):
                pass
        finally:
            self.stop()
            for w in self.workers.values():
                w.stop()
            self.outbox.stop()
        return 3 if self.revoked else 0
