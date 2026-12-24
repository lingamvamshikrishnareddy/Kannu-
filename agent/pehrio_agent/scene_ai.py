"""Answers questions about a person or a view, such as "is this head wearing a hard hat?".

OpenCLIP (ViT-B/32, LAION-2B, MIT) turns a cut-out into 512 numbers; so were the sentences in assets/checks.npz,
beforehand, by tools/build_models.py. Comparing the two gives the answer. One look costs about 75 ms on two CPU
cores, so each camera gets a small budget and rules collect several looks before they speak.
"""

import threading
from importlib import resources

import cv2
import numpy as np

MEAN = np.array([0.48145466, 0.4578275, 0.40821073], np.float32)
STD = np.array([0.26862954, 0.26130258, 0.27577711], np.float32)
PARTS = {  # which part of a person's box each check looks at: left, top, right, bottom in box sizes
    "full": (-0.12, -0.06, 1.12, 1.06),
    "head": (0.0, -0.04, 1.0, 0.24),
    "torso": (0.0, 0.12, 1.0, 0.6),
    "view": (0.0, 0.0, 1.0, 1.0),
}


def square(img: np.ndarray, size: int = 224) -> np.ndarray:
    """Keeps the whole cut-out; people are tall and a centre crop would lose head and hands."""
    h, w = img.shape[:2]
    k = size / max(h, w)
    small = cv2.resize(
        img, (max(1, round(w * k)), max(1, round(h * k))), interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC
    )
    out = np.full((size, size, 3), 124, np.uint8)
    y, x = (size - small.shape[0]) // 2, (size - small.shape[1]) // 2
    out[y : y + small.shape[0], x : x + small.shape[1]] = small
    return ((out[..., ::-1] / np.float32(255) - MEAN) / STD).transpose(2, 0, 1).astype(np.float32)


def cut(frame: np.ndarray, box, part: str = "full") -> np.ndarray | None:
    h, w = frame.shape[:2]
    a, b, c, d = PARTS[part]
    bw, bh = box[2] - box[0], box[3] - box[1]
    x1, y1 = max(0, int((box[0] + a * bw) * w)), max(0, int((box[1] + b * bh) * h))
    x2, y2 = min(w, int((box[0] + c * bw) * w) + 1), min(h, int((box[1] + d * bh) * h) + 1)
    return frame[y1:y2, x1:x2] if x2 - x1 >= 12 and y2 - y1 >= 12 else None


class SceneAI:
    """One per connector, shared by all cameras."""

    def __init__(self, path: str, threads: int = 0):
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.log_severity_level = 3
        opts.intra_op_num_threads = threads
        self.session = ort.InferenceSession(path, opts, providers=["CPUExecutionProvider"])
        self.lock = threading.Lock()
        with resources.files(__package__).joinpath("assets/checks.npz").open("rb") as f:
            data = np.load(f)
            self.checks = {k.removeprefix("text_"): data[k] for k in data.files if k.startswith("text_")}
            self.positives = {k: int(data[f"n_{k}"]) for k in self.checks}
            self.fight = (data["fight_w"], float(data["fight_b"]))

    def embed(self, img: np.ndarray) -> np.ndarray:
        with self.lock:
            return self.session.run(None, {"images": square(img)[None]})[0][0]

    def answer(self, check: str, v: np.ndarray) -> float:
        z = 100 * (self.checks[check] @ v)
        p = np.exp(z - z.max())
        return float(p[: self.positives[check]].sum() / p.sum())

    def struggle(self, v: np.ndarray, motion: np.ndarray) -> float:
        w, b = self.fight
        return float(1 / (1 + np.exp(-(w @ np.r_[v, motion * 1.5] + b))))


class Looker:
    """A camera's share of the SceneAI: a few looks per picture, each cut-out embedded once for all rules."""

    PER_FRAME = 3
    AGAIN_AFTER = 0.5

    def __init__(self, ai: SceneAI):
        self.ai = ai
        self.frame, self.now, self.left = None, 0.0, 0
        self.fresh: dict = {}
        self.last: dict = {}

    def begin(self, frame: np.ndarray, now: float):
        self.frame, self.now, self.left, self.fresh = frame, now, self.PER_FRAME, {}
        self.last = {k: t for k, t in self.last.items() if now - t < 60}

    def waiting(self, key, part: str) -> float:
        return self.now - self.last.get((key, part), -1e9)

    def look(self, key, box, part: str = "full") -> np.ndarray | None:
        """Numbers for this cut-out, or None when it is not its turn yet."""
        k = (key, part)
        if k in self.fresh:
            return self.fresh[k]
        if self.left <= 0 or self.waiting(key, part) < self.AGAIN_AFTER:
            return None
        img = cut(self.frame, box, part)
        if img is None:
            return None
        self.left -= 1
        self.last[k] = self.now
        self.fresh[k] = self.ai.embed(img)
        return self.fresh[k]

    def ask(self, check: str, key, box, part: str = "full") -> float | None:
        v = self.look(key, box, part)
        return None if v is None else self.ai.answer(check, v)


def closest_pair(boxes: list) -> tuple | None:
    """The frame around the two nearest people if they are within reach of each other."""
    best = None
    for i, a in enumerate(boxes):
        for b in boxes[i + 1 :]:
            ha, hb = a[3] - a[1], b[3] - b[1]
            tall = max(ha, hb)
            if min(ha, hb) / tall < 0.45:
                continue
            gap = max(0, max(a[0], b[0]) - min(a[2], b[2])) + max(0, max(a[1], b[1]) - min(a[3], b[3]))
            if gap / tall < 0.6 and (best is None or gap / tall < best[0]):
                best = gap / tall, (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))
    return best[1] if best else None


def motion_grey(frame: np.ndarray) -> np.ndarray:
    small = cv2.resize(frame, (320, 240), interpolation=cv2.INTER_AREA)
    return cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), (5, 5), 0)


def motion_share(before: np.ndarray, after: np.ndarray, box) -> tuple[float, float]:
    """Share of changed pixels inside and outside a box."""
    moved = cv2.absdiff(before, after) > 18
    mask = np.zeros(moved.shape, bool)
    mask[int(box[1] * 240) : int(box[3] * 240) + 1, int(box[0] * 320) : int(box[2] * 320) + 1] = True
    return float(moved[mask].mean()), float(moved[~mask].mean()) if (~mask).any() else 0.0
