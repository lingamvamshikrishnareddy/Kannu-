"""Rebuilds the scene model and assets/checks.npz. Not needed to run the connector.

pip install torch open_clip_torch onnx onnxruntime
python tools/build_models.py CHECKPOINT OUTPUT_DIR [FIGHT_HEAD.npz]

CHECKPOINT is vit_b_32-laion2b_e16-af8dbd0c.pth from the OpenCLIP v0.2-weights release (MIT). FIGHT_HEAD comes from
tools/train_fight.py; without it the current one is kept.
"""

import collections
import hashlib
import pickle
import sys
import types
from pathlib import Path

import numpy as np
import open_clip
import torch
from onnxruntime.quantization import QuantType, quantize_dynamic

ASSETS = Path(__file__).resolve().parents[1] / "pehrio_agent/assets/checks.npz"
CHECKS = {  # name: (what we look for, what else it could be)
    "gun": (
        ["a person pointing a handgun", "a person holding a gun", "a person holding a rifle"],
        ["a person", "a person walking", "a person holding a phone", "a person carrying a bag",
         "a person standing with empty hands", "a person holding a tool", "a person holding an umbrella"],
    ),
    "helmet": (
        ["a head wearing a hard hat", "a worker in a yellow safety helmet", "a construction helmet"],
        ["a bare head with hair", "a person wearing a cap", "a woman with long hair", "the back of a head",
         "a person wearing a hat"],
    ),
    "vest": (
        ["a person wearing a high visibility safety vest", "an orange reflective vest",
         "a yellow reflective safety vest"],
        ["a person wearing a jacket", "a person wearing a shirt", "a person in dark clothes",
         "a person wearing a coat"],
    ),
    "goggles": (
        ["a face wearing safety goggles", "a worker wearing protective eyewear"],
        ["a face without glasses", "a bare face", "the back of a head"],
    ),
    "lying": (
        ["a person lying on the floor", "a person who has fallen down", "a person collapsed on the ground"],
        ["a person standing", "a person walking", "a person sitting on a chair", "a person bending down"],
    ),
    "smoking": (
        ["a person smoking a cigarette"],
        ["a person", "a person using a phone", "a person drinking", "a person standing"],
    ),
    "concealment": (
        ["a shoplifter hiding an item under their jacket", "a person secretly putting goods into their bag"],
        ["a person shopping", "a person looking at a shelf", "a person walking", "a person standing",
         "a person holding a phone", "a person holding a product"],
    ),
    "smoke": (
        ["thick smoke filling a room", "smoke rising from a fire", "a building with smoke coming out"],
        ["a clear photo of a room", "an empty parking lot", "people walking", "a warehouse", "a street", "a shop"],
    ),
}  # fmt: skip


class TensorsOnly(pickle.Unpickler):
    """The checkpoint is an old-style pickle. This reads its numbers and refuses to run any code from it."""

    ALLOWED = {("collections", "OrderedDict"), ("torch._utils", "_rebuild_tensor_v2"),
               ("torch._utils", "_rebuild_parameter"), ("torch", "FloatStorage"), ("torch", "HalfStorage"),
               ("torch", "LongStorage")}  # fmt: skip

    def find_class(self, module, name):
        if (module, name) not in self.ALLOWED:
            raise pickle.UnpicklingError(f"refused {module}.{name}")
        return super().find_class(module, name)


def load(path: str):
    if not hashlib.sha256(Path(path).read_bytes()).hexdigest().startswith("af8dbd0c"):
        sys.exit("This is not the expected checkpoint")
    safe = types.ModuleType("safe")
    safe.Unpickler, safe.UnpicklingError = TensorsOnly, pickle.UnpicklingError
    safe.load = lambda f, **kw: TensorsOnly(f, **kw).load()
    state = torch.load(path, map_location="cpu", weights_only=False, pickle_module=safe)
    state = state.get("state_dict", state)
    model, _, _ = open_clip.create_model_and_transforms("ViT-B-32")
    model.load_state_dict(collections.OrderedDict((k.removeprefix("module."), v) for k, v in state.items()))
    return model.eval()


class Visual(torch.nn.Module):
    def __init__(self, model):
        super().__init__()
        self.model = model

    def forward(self, images):
        v = self.model.encode_image(images)
        return v / v.norm(dim=-1, keepdim=True)


def main(checkpoint: str, out: str, head: str | None = None):
    model, out = load(checkpoint), Path(out)
    full = out / "scene_full.onnx"
    torch.onnx.export(Visual(model), torch.zeros(2, 3, 224, 224), str(full), input_names=["images"],
                      output_names=["embedding"], dynamic_axes={"images": {0: "n"}, "embedding": {0: "n"}},
                      opset_version=17, dynamo=False)  # fmt: skip
    quantize_dynamic(full, out / "scene.onnx", weight_type=QuantType.QUInt8, op_types_to_quantize=["MatMul", "Gemm"],
                     per_channel=True, reduce_range=True)  # fmt: skip
    full.unlink()
    tokenize, data = open_clip.get_tokenizer("ViT-B-32"), {}
    for name, (pos, neg) in CHECKS.items():
        with torch.no_grad():
            t = model.encode_text(tokenize(pos + neg))
        data[f"text_{name}"] = (t / t.norm(dim=-1, keepdim=True)).numpy().astype(np.float32)
        data[f"n_{name}"] = len(pos)
    source = np.load(head or ASSETS)
    data |= {"fight_w": source["fight_w"], "fight_b": source["fight_b"]}
    ASSETS.parent.mkdir(exist_ok=True)
    np.savez_compressed(ASSETS, **data)
    print("scene.onnx", hashlib.sha256((out / "scene.onnx").read_bytes()).hexdigest())


if __name__ == "__main__":
    main(*sys.argv[1:])
