"""Face detectors. Heavy packages are imported inside the classes."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Detection:
    bbox: tuple[float, float, float, float]
    landmarks: object
    score: float


class YuNetDetector:
    """OpenCV YuNet. Reads the full frame at its native size."""
    name = "yunet"

    def __init__(self, model_path: str, score_threshold: float = 0.6, providers=None):
        import cv2
        self._cv2 = cv2
        self._net = cv2.FaceDetectorYN_create(str(model_path), "", (320, 320),
                                             float(score_threshold), 0.3, 5000)
        self.score_threshold = float(score_threshold)

    def detect(self, image, score_threshold: float | None = None) -> list[Detection]:
        import numpy as np
        h, w = image.shape[:2]
        self._net.setInputSize((w, h))
        threshold = self.score_threshold if score_threshold is None else float(score_threshold)
        self._net.setScoreThreshold(threshold)
        _ok, faces = self._net.detect(image)
        if faces is None:
            return []
        out = []
        for row in np.asarray(faces).reshape(-1, 15):
            x, y, fw, fh = [float(v) for v in row[:4]]
            if fw <= 1 or fh <= 1:
                continue
            x1, y1 = max(0.0, x), max(0.0, y)
            x2, y2 = min(float(w), x + fw), min(float(h), y + fh)
            if x2 - x1 < 2 or y2 - y1 < 2:
                continue
            out.append(Detection((x1, y1, x2, y2), row[4:14].reshape(5, 2).astype("float32").copy(),
                                 float(row[14])))
        return out

    def close(self) -> None:
        self._net = None


class SCRFDDetector:
    """InsightFace SCRFD ONNX (score/bbox/kps outputs), decoded here with numpy."""
    name = "scrfd"

    def __init__(self, model_path: str, score_threshold: float = 0.6, providers=None,
                 input_size: int = 640):
        import onnxruntime as ort
        self._ort = ort
        self.score_threshold = float(score_threshold)
        self.input_size = int(input_size)
        self._session = ort.InferenceSession(str(model_path), providers=list(providers or ["CPUExecutionProvider"]))
        self._input_name = self._session.get_inputs()[0].name
        self._outputs = [o.name for o in self._session.get_outputs()]
        self.providers = self._session.get_providers()

    def _anchors(self, height: int, width: int, stride: int, num_anchors: int = 2):
        import numpy as np
        rows, cols = height // stride, width // stride
        ys, xs = np.mgrid[:rows, :cols]
        centers = np.stack((xs, ys), axis=-1).astype(np.float32) * stride
        centers = centers.reshape(-1, 2)
        return np.repeat(centers, num_anchors, axis=0)

    def detect(self, image, score_threshold: float | None = None) -> list[Detection]:
        import numpy as np
        h, w = image.shape[:2]
        size = self.input_size
        scale = min(size / w, size / h)
        nw, nh = int(round(w * scale)), int(round(h * scale))
        resized = self._cv2_resize(image, nw, nh)
        canvas = np.zeros((size, size, 3), dtype=image.dtype)
        canvas[:nh, :nw] = resized
        blob = np.ascontiguousarray(canvas[:, :, ::-1].transpose(2, 0, 1)).astype(np.float32)
        # SCRFD in InsightFace uses (x - 127.5) / 128.0
        blob = (blob - 127.5) / 128.0
        blob = blob[None, ...]
        outs = self._session.run(self._outputs, {self._input_name: blob})
        threshold = self.score_threshold if score_threshold is None else float(score_threshold)
        fmc = 3 if len(outs) == 9 else 1
        strides = (8, 16, 32)
        all_boxes, all_scores, all_kps = [], [], []
        for idx, stride in enumerate(strides):
            scores = outs[idx].reshape(-1)
            bbox_preds = outs[idx + fmc].reshape(-1, 4) * stride
            kps_preds = outs[idx + fmc * 2].reshape(-1, 10) * stride
            anchors = self._anchors(size, size, stride)
            n = min(len(scores), len(anchors))
            scores, bbox_preds, kps_preds, anchors = scores[:n], bbox_preds[:n], kps_preds[:n], anchors[:n]
            keep = np.where(scores >= threshold)[0]
            if len(keep) == 0:
                continue
            a = anchors[keep]
            d = bbox_preds[keep]
            boxes = np.stack((a[:, 0] - d[:, 0], a[:, 1] - d[:, 1],
                              a[:, 0] + d[:, 2], a[:, 1] + d[:, 3]), axis=-1) / scale
            kp = kps_preds[keep].reshape(-1, 5, 2)
            kp = (kp + a[:, None, :]) / scale
            all_boxes.append(boxes)
            all_scores.append(scores[keep])
            all_kps.append(kp)
        if not all_boxes:
            return []
        boxes = np.concatenate(all_boxes)
        scores = np.concatenate(all_scores)
        kps = np.concatenate(all_kps)
        boxes[:, [0, 2]] = boxes[:, [0, 2]].clip(0, w)
        boxes[:, [1, 3]] = boxes[:, [1, 3]].clip(0, h)
        order = scores.argsort()[::-1]
        kept = []
        while len(order):
            i = int(order[0])
            kept.append(i)
            if len(order) == 1:
                break
            rest = order[1:]
            xx1 = np.maximum(boxes[i, 0], boxes[rest, 0])
            yy1 = np.maximum(boxes[i, 1], boxes[rest, 1])
            xx2 = np.minimum(boxes[i, 2], boxes[rest, 2])
            yy2 = np.minimum(boxes[i, 3], boxes[rest, 3])
            inter = np.maximum(0, xx2 - xx1) * np.maximum(0, yy2 - yy1)
            area_i = (boxes[i, 2] - boxes[i, 0]) * (boxes[i, 3] - boxes[i, 1])
            area_r = (boxes[rest, 2] - boxes[rest, 0]) * (boxes[rest, 3] - boxes[rest, 1])
            ov = inter / np.maximum(area_i + area_r - inter, 1e-9)
            order = rest[ov < 0.4]
        return [Detection(tuple(float(v) for v in boxes[i]), kps[i].astype("float32"), float(scores[i]))
                for i in kept]

    @staticmethod
    def _cv2_resize(image, w, h):
        import cv2
        return cv2.resize(image, (w, h), interpolation=cv2.INTER_LINEAR)

    def close(self) -> None:
        self._session = None


def make_detector(cfg: dict):
    models = cfg["models"]
    root = cfg.get("_root") or "."
    from pathlib import Path
    kind = str(models.get("detector", "yunet")).lower()
    providers = models.get("providers") or ["CPUExecutionProvider"]
    threshold = float(cfg["pipeline"].get("detect_score", 0.6))
    if kind == "scrfd":
        path = Path(models["scrfd"])
        path = path if path.is_absolute() else Path(root) / path
        if not path.is_file():
            raise RuntimeError(f"SCRFD model not found: {path}")
        return SCRFDDetector(str(path), threshold, providers)
    path = Path(models.get("yunet", ""))
    path = path if path.is_absolute() else Path(root) / path
    if not path.is_file():
        raise RuntimeError(f"YuNet model not found: {path}")
    return YuNetDetector(str(path), threshold, providers)


def merge_detections(primary: list, extra: list, iou_threshold: float = 0.4) -> list:
    """NMS merge of full-frame and tile detections."""
    from classroom_attendance.tracker import iou
    out = list(primary)
    for det in sorted(extra, key=lambda d: d.score, reverse=True):
        if all(iou(det.bbox, kept.bbox) < iou_threshold for kept in out):
            out.append(det)
    return out
