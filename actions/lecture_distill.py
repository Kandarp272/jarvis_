"""Lecture distiller for Veridic 1.0 — Smartboard -> Student App pack.

Takes a recorded lecture (memory/lectures/*.wav) or raw transcript and
produces the Student App revision pack per student_app_data/AGENTS.md Agent 2
+ API.md 4.1: summary_en/hi, formulas, flashcards, quick-check MCQ.
Saves JSON next to the WAV for LAN sync via dashboard (/api/files).
Offline-first: audio + JSON always kept even when the model fails.
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

from core import gemini


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


_BASE = _base_dir()
_LECT_DIR = _BASE / "memory" / "lectures"


def _log(msg: str, player=None) -> None:
    try:
        print(f"[Distill] {msg}")
    except UnicodeEncodeError:
        print(("[Distill] " + msg).encode("ascii", "replace").decode("ascii"))
    if player:
        try:
            player.write_log(f"VERIDIC: {msg}")
        except Exception:
            pass


def _latest_wav() -> Path | None:
    try:
        files = sorted(_LECT_DIR.glob("lecture_*.wav"))
        return files[-1] if files else None
    except Exception:
        return None


def _resolve_source(source: str) -> tuple[Path | None, str]:
    s = (source or "last").strip()
    if s.lower() in ("", "last", "latest"):
        p = _latest_wav()
        return (p, "" if p else "no lectures recorded yet")
    p = Path(s)
    if not p.is_absolute():
        p = _LECT_DIR / p.name
    return (p, "" if p.is_file() else f"file not found: {s}")


def _transcribe(path: Path) -> str:
    try:
        from google.genai import types as _gt
    except ImportError:
        return ""
    try:
        data = path.read_bytes()
    except Exception:
        return ""
    if len(data) > 20 * 1024 * 1024:
        return ""
    try:
        part = _gt.Part.from_bytes(data=data, mime_type="audio/wav")
        resp = gemini.call(
            ["Transcribe this classroom lecture audio word for word. "
             "Reply with the transcript only, no commentary.", part],
            tier=gemini.SMART, timeout_ms=120000)
        return (getattr(resp, "text", None) or "").strip()
    except Exception as e:
        print(f"[Distill] transcribe failed: {e}")
        return ""


def _distill(transcript: str, class_name: str) -> dict | None:
    prompt = (
        "You are an expert curriculum summarizer for Indian schools (CBSE/GSEB, Class 6-12).\n"
        "Given a classroom lecture transcript, produce a student revision pack.\n"
        "Return ONLY JSON, no markdown, no commentary, with exactly these keys:\n"
        '{"subject": "...", "topic": "...", "grade_level": "...", '
        '"summary_en": "3 short paragraphs", "summary_hi": "same in simple Hindi", '
        '"key_formulas": ["..."], '
        '"flashcards": [{"term": "...", "explanation_en": "...", "explanation_hi": "..."}], '
        '"quick_check_questions": [{"question": "...", "options": ["A","B","C","D"], '
        '"correct_index": 0, "explanation": "..."}]}\n'
        "Rules: 3-5 flashcards, 3 MCQ, ASCII formulas only (CO2 not subscript), "
        f"class {class_name or 'middle school'} level.\n\n"
        f"TRANSCRIPT:\n{transcript[:12000]}"
    )
    data = gemini.as_json(prompt, tier=gemini.SMART, timeout_ms=90000, default=None)
    if not isinstance(data, dict) or not data.get("summary_en"):
        return None
    # clamp sizes for phone payloads (<2MB rule, PRD FR-7)
    try:
        data["flashcards"] = (data.get("flashcards") or [])[:5]
        data["quick_check_questions"] = (data.get("quick_check_questions") or [])[:5]
        data["key_formulas"] = [str(x)[:160] for x in (data.get("key_formulas") or [])[:8]]
    except Exception:
        pass
    return data


def _clean_speech(text: str) -> str:
    t = re.sub(r"\*\*(.+?)\*\*", r"\1", text or "")
    return "\n".join(
        ("• " + s[2:].strip()) if s.strip().startswith(("* ", "- ")) else ln
        for ln, s in ((ln, ln.strip()) for ln in t.split("\n")))


def lecture_distill(parameters: dict, player=None) -> str:
    source = str(parameters.get("source", "last") or "last")
    transcript = str(parameters.get("transcript", "") or "").strip()
    class_name = str(parameters.get("class_name", "") or "").strip()

    path: Path | None = None
    if not transcript:
        path, err = _resolve_source(source)
        if path is None:
            msg = f"No lecture to distill: {err}. / कोई लेक्चर नहीं मिला।"
            _log(msg, player)
            return msg
        transcript = _transcribe(path)
        if not transcript:
            msg = (f"Audio kept ({path.name}) but transcription failed — retry later. "
                   f"/ ऑडियो सहेजा है, ट्रांसक्रिप्शन विफल।")
            _log(msg, player)
            return msg
    else:
        _LECT_DIR.mkdir(parents=True, exist_ok=True)

    data = _distill(transcript, class_name)
    if not data:
        msg = "Distill failed (model busy) — transcript kept, retry later. / सारांश विफल, बाद में प्रयास करें।"
        _log(msg, player)
        return (transcript[:1500] if transcript else msg)

    # persist next to source WAV (or timestamped) for dashboard LAN sync
    try:
        stem = path.stem if path else f"lecture_{time.strftime('%Y%m%d_%H%M%S')}"
        out = _LECT_DIR / f"{stem}.json"
        out.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception as e:
        print(f"[Distill] save failed: {e}")
        out = None

    topic = str(data.get("topic", "") or "Lecture")
    preview = (
        f"{topic} — {data.get('subject','')} ({data.get('grade_level','')})\n"
        f"{str(data.get('summary_en',''))[:600]}\n"
        f"{str(data.get('summary_hi',''))[:600]}"
    )
    if player:
        try:
            if hasattr(player, "show_content"):
                player.show_content(f"REWIND — {topic[:32]}", preview[:4000])
        except Exception:
            pass
    n_q = len(data.get("quick_check_questions") or [])
    n_f = len(data.get("flashcards") or [])
    msg_en = (f"Rewind pack ready: {topic} — {n_f} flashcards, {n_q} questions"
              + (f" (saved {out.name})" if out else "") + ".")
    msg_hi = f"रिवीज़न पैक तैयार: {topic} — {n_f} फ्लैशकार्ड, {n_q} प्रश्न।"
    full = msg_en + "\n" + msg_hi
    _log(full, player)
    return _clean_speech(full + "\n" + str(data.get("summary_en", ""))[:2000])


TOOL = {
    "name": "lecture_distill",
    "description": (
        "Distill a recorded lecture into a Student App revision pack (summary EN+HI, "
        "formulas, flashcards, quiz). Use when the user says rewind banao, lecture "
        "summary, revision pack, distill lecture. Source is a WAV name in "
        "memory/lectures or 'last' (default); or pass transcript directly. "
        "Saves JSON next to the audio for phone sync. Use lecture_notes to record, "
        "not to distill."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "source": {"type": "STRING", "description": "WAV filename or 'last' (default)"},
            "transcript": {"type": "STRING", "description": "Raw transcript (skips audio transcribe)"},
            "class_name": {"type": "STRING", "description": "e.g. VII-B Science"},
        },
        "required": [],
    },
    "handler": lecture_distill,
}
