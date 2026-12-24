"""Face detection (YuNet) and recognition (SFace) for attendance."""

import threading
from collections import deque
from dataclasses import dataclass

import cv2
import numpy as np

MODEL = "sface-2021dec"


@dataclass
class Face:
    row: np.ndarray  # YuNet: x, y, w, h, five landmarks, score; in pixels
    embedding: np.ndarray | None = None


class FaceEngine:
    MATCH = 0.45  # cosine similarity. The model's authors suggest 0.363; attendance needs fewer mix-ups.
    MARGIN = 0.06  # how far ahead of the next person the best match must be

    def __init__(self, detector_path: str, recognizer_path: str):
        self.det = cv2.FaceDetectorYN.create(detector_path, "", (320, 320), 0.8, 0.3, 50)
        self.rec = cv2.FaceRecognizerSF.create(recognizer_path, "")
        self.lock = threading.Lock()
        self.people: list[tuple[str, str]] = []
        self.matrix = np.zeros((0, 128), np.float32)

    def set_people(self, faces: list[dict]):
        rows, vecs = [], []
        for f in faces:
            v = np.asarray(f["embedding"], np.float32)
            if f["model"] == MODEL and v.shape == (128,) and np.linalg.norm(v) > 0:
                rows.append((f["person_id"], f["name"]))
                vecs.append(v / np.linalg.norm(v))
        with self.lock:
            self.people, self.matrix = rows, np.stack(vecs) if vecs else np.zeros((0, 128), np.float32)

    def find(self, frame: np.ndarray, width: int = 1280) -> tuple[np.ndarray, list[Face]]:
        h, w = frame.shape[:2]
        k = min(1.0, width / w)
        img = cv2.resize(frame, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else frame
        with self.lock:
            self.det.setInputSize((img.shape[1], img.shape[0]))
            _, rows = self.det.detect(img)
        return img, [Face(r) for r in rows] if rows is not None else []

    def embed(self, img: np.ndarray, face: Face) -> np.ndarray:
        with self.lock:
            v = self.rec.feature(self.rec.alignCrop(img, face.row)).reshape(-1).astype(np.float32)
        return v / (np.linalg.norm(v) or 1)

    @staticmethod
    def usable(img: np.ndarray, face: Face, least: int = 48) -> str:
        """Returns why a face is not good enough to recognize, or ""."""
        x, y, w, h = face.row[:4]
        if min(w, h) < least:
            return "The face is too small. Move closer or crop the photo."
        if x < -w * 0.1 or y < -h * 0.1 or x + w > img.shape[1] + w * 0.1 or y + h > img.shape[0] + h * 0.1:
            return "The face is cut off."
        re, le, nose = face.row[4:6], face.row[6:8], face.row[8:10]
        eyes = float(np.linalg.norm(re - le))
        middle = (re + le) / 2
        if eyes < 0.25 * w or abs(float(nose[0] - middle[0])) > 0.45 * eyes:
            return "The face is turned away. Look at the camera."
        x1, y1 = max(0, int(x)), max(0, int(y))
        crop = cv2.resize(cv2.cvtColor(img[y1 : int(y + h), x1 : int(x + w)], cv2.COLOR_BGR2GRAY), (112, 112))
        if cv2.Laplacian(crop, cv2.CV_64F).var() < 18:
            return "The face is blurred."
        return ""

    def identify(self, v: np.ndarray) -> tuple[str, str, float] | None:
        with self.lock:
            people, matrix = self.people, self.matrix
        if not people:
            return None
        best: dict[str, float] = {}
        names = {}
        for (pid, name), s in zip(people, matrix @ v, strict=True):
            best[pid] = max(best.get(pid, -1.0), float(s))
            names[pid] = name
        ranked = sorted(best.items(), key=lambda kv: -kv[1])
        pid, score = ranked[0]
        if score < self.MATCH or (len(ranked) > 1 and score - ranked[1][1] < self.MARGIN):
            return None
        return pid, names[pid], score

    def enrol(self, data: bytes) -> tuple[np.ndarray | None, str]:
        """One photo of one person in, numbers or a reason out."""
        frame = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if frame is None:
            return None, "The picture could not be read."
        img, faces = self.find(frame)
        if not faces:
            return None, "No face was found. Use a clear photo looking at the camera."
        faces.sort(key=lambda f: -float(f.row[2] * f.row[3]))
        if len(faces) > 1 and faces[1].row[2] > 0.6 * faces[0].row[2]:
            return None, "More than one face is in the photo. Use a photo of one person."
        why = self.usable(img, faces[0], least=70)
        return (None, why) if why else (self.embed(img, faces[0]), "")


class AttendanceDesk:
    """Turns recognitions on one camera into marks: two agreeing looks, then quiet for a while."""

    AGREE_WITHIN = 4.0
    REPEAT_AFTER = 120.0

    def __init__(self):
        self.votes: dict[str, deque] = {}
        self.marked: dict[str, float] = {}

    def vote(self, person_id: str, score: float, now: float) -> float | None:
        """Returns the best score when this vote completes a mark."""
        if now - self.marked.get(person_id, -1e9) < self.REPEAT_AFTER:
            return None
        q = self.votes.setdefault(person_id, deque(maxlen=5))
        q.append((now, score))
        good = [s for t, s in q if now - t <= self.AGREE_WITHIN]
        if len(good) < 2:
            return None
        self.marked[person_id] = now
        q.clear()
        return max(good)
