"""Backup and restore for Veridic 1.0 local memory data."""
from __future__ import annotations

import shutil
import sys
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath

_SKIP_DIRS = {"__pycache__", "backups"}


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


def backup_dir() -> Path:
    d = _base_dir() / "memory" / "backups"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _iter_memory_files(memory_dir: Path):
    if not memory_dir.is_dir():
        return
    for p in sorted(memory_dir.rglob("*")):
        if not p.is_file():
            continue
        if any(part in _SKIP_DIRS for part in p.parts):
            continue
        if p.suffix.lower() in (".tmp", ".lock", ".pyc"):
            continue
        yield p


def create_backup(label: str = "") -> Path:
    base = _base_dir()
    memory = base / "memory"
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    suffix = f"_{label}" if label else ""
    out = backup_dir() / f"veridic_backup_{stamp}{suffix}.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in _iter_memory_files(memory):
            rel = p.relative_to(base).as_posix()
            if rel.startswith("memory/backups/"):
                continue
            z.write(p, rel)
    return out


def list_backups() -> list[Path]:
    d = backup_dir()
    return sorted(d.glob("veridic_backup_*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)


def restore_backup(path: str | Path | None = None) -> dict:
    base = _base_dir().resolve()
    if path:
        p = Path(path).expanduser()
        if not p.is_file():
            raise FileNotFoundError(f"backup not found: {p}")
    else:
        found = list_backups()
        if not found:
            raise FileNotFoundError("no backup found")
        p = found[0]
    safety = None
    try:
        safety = create_backup("before_restore")
    except Exception:
        safety = None
    restored = 0
    with zipfile.ZipFile(p, "r") as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            name = info.filename.replace("\\", "/")
            if name.startswith("/") or ".." in PurePosixPath(name).parts:
                raise ValueError(f"unsafe path in backup: {info.filename}")
            if not name.startswith("memory/"):
                raise ValueError(f"backup contains a file outside memory/: {info.filename}")
            target = (base / name).resolve()
            if not str(target).startswith(str(base) + "\\") and not str(target).startswith(str(base) + "/"):
                raise ValueError(f"unsafe path in backup: {info.filename}")
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info, "r") as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)
            restored += 1
    return {"zip": str(p), "restored_files": restored,
            "safety_backup": str(safety) if safety else ""}
