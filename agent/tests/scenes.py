"""Drawn test pictures. Real recordings were used for tuning; these keep the tests small and free of anyone's face."""

import cv2
import numpy as np

from pehrio_agent.detector import Detection
from pehrio_agent.tracker import Tracker


def room(seed=3, size=(480, 640)):
    rng = np.random.default_rng(seed)
    img = np.full((*size, 3), (150, 160, 165), np.uint8)
    for _ in range(14):
        x, y = int(rng.integers(0, 560)), int(rng.integers(0, 400))
        w, h = int(rng.integers(30, 120)), int(rng.integers(20, 100))
        cv2.rectangle(img, (x, y), (x + w, y + h), tuple(int(c) for c in rng.integers(20, 200, 3)), -1)
    return img


def noisy(img, rng, level=3):
    return np.clip(img.astype(np.int16) + rng.normal(0, level, img.shape), 0, 255).astype(np.uint8)


def flames(n, fps, h=120, w=70, at=(320, 380), seed=1):
    """Rising noise shaped into a tongue and coloured from dark red to yellow-white."""
    rng = np.random.default_rng(seed)
    tex = cv2.GaussianBlur(rng.random((2000, w)).astype(np.float32), (0, 0), 6)
    tex = (tex - tex.min()) / (tex.max() - tex.min())
    yy, xx = np.linspace(1, 0, h)[:, None], np.linspace(-1, 1, w)[None]
    for i in range(n):
        off = int(i * 200 / fps) % 1700
        sway = 0.25 * np.sin(i / fps * 7 + yy * 4) * yy
        shape = 1.5 * (1 - np.abs(xx - sway) / (1.05 - 0.8 * yy)) * (1.15 - yy)
        heat = np.clip(shape + 0.9 * (tex[off : off + h] - 0.5), 0, 1)
        colour = np.stack([(heat - 0.75) * 800, (heat - 0.25) * 433, heat * 663], 2).clip(0, 255)
        frame, y, x = room(), at[1] - h, at[0] - w // 2
        a = np.clip(heat * 2.5, 0, 1)[..., None]
        frame[y : y + h, x : x + w] = (frame[y : y + h, x : x + w] * (1 - a) + colour * a).astype(np.uint8)
        yield noisy(frame, rng)


def person(x, foot=0.8, h=0.3, w=0.1, label="person", score=0.9):
    return Detection(label, score, (x - w / 2, foot - h, x + w / 2, foot))


class Stage:
    """Feeds detections to one rule through the real tracker, five looks a second."""

    def __init__(self, rule, frame=None):
        self.rule, self.tracker, self.now = rule, Tracker(), 100.0
        self.frame = frame if frame is not None else room()
        self.found = []

    def play(self, seconds, detections, clock=None, frame=None):
        from datetime import datetime

        from pehrio_agent.rules import Scene

        steps = round(seconds * 5)
        for i in range(steps):
            self.now += 0.2
            d = detections(i / max(1, steps - 1)) if callable(detections) else detections
            tracks = self.tracker.update(d, self.now)
            people = [t.box for t in tracks if t.label == "person"]
            scene = Scene(self.now, self.frame if frame is None else frame, tracks, people_boxes=people)
            f = self.rule.step(scene, clock or datetime(2026, 1, 5, 12, 0))
            if f:
                self.found.append((round(self.now - 100, 1), f))
        return self.found
