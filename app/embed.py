"""向量化层：DINOv2-small ONNX 推理。"""
import numpy as np
import onnxruntime as ort
from PIL import Image

from . import config

_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)


class Embedder:
    def __init__(self, threads: int = None, model_path=None):
        so = ort.SessionOptions()
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        if threads:
            so.intra_op_num_threads = threads
        self.sess = ort.InferenceSession(
            str(model_path or config.MODEL_PATH),
            sess_options=so,
            providers=["CPUExecutionProvider"],
        )
        self.input_name = self.sess.get_inputs()[0].name
        self.dim = self.sess.get_outputs()[0].shape[-1]

    @staticmethod
    def preprocess(img: Image.Image) -> np.ndarray:
        if img.mode != "RGB":
            img = img.convert("RGB")
        w, h = img.size
        s = config.SHORT_EDGE / min(w, h)
        if s != 1.0:
            img = img.resize((max(1, round(w * s)), max(1, round(h * s))), Image.BICUBIC)
        w, h = img.size
        c = config.CROP
        left, top = (w - c) // 2, (h - c) // 2
        img = img.crop((left, top, left + c, top + c))
        a = np.asarray(img, dtype=np.float32) / 255.0
        a = (a - _MEAN) / _STD
        return a.transpose(2, 0, 1)

    @staticmethod
    def preprocess_u8(img: Image.Image) -> np.ndarray:
        """返回 224×224×3 uint8，便于跨进程传输。"""
        if img.mode != "RGB":
            img = img.convert("RGB")
        w, h = img.size
        s = config.SHORT_EDGE / min(w, h)
        if abs(s - 1.0) > 1e-3:
            img = img.resize((max(1, round(w * s)), max(1, round(h * s))), Image.BICUBIC)
        w, h = img.size
        c = config.CROP
        left, top = (w - c) // 2, (h - c) // 2
        img = img.crop((left, top, left + c, top + c))
        return np.asarray(img, dtype=np.uint8)

    def encode_u8(self, arrs) -> np.ndarray:
        if not arrs:
            return np.zeros((0, self.dim), dtype=np.float32)
        batch = (np.stack(arrs).astype(np.float32) / 255.0 - _MEAN) / _STD
        batch = batch.transpose(0, 3, 1, 2)
        out = self.sess.run(None, {self.input_name: np.ascontiguousarray(batch)})[0]
        v = out[:, 0, :]
        v = v / (np.linalg.norm(v, axis=1, keepdims=True) + 1e-9)
        return v.astype(np.float32)

    def encode(self, imgs) -> np.ndarray:
        if not imgs:
            return np.zeros((0, self.dim), dtype=np.float32)
        batch = np.stack([self.preprocess(im) for im in imgs]).astype(np.float32)
        out = self.sess.run(None, {self.input_name: batch})[0]
        v = out[:, 0, :]                      # CLS token
        v = v / (np.linalg.norm(v, axis=1, keepdims=True) + 1e-9)
        return v.astype(np.float32)
