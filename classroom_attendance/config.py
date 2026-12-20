"""YAML configuration with deep merge. PyYAML is loaded only when this module is used."""
from __future__ import annotations

import copy
from pathlib import Path

DEFAULTS = {
    "camera": {"source": "core", "index": 0, "rtsp_url": "", "width": 1920, "height": 1080,
               "fps": 30, "fourcc": "MJPG", "separate_from_webcam": True},
    "models": {"detector": "yunet", "recognizer": "sface", "yunet": "", "sface": "",
               "scrfd": "", "arcface": "", "providers": ["CPUExecutionProvider"]},
    "pipeline": {"detect_score": 0.6, "tile_score": 0.45, "tile_grid": [2, 2],
                 "tile_overlap": 0.2, "tile_every": 2, "min_face_px": 48,
                 "min_blur": 25.0, "max_pose_deg": 35.0, "best_crops": 3,
                 "reverify_seconds": 8.0, "vote_k": 4, "vote_m": 6,
                 "match_threshold": 0.50, "match_margin": 0.08,
                 "quality_mode": "balanced", "max_tracks": 80,
                 "liveness": False, "liveness_model": "", "liveness_threshold": 0.5},
    "enrollment": {"min_images": 5, "max_images": 10, "consent_required": True,
                   "duplicate_threshold": 0.50},
    "attendance": {"session_minutes": 60, "late_after_minutes": 5, "confirmations": 3,
                   "present_window_minutes": 10, "retention_days": 365},
    "storage": {"data_dir": "memory/attendance", "encrypt_at_rest": True,
                "persist_enrolled_frames": False},
    "ui": {"show_recognition_indicator": True},
}


def _merge(base: dict, extra: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (extra or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def load_config(path: str | Path | None = None) -> dict:
    """Read YAML and merge it over defaults. A missing file gives the defaults."""
    try:
        import yaml
    except ImportError as exc:
        raise RuntimeError("PyYAML is not installed. Run: pip install pyyaml") from exc
    here = Path(__file__).resolve().parent
    root = here.parent
    cfg_path = Path(path) if path else here / "config.yaml"
    data = {}
    if cfg_path.is_file():
        data = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"Config must be a mapping: {cfg_path}")
    cfg = _merge(DEFAULTS, data)
    cfg["_root"] = str(root)
    cfg["_path"] = str(cfg_path)
    return cfg


def resolve_path(cfg: dict, value: str) -> Path:
    p = Path(value)
    return p if p.is_absolute() else Path(cfg.get("_root") or ".") / p


def data_dir(cfg: dict) -> Path:
    p = resolve_path(cfg, cfg["storage"]["data_dir"])
    p.mkdir(parents=True, exist_ok=True)
    return p
