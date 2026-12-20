"""Offline pack for Veridic 1.0 — Smartboard -> Student App vault.

Bundles rewind JSON + notes + board notices into one small ZIP phones fetch
over LAN via existing dashboard routes (GET /api/files, GET /uploads/{file}).
Text-only by default (<2MB rule, PRD FR-7): audio WAVs are never zipped —
phones stream those separately when on Wi-Fi.

Build output: memory/offline_packs/pack_<slug>_<date>.zip + copy in the
dashboard uploads dir (~/Downloads/VERIDIC Uploads) so /api/files lists it.
`clean` trims packs older than 14 days, keeps text notes indefinitely.
"""
from __future__ import annotations

import json
import re
import shutil
import sys
import time
import zipfile
from pathlib import Path


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


_BASE = _base_dir()
_LECT_DIR = _BASE / "memory" / "lectures"
_CACHE = _BASE / "memory" / "study_cache.json"
_ANNOUNCE = _BASE / "memory" / "classroom_announce.json"
_ASSIGN = _BASE / "memory" / "assignments.json"
_PACK_DIR = _BASE / "memory" / "offline_packs"

_PACK_TTL_S = 14 * 24 * 3600


def _uploads_dir() -> Path:
    for cand in [Path.home() / "Downloads" / "VERIDIC Uploads",
                 Path.home() / "Documents" / "VERIDIC Uploads",
                 _BASE / "uploads"]:
        try:
            cand.mkdir(parents=True, exist_ok=True)
            return cand
        except Exception:
            pass
    d = _BASE / "uploads"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _log(msg: str, player=None) -> None:
    try:
        print(f"[Pack] {msg}")
    except UnicodeEncodeError:
        print(("[Pack] " + msg).encode("ascii", "replace").decode("ascii"))
    if player:
        try:
            player.write_log(f"VERIDIC: {msg}")
        except Exception:
            pass


def _slug(s: str) -> str:
    s = re.sub(r"[^\w\- ]+", "", (s or "").strip().lower()).strip()[:30]
    s = re.sub(r"[\s_]+", "-", s).strip("-")
    return s or "pack"


def _latest_lecture_json() -> Path | None:
    try:
        files = sorted(_LECT_DIR.glob("lecture_*.json"))
        return files[-1] if files else None
    except Exception:
        return None


def _resolve_lecture(raw: str) -> Path | None:
    s = (raw or "").strip()
    if not s or s.lower() in ("last", "latest"):
        return _latest_lecture_json()
    p = Path(s)
    if not p.is_absolute():
        p = _LECT_DIR / p.name
    if p.suffix == "":
        cand = p.with_suffix(".json")
        if cand.is_file():
            return cand
    if p.suffix == ".wav":
        cand = p.with_suffix(".json")
        if cand.is_file():
            return cand
    return p if p.is_file() else None


def _notes_for(topic: str) -> list[tuple[str, str]]:
    """(key, text) cache entries matching topic, newest relevant first."""
    try:
        data = json.loads(_CACHE.read_text(encoding="utf-8"))
    except Exception:
        return []
    t = (topic or "").strip().lower()
    out = []
    for k, v in data.items():
        if not isinstance(v, dict) or not v.get("text"):
            continue
        if t and t not in k.lower() and t not in str(v.get("text", ""))[:500].lower():
            continue
        out.append((k, str(v["text"])))
    return out[:6]


def _board_for(class_name: str) -> dict:
    def _load(p: Path, cap: int) -> list:
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            items = d if isinstance(d, list) else d.get("items", [])
            if class_name:
                items = [x for x in items if x.get("class") in ("all", class_name)]
            return items[-cap:]
        except Exception:
            return []
    return {"notices": _load(_ANNOUNCE, 10),
            "assignments": [a for a in _load(_ASSIGN, 20) if a.get("status") == "pending"]}


