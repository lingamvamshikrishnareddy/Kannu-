"""YOLOX object detection on ONNX Runtime."""

import os
import threading
import time
from dataclasses import dataclass

import cv2
import numpy as np

COCO = (
    "person,bicycle,car,motorcycle,airplane,bus,train,truck,boat,traffic light,fire hydrant,stop sign,parking meter,"
    "bench,bird,cat,dog,horse,sheep,cow,elephant,bear,zebra,giraffe,backpack,umbrella,handbag,tie,suitcase,frisbee,"
    "skis,snowboard,sports ball,kite,baseball bat,baseball glove,skateboard,surfboard,tennis racket,bottle,wine glass,"
    "cup,fork,knife,spoon,bowl,banana,apple,sandwich,orange,broccoli,carrot,hot dog,pizza,donut,cake,chair,couch,"
    "potted plant,bed,dining table,toilet,tv,laptop,mouse,remote,keyboard,cell phone,microwave,oven,toaster,sink,"
    "refrigerator,book,clock,vase,scissors,teddy bear,hair drier,toothbrush"
).split(",")


@dataclass
class Detection:
    label: str
    score: float
    box: tuple[float, float, float, float]  # x1, y1, x2, y2 as fractions of the picture


class Detector:
    """One model shared by every camera. Frames are handled one at a time, using all CPU cores."""

    def __init__(self, path: str, floor: float = 0.15, names: list[str] = COCO):
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.log_severity_level = 3
        opts.intra_op_num_threads = int(os.environ.get("PEHRIO_THREADS", 0)) or max(1, os.cpu_count() or 1)
        want = ["CUDAExecutionProvider", "DmlExecutionProvider", "OpenVINOExecutionProvider", "CPUExecutionProvider"]
        self.session = ort.InferenceSession(
            path, opts, providers=[p for p in want if p in ort.get_available_providers()]
        )
        inp = self.session.get_inputs()[0]
        self.names = names
        self.name, self.size, self.floor = inp.name, int(inp.shape[2]), floor
        self.lock = threading.Lock()
        self.ms = 0.0
        grids, strides = [], []
        for s in (8, 16, 32):
            n = self.size // s
            xv, yv = np.meshgrid(np.arange(n), np.arange(n))
            grids.append(np.stack((xv, yv), 2).reshape(-1, 2))
            strides.append(np.full((n * n, 1), s))
        self.grid, self.stride = np.concatenate(grids).astype(np.float32), np.concatenate(strides).astype(np.float32)

    def __call__(self, frame: np.ndarray) -> list[Detection]:
        h, w = frame.shape[:2]
        k = min(self.size / h, self.size / w)
        nw, nh = round(w * k), round(h * k)
        canvas = np.full((self.size, self.size, 3), 114, np.uint8)
        canvas[:nh, :nw] = cv2.resize(frame, (nw, nh), interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_LINEAR)
        blob = canvas.transpose(2, 0, 1)[None].astype(np.float32)
        with self.lock:
            t = time.perf_counter()
            out = self.session.run(None, {self.name: blob})[0][0]
            took = (time.perf_counter() - t) * 1000
            self.ms = took if not self.ms else self.ms * 0.9 + took * 0.1
        if out.shape[1] != 5 + len(self.names):
            raise ValueError(f"The model knows {out.shape[1] - 5} things but the list has {len(self.names)} names")
        scores = out[:, 4:5] * out[:, 5:]
        cls = scores.argmax(1)
        conf = scores[np.arange(len(cls)), cls]
        keep = conf > self.floor
        if not keep.any():
            return []
        out, cls, conf = out[keep], cls[keep], conf[keep]
        centre = (out[:, :2] + self.grid[keep]) * self.stride[keep]
        wh = np.exp(out[:, 2:4]) * self.stride[keep]
        tl = centre - wh / 2
        boxes = np.concatenate((tl, wh), 1)
        picked = cv2.dnn.NMSBoxesBatched(boxes.tolist(), conf.tolist(), cls.tolist(), self.floor, 0.5)
        result = []
        for i in np.array(picked).reshape(-1):
            x, y, bw, bh = boxes[i]
            box = tuple(float(np.clip(v, 0, 1)) for v in (x / nw, y / nh, (x + bw) / nw, (y + bh) / nh))
            if box[2] - box[0] > 0.004 and box[3] - box[1] > 0.004:
                result.append(Detection(self.names[cls[i]], float(conf[i]), box))
        return result
