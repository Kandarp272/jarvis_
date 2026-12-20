"""Embedding models on ONNX Runtime.

All faces of a frame go through one embed_batch() call. When the model has a
dynamic batch axis, that is one session.run(); models with a fixed batch of 1
(SFace) are looped inside the same call and this is reported as a limitation.
"""
from __future__ import annotations


class _OnnxEmbedder:
    name = "onnx"
    input_size = 112

    def __init__(self, model_path: str, providers=None):
        import onnxruntime as ort
        self._ort = ort
        wanted = list(providers or ["CPUExecutionProvider"])
        available = set(ort.get_available_providers())
        chosen = [p for p in wanted if p in available] or ["CPUExecutionProvider"]
        self._session = ort.InferenceSession(str(model_path), providers=chosen)
        self._input = self._session.get_inputs()[0].name
        self._output = self._session.get_outputs()[0].name
        self.providers = self._session.get_providers()
        inp = self._session.get_inputs()[0].shape
        if len(inp) == 4 and isinstance(inp[2], int) and inp[2] > 0:
            self.input_size = int(inp[2])
        batch_dim = inp[0] if len(inp) == 4 else None
        self.batch_size = int(batch_dim) if isinstance(batch_dim, int) and batch_dim > 0 else None

    def embed_batch(self, aligned_faces: list):
        import numpy as np
        if not aligned_faces:
            return np.zeros((0, 0), dtype=np.float32)
        batch = self._preprocess(aligned_faces)
        if self.batch_size == 1 and len(aligned_faces) > 1:
            parts = [self._session.run([self._output], {self._input: batch[i:i + 1]})[0]
                     for i in range(len(aligned_faces))]
            out = np.concatenate(parts, axis=0)
        else:
            out = self._session.run([self._output], {self._input: batch})[0]
        out = np.asarray(out, dtype=np.float32).reshape(len(aligned_faces), -1)
        norms = np.linalg.norm(out, axis=1, keepdims=True)
        return out / np.maximum(norms, 1e-12)

    def _preprocess(self, faces):
        raise NotImplementedError

    def embed(self, aligned_face):
        return self.embed_batch([aligned_face])[0]

    def close(self) -> None:
        self._session = None


class SFaceEmbedder(_OnnxEmbedder):
    """OpenCV SFace (128-d). Input: aligned BGR 112x112 -> RGB, raw 0..255."""
    name = "sface"

    def _preprocess(self, faces):
        import numpy as np
        return np.stack([f[:, :, ::-1].astype(np.float32) for f in faces], axis=0).transpose(0, 3, 1, 2).copy()


class ArcFaceEmbedder(_OnnxEmbedder):
    """InsightFace ArcFace (512-d). Input: RGB, (x - 127.5) / 127.5."""
    name = "arcface"

    def _preprocess(self, faces):
        import numpy as np
        batch = np.stack([f[:, :, ::-1].astype(np.float32) for f in faces], axis=0).transpose(0, 3, 1, 2)
        return ((batch - 127.5) / 127.5).copy()


def make_recognizer(cfg: dict):
    from pathlib import Path
    models = cfg["models"]
    root = Path(cfg.get("_root") or ".")
    kind = str(models.get("recognizer", "sface")).lower()
    providers = models.get("providers") or ["CPUExecutionProvider"]
    if kind == "arcface":
        p = Path(models["arcface"])
        p = p if p.is_absolute() else root / p
        if not p.is_file():
            raise RuntimeError(f"ArcFace model not found: {p}. Download an InsightFace ArcFace ONNX or run tools/evaluate.py.")
        return ArcFaceEmbedder(str(p), providers)
    p = Path(models.get("sface", ""))
    p = p if p.is_absolute() else root / p
    if not p.is_file():
        raise RuntimeError(f"SFace model not found: {p}")
    return SFaceEmbedder(str(p), providers)