def _do_build(topic: str, lecture: str, class_name: str, player=None) -> str:
    lj = _resolve_lecture(lecture)
    notes = _notes_for(topic)
    board = _board_for(class_name)
    if lj is None and not notes and not board["notices"] and not board["assignments"]:
        return "Pack ke liye kuch nahi — no lecture, notes, or board items. / Nothing to pack."

    stamp = time.strftime("%Y%m%d_%H%M")
    name = f"pack_{_slug(topic or (lj.stem if lj else 'class'))}_{stamp}.zip"
    _PACK_DIR.mkdir(parents=True, exist_ok=True)
    tmp = _PACK_DIR / name
    manifest = {"at": time.strftime("%Y-%m-%d %H:%M"), "class": class_name or "all",
                "topic": topic or "", "files": []}
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            if lj is not None:
                try:
                    raw = lj.read_bytes()
                    if len(raw) < 500_000:
                        z.writestr(f"rewind/{lj.name}", raw)
                        manifest["files"].append(f"rewind/{lj.name}")
                except Exception:
                    pass
            for i, (k, txt) in enumerate(notes):
                fn = f"notes/note_{i + 1}_{_slug(k[:20])}.md"
                z.writestr(fn, txt[:20000])
                manifest["files"].append(fn)
            z.writestr("board.json", json.dumps(board, indent=2, ensure_ascii=False))
            manifest["files"].append("board.json")
            z.writestr("manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False))
        # publish where phones already fetch: dashboard /api/files + /uploads
        dest = _uploads_dir() / name
        try:
            shutil.copyfile(tmp, dest)
            where = dest.name
        except Exception as e:
            where = f"{tmp.name} (uploads copy failed: {e})"
    except Exception as e:
        return f"Pack build failed: {e} / पैक विफल।"

    kb = tmp.stat().st_size // 1024 if tmp.is_file() else 0
    msg = (f"Offline pack ready: {name} ({kb} KB, {len(manifest['files'])} files) — "
           f"phones: /api/files -> /uploads/{name}. / पैक तैयार, फोन से डाउनलोड करो।")
    if player:
        try:
            if hasattr(player, "show_content"):
                player.show_content("OFFLINE PACK", msg[:4000])
        except Exception:
            pass
    _log(msg, player)
    return msg[:2000]


def _do_list(player=None) -> str:
    packs = []
    for d in (_PACK_DIR, _uploads_dir()):
        try:
            packs += sorted(d.glob("pack_*.zip"), key=lambda p: p.stat().st_mtime)
        except Exception:
            pass
    packs = packs[-10:]
    if not packs:
        return "No offline packs yet. / अभी कोई पैक नहीं।"
    lines = ["Offline packs (newest last):"]
    for p in packs:
        try:
            kb = p.stat().st_size // 1024
        except Exception:
            kb = 0
        lines.append(f"• {p.name} ({kb} KB)")
    out = "\n".join(lines)
    _log(out, player)
    return out


def _do_clean(player=None) -> str:
    now = time.time()
    dropped = 0
    for d in (_PACK_DIR, _uploads_dir()):
        try:
            for p in d.glob("pack_*.zip"):
                try:
                    if now - p.stat().st_mtime > _PACK_TTL_S:
                        p.unlink()
                        dropped += 1
                except Exception:
                    pass
        except Exception:
            pass
    msg = f"Cleaned {dropped} packs older than 14 days; notes kept. / पुराने पैक हटाए।"
    _log(msg, player)
    return msg


def offline_pack(parameters: dict, player=None) -> str:
    action = str(parameters.get("action", "build") or "build").strip().lower()
    if action == "list":
        return _do_list(player)[:2000]
    if action == "clean":
        return _do_clean(player)[:2000]
    topic = str(parameters.get("topic", "") or "").strip()
    lecture = str(parameters.get("lecture", "last") or "last")
    class_name = str(parameters.get("class_name", "") or "").strip()
    return _do_build(topic, lecture, class_name, player)[:2000]


TOOL = {
    "name": "offline_pack",
    "description": (
        "Build/list/clean Student App offline packs (text-only ZIPs phones fetch over LAN). "
        "Use when the user says offline pack banao, vault banao, pack download karo. "
        "'build' zips latest rewind JSON + matching notes + board notices for topic/class; "
        "'list' shows packs; 'clean' drops packs older than 14 days. "
        "Packs appear in dashboard /api/files -> /uploads. Audio WAVs are never zipped."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "'build' (default), 'list', 'clean'"},
            "topic": {"type": "STRING", "description": "e.g. photosynthesis (filters notes)"},
            "lecture": {"type": "STRING", "description": "lecture JSON stem or 'last' (default)"},
            "class_name": {"type": "STRING", "description": "e.g. VII-B (filters board items)"},
        },
        "required": [],
    },
    "handler": offline_pack,
}
