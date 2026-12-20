"""Five-point similarity alignment to the ArcFace/SFace 112x112 template."""
from __future__ import annotations

ARC_TEMPLATE = (
    (38.2946, 51.6963), (73.5318, 51.5014), (56.0252, 71.7366),
    (41.5493, 92.3655), (70.7299, 92.2041),
)


def _umeyama(src, dst):
    """Least-squares similarity transform (rotation, uniform scale, translation)."""
    import numpy as np
    src = np.asarray(src, dtype=np.float64)
    dst = np.asarray(dst, dtype=np.float64)
    src_mean, dst_mean = src.mean(0), dst.mean(0)
    src_c, dst_c = src - src_mean, dst - dst_mean
    cov = dst_c.T @ src_c / len(src)
    u, s, vt = np.linalg.svd(cov)
    d = np.ones(2)
    if np.linalg.det(u) * np.linalg.det(vt) < 0:
        d[1] = -1
    r = u @ np.diag(d) @ vt
    var = (src_c ** 2).sum() / len(src)
    scale = float((s * d).sum() / max(var, 1e-12))
    t = dst_mean - scale * (r @ src_mean)
    m = np.zeros((2, 3), dtype=np.float64)
    m[:, :2] = scale * r
    m[:, 2] = t
    return m


def align_face(image, landmarks, size: int = 112):
    """Warp a BGR image so the five landmarks match the canonical template."""
    import cv2
    import numpy as np
    lm = np.asarray(landmarks, dtype=np.float32).reshape(5, 2)
    dst = np.asarray(ARC_TEMPLATE, dtype=np.float32) * (float(size) / 112.0)
    m = _umeyama(lm, dst).astype(np.float32)
    return cv2.warpAffine(image, m, (size, size), flags=cv2.INTER_LINEAR,
                          borderMode=cv2.BORDER_CONSTANT, borderValue=0)
