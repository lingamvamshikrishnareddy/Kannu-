"""Trains and tests the fight check on the MIT-licensed "fight-detection-surv-dataset" by Ş. Aktı et al.

pip install scikit-learn, then: python tools/train_fight.py DATASET_DIR SCENE_ONNX YOLOX_ONNX OUTPUT.npz

Clips next to each other in the set can come from the same recording, so the five test folds are blocks of
neighbours. Otherwise the test would partly see what the training saw, and look better than it is.
"""

import sys
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score

from pehrio_agent.detector import Detector
from pehrio_agent.scene_ai import closest_pair, cut, motion_grey, motion_share, square

WINDOW = 4  # looks, about a third of a second apart
WHOLE = (0.0, 0.0, 1.0, 1.0)


def looks(path: Path, session, detector) -> list:
    cap = cv2.VideoCapture(str(path))
    fps = cap.get(cv2.CAP_PROP_FPS) or 25
    step, gap = max(1, round(fps / 3)), max(1, round(fps / 6))
    recent, out, i = [], [], 0
    while (got := cap.read())[0]:
        i += 1
        recent = (recent + [motion_grey(got[1])])[-gap - 1 :]
        if i % step or len(recent) <= gap:
            continue
        people = [d.box for d in detector(got[1]) if d.label == "person" and d.score > 0.3]
        pair = closest_pair(people)
        box = pair or WHOLE
        v = session.run(None, {"images": square(cut(got[1], box, "full" if pair else "view"))[None]})[0][0]
        out.append((v, *motion_share(recent[0], recent[-1], box), float(pair is not None)))
    return out


def windows(seen: list) -> list:
    out = []
    for i in range(max(1, len(seen) - WINDOW + 1)):
        w = seen[i : i + WINDOW]
        if w:
            m = np.array([x[1:3] for x in w])
            motion = np.r_[m.mean(0), m[:, 0].max(), np.mean([x[3] for x in w])]
            out.append(np.r_[np.mean([x[0] for x in w], 0), motion * 1.5])
    return out


def fit(x, y):
    return LogisticRegression(max_iter=3000, class_weight="balanced").fit(x, y)


def main(folder: str, scene: str, yolox: str, out: str):
    session, detector = ort.InferenceSession(scene), Detector(yolox)
    clips, truth, fold = [], [], []
    for label, name in ((1, "fight"), (0, "noFight")):
        files = sorted(Path(folder, name).iterdir())
        for i, f in enumerate(files):
            clips.append(windows(looks(f, session, detector)))
            truth.append(label)
            fold.append(i * 5 // len(files))
    truth, fold, score = np.array(truth), np.array(fold), np.zeros(len(clips))
    for k in range(5):
        train = [i for i in range(len(clips)) if fold[i] != k]
        model = fit([w for i in train for w in clips[i]], [truth[i] for i in train for _ in clips[i]])
        for i in np.flatnonzero(fold == k):
            score[i] = np.median(model.predict_proba(clips[i])[:, 1]) if clips[i] else 0
    print("AUC on unseen clips", round(roc_auc_score(truth, score), 3))
    for t in (0.5, 0.6, 0.65, 0.7, 0.8):
        found, wrong = (score[truth == 1] > t).mean(), (score[truth == 0] > t).mean()
        print(f"above {t}: fights found {found:.0%}, others flagged {wrong:.0%}")
    final = fit([w for c in clips for w in c], [t for t, c in zip(truth, clips, strict=True) for _ in c])
    np.savez(out, fight_w=final.coef_[0].astype(np.float32), fight_b=np.float32(final.intercept_[0]))


if __name__ == "__main__":
    main(*sys.argv[1:])
