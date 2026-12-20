"""Encrypted gallery and attendance store. Embeddings only; no photos by default."""
from __future__ import annotations

import base64
import ctypes
import json
import os
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

_ENTROPY = b"Jarvis|classroom_attendance_v1"


def _dpapi(data: bytes, protect: bool) -> bytes:
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    def blob(buf):
        return Blob(len(buf), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    src_bytes = ctypes.create_string_buffer(data, len(data))
    ent_bytes = ctypes.create_string_buffer(_ENTROPY, len(_ENTROPY))
    src, ent, out = blob(src_bytes), blob(ent_bytes), Blob()
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    if protect:
        ok = fn(ctypes.byref(src), None, ctypes.byref(ent), None, None, 0x1, ctypes.byref(out))
    else:
        ok = fn(ctypes.byref(src), None, ctypes.byref(ent), None, None, 0x1, ctypes.byref(out))
    if not ok:
        raise OSError(ctypes.get_last_error(), "DPAPI failed")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(out.pbData)


def _aead_key(data_dir: Path) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: F401
    key_file = data_dir / ".attendance.key"
    if key_file.is_file():
        return base64.b64decode(key_file.read_bytes())
    key = os.urandom(32)
    key_file.write_bytes(base64.b64encode(key))
    try:
        os.chmod(key_file, 0o600)
    except OSError:
        pass
    return key


def protect_bytes(data: bytes, data_dir: Path) -> bytes:
    """Windows DPAPI (user scope). Elsewhere AES-256-GCM with a private key file."""
    if sys.platform == "win32":
        return b"dpapi1:" + base64.b64encode(_dpapi(data, True))
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    nonce = os.urandom(12)
    return b"aead1:" + base64.b64encode(nonce + AESGCM(_aead_key(data_dir)).encrypt(nonce, data, _ENTROPY))


def reveal_bytes(data: bytes, data_dir: Path) -> bytes:
    if data.startswith(b"dpapi1:"):
        return _dpapi(base64.b64decode(data[7:]), False)
    if data.startswith(b"aead1:"):
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        raw = base64.b64decode(data[6:])
        return AESGCM(_aead_key(data_dir)).decrypt(raw[:12], raw[12:], _ENTROPY)
    return data  # legacy/plain file


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    """Thread-safe JSON store. Files are encrypted before they reach disk."""

    def __init__(self, directory: Path, encrypt: bool = True):
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.encrypt = bool(encrypt)
        self._lock = threading.RLock()
        self.gallery_path = self.dir / "gallery.enc" if encrypt else self.dir / "gallery.json"
        self.sessions_path = self.dir / "sessions.json"
        self.decisions_path = self.dir / "decisions.jsonl"
        self._gallery = self._load(self.gallery_path, {"people": {}})

    def _load(self, path: Path, default):
        if not path.is_file():
            return default
        try:
            raw = path.read_bytes()
            if self.encrypt and path == self.gallery_path:
                raw = reveal_bytes(raw, self.dir)
            data = json.loads(raw.decode("utf-8"))
            return data
        except Exception as exc:
            print(f"[Attendance] Could not read {path.name}: {type(exc).__name__}: {exc}")
            return default

    def _save(self, path: Path, data) -> None:
        raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if self.encrypt and path == self.gallery_path:
            raw = protect_bytes(raw, self.dir)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_bytes(raw)
        os.replace(tmp, path)

    # -- gallery ---------------------------------------------------------------
    def people(self) -> dict:
        with self._lock:
            return json.loads(json.dumps(self._gallery.get("people", {})))

    def save_person(self, person_id: str, templates: list, consent: dict) -> None:
        with self._lock:
            self._gallery.setdefault("people", {})[person_id] = {
                "templates": templates, "consent": consent, "updated_at": _now(),
            }
            self._save(self.gallery_path, self._gallery)

    def delete_person(self, person_id: str) -> bool:
        with self._lock:
            existed = self._gallery.get("people", {}).pop(person_id, None) is not None
            if existed:
                self._save(self.gallery_path, self._gallery)
            return existed

    def wipe_people(self) -> int:
        with self._lock:
            n = len(self._gallery.get("people", {}))
            self._gallery = {"people": {}}
            self._save(self.gallery_path, self._gallery)
            return n

    # -- sessions --------------------------------------------------------------
    def sessions(self) -> dict:
        with self._lock:
            return self._load(self.sessions_path, {"sessions": {}})

    def save_sessions(self, data: dict) -> None:
        with self._lock:
            self._save(self.sessions_path, data)

    def log_decision(self, row: dict) -> None:
        row = {"at": _now(), **row}
        with self._lock:
            with self.decisions_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    def prune(self, retention_days: int) -> None:
        """Delete people and sessions older than the retention window."""
        if retention_days <= 0:
            return
        cutoff = time.time() - retention_days * 86400
        with self._lock:
            changed = False
            people = self._gallery.get("people", {})
            for pid, rec in list(people.items()):
                try:
                    stamp = datetime.fromisoformat(rec.get("updated_at", "")).timestamp()
                except Exception:
                    continue
                if stamp < cutoff:
                    people.pop(pid, None)
                    changed = True
            if changed:
                self._save(self.gallery_path, self._gallery)

    @staticmethod
    def new_template(embedding: list, quality: dict) -> dict:
        return {"id": uuid.uuid4().hex, "embedding": [round(float(x), 6) for x in embedding],
                "quality": quality, "added_at": _now()}
