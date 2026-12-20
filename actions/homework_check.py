"""Homework vision pre-check for Veridic 1.0 — Grihakarya scan.

Photo of handwritten homework -> completeness + legibility + encouragement
before final submission. Per student_app_data/AGENTS.md Agent 4 + PRD FR-6 +
API.md 6.2. Uses shared Gemini ladder (core/gemini.py), never hardcodes a model.
Offline-first: file always kept, failure returns keep-and-retry message.
"""
from __future__ import annotations

import mimetypes
import re
import sys
from pathlib import Path

from core import gemini


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


_BASE = _base_dir()


def _log(msg: str, player=None) -> None:
    try:
        print(f"[Homework] {msg}")
    except UnicodeEncodeError:
        print(("[Homework] " + msg).encode("ascii", "replace").decode("ascii"))
    if player:
        try:
            player.write_log(f"VERIDIC: {msg}")
        except Exception:
            pass


_MIME_FALLBACK = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
    ".webp": "image/webp", ".bmp": "image/bmp",
}


def _resolve_image(raw: str) -> tuple[Path | None, str, str]:
    s = (raw or "").strip().strip('"').strip("'")
    if not s:
        return None, "", "give an image path"
    p = Path(s)
    if not p.is_absolute():
        # allow preset folder used by dashboard uploads too
        for cand in (p, _BASE / p, Path.home() / "Downloads" / "VERIDIC Uploads" / p.name):
            if cand.is_file():
                p = cand
                break
    if not p.is_file():
        return None, "", f"file not found: {s}"
    if p.stat().st_size > 10 * 1024 * 1024:
        return None, "", "image over 10MB"
    mime, _ = mimetypes.guess_type(p.name)
    if not mime or not mime.startswith("image/"):
        mime = _MIME_FALLBACK.get(p.suffix.lower(), "image/jpeg")
    return p, mime, ""


def _precheck(path: Path, mime: str, assignment: str) -> dict | None:
    try:
        from google.genai import types as _gt
    except ImportError:
        return None
    try:
        data = path.read_bytes()
    except Exception:
        return None
    prompt = (
        "You are a kind Indian school teacher checking handwritten homework from a photo.\n"
        f"Assignment questions (may be empty):\n{(assignment or '(not given)')[:1500]}\n\n"
        "Look at the handwriting photo and return ONLY JSON, no markdown:\n"
        '{"completeness_percentage": 0-100, "all_questions_attempted": true/false, '
        '"legibility_status": "clear|blurry|partially_legible", '
        '"missing_parts": ["..."], '
        '"ai_encouragement_en": "1-2 lines warm English", '
        '"ai_encouragement_hi": "same in simple Hindi", '
        '"precheck_passed": true/false}\n'
        "Rules: passed = completeness>=70 and legibility != blurry. "
        "Never shame; encourage like 'Shabash, almost done'. ASCII only."
    )
    try:
        part = _gt.Part.from_bytes(data=data, mime_type=mime)
        return gemini.as_json([prompt, part], tier=gemini.SMART,
                              timeout_ms=90000, default=None)
    except Exception as e:
        print(f"[Homework] vision failed: {e}")
        return None


def _clean_speech(text: str) -> str:
    t = re.sub(r"\*\*(.+?)\*\*", r"\1", text or "")
    return "\n".join(
        ("• " + s[2:].strip()) if s.strip().startswith(("* ", "- ")) else ln
        for ln, s in ((ln, ln.strip()) for ln in t.split("\n")))


def homework_check(parameters: dict, player=None) -> str:
    raw_path = str(parameters.get("image_path", "") or "")
    assignment = str(parameters.get("assignment", "") or "").strip()
    class_name = str(parameters.get("class_name", "") or "").strip()

    path, _, err = _resolve_image(raw_path)
    if path is None:
        msg = f"Homework photo nahi mila: {err}. / Give a valid image path."
        _log(msg, player)
        return msg

    data = _precheck(path, "image/jpeg", assignment)
    if not isinstance(data, dict):
        msg = (f"Photo kept ({path.name}) but AI check failed — retry when online. "
               f"/ फोटो सहेजा है, जांच बाद में करें।")
        _log(msg, player)
        return msg

    try:
        pct = int(data.get("completeness_percentage", 0) or 0)
    except Exception:
        pct = 0
    leg = str(data.get("legibility_status", "") or "")
    passed = bool(data.get("precheck_passed", pct >= 70 and leg != "blurry"))
    enc_en = str(data.get("ai_encouragement_en", "") or "")[:400]
    enc_hi = str(data.get("ai_encouragement_hi", "") or "")[:400]
    missing = [str(x)[:120] for x in (data.get("missing_parts") or [])[:4]]

    label = f" ({class_name})" if class_name else ""
    card = (f"HOMEWORK CHECK{label} — {path.name}: {pct}% complete, {leg or 'unknown'}. "
            f"{'PASS — submit kar sakte ho.' if passed else 'RETRY — clear photo / missing part fix karo.'}")
    if missing:
        card += "\nMissing: " + "; ".join(missing)
    if player:
        try:
            if hasattr(player, "show_content"):
                player.show_content(f"GRIHAKARYA — {path.stem[:28]}", card[:4000])
        except Exception:
            pass

    spoken = (f"{pct}% complete, {leg}. {enc_en}\n{enc_hi}\n"
              f"{'Submit kar sakte ho.' if passed else 'Ek aur clear photo lo.'}")
    full = card + "\n" + spoken
    _log(card, player)
    return _clean_speech(full)[:2000]


TOOL = {
    "name": "homework_check",
    "description": (
        "Vision pre-check for handwritten homework photos (Grihakarya). Use when the user says "
        "check homework, homework dekho, copy check karo, pre-check. Takes image_path "
        "(local photo) + optional assignment text, returns completeness %, legibility, "
        "encouragement EN+HI. File is always kept; works as offline-keep when model is busy."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "image_path": {"type": "STRING", "description": "Local homework photo, e.g. C:/hw/page1.jpg"},
            "assignment": {"type": "STRING", "description": "Assignment questions to check against (optional)"},
            "class_name": {"type": "STRING", "description": "e.g. VII-B (optional)"},
        },
        "required": ["image_path"],
    },
    "handler": homework_check,
}
