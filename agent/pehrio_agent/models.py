"""AI models: fetched once from their official releases and checked against a known SHA-256."""

import hashlib
import logging
import os
import shutil
from pathlib import Path

import httpx

from .state import state_dir

log = logging.getLogger("pehrio.models")

ZOO = "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models"
YOLOX = "https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0"
OWN = os.environ.get(
    "PEHRIO_MODEL_URL", "https://github.com/lingamvamshikrishnareddy/Kannu-/releases/download/models-v1"
)
MODELS = {
    # Object detection. YOLOX, Apache-2.0.
    "yolox_tiny": (f"{YOLOX}/yolox_tiny.onnx", "427cc366d34e27ff7a03e2899b5e3671425c262ea2291f88bb942bc1cc70b0f7"),
    "yolox_s": (f"{YOLOX}/yolox_s.onnx", "c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063"),
    # Understanding what a cut-out shows. OpenCLIP ViT-B/32 LAION-2B, MIT, compacted by tools/build_models.py.
    "scene": (f"{OWN}/scene.onnx", "1e35ab638c947561ffe7079474974bc58d2d23a52716574e2624bf6a6d11c5c0"),
    # Face detection. YuNet, MIT.
    "yunet": (
        f"{ZOO}/face_detection_yunet/face_detection_yunet_2023mar.onnx",
        "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4",
    ),
    # Face recognition. SFace, Apache-2.0.
    "sface": (
        f"{ZOO}/face_recognition_sface/face_recognition_sface_2021dec.onnx",
        "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79",
    ),
}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def model_path(name: str) -> str:
    """Returns the local file, downloading it the first time."""
    url, digest = MODELS[name]
    folder = Path(os.environ.get("PEHRIO_MODELS") or state_dir() / "models")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.onnx"
    if path.exists():
        if _sha256(path) == digest:
            return str(path)
        log.warning("%s is damaged, downloading it again", path)
    log.info("Downloading %s", url)
    tmp = path.with_suffix(".part")
    with httpx.stream("GET", url, follow_redirects=True, timeout=60) as r:
        r.raise_for_status()
        with tmp.open("wb") as f:
            for chunk in r.iter_bytes(1 << 20):
                f.write(chunk)
    if _sha256(tmp) != digest:
        tmp.unlink()
        raise RuntimeError(f"The download of {name} does not match its checksum")
    shutil.move(tmp, path)
    return str(path)
