"""Guru AI doubt solver for Veridic 1.0 (CBSE/GSEB, HI/EN/GU).

Socratic tutor: concept first, one guiding question, full steps only on
request. Uses shared Gemini ladder (core/gemini.py) — never hardcodes a model.
Mirrors answers to HUD content panel; offline cache for reuse.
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
_CACHE = _BASE / "memory" / "study_cache.json"


def _log(msg: str, player=None) -> None:
    try:
        print(f"[Guru] {msg}")
    except UnicodeEncodeError:
        print(("[Guru] " + msg).encode("ascii", "replace").decode("ascii"))
    if player:
        try:
            player.write_log(f"VERIDIC: {msg}")
        except Exception:
            pass


def _cache_get(key: str) -> str | None:
    try:
        data = json.loads(_CACHE.read_text(encoding="utf-8"))
        item = data.get(key)
        if isinstance(item, dict) and item.get("text"):
            return item["text"]
    except Exception:
        pass
    return None


def _cache_put(key: str, text: str) -> None:
    try:
        _CACHE.parent.mkdir(parents=True, exist_ok=True)
        try:
            data = json.loads(_CACHE.read_text(encoding="utf-8"))
        except Exception:
            data = {}
        data[key] = {"text": text[:6000], "at": time.strftime("%Y-%m-%d %H:%M")}
        while len(data) > 60:
            data.pop(next(iter(data)))
        _CACHE.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception as e:
        print(f"[Guru] cache failed: {e}")


def _clean_speech(text: str) -> str:
    t = re.sub(r"\*\*(.+?)\*\*", r"\1", text or "")
    t = t.replace("***", "---")
    lines = []
    for ln in t.split("\n"):
        s = ln.strip()
        if s.startswith("* ") or s.startswith("- "):
            lines.append("• " + s[2:].strip())
        else:
            lines.append(ln)
    return "\n".join(lines)


def _build_prompt(query: str, level: str, board: str, language: str, hint_level: str) -> str:
    lang_rule = (
        "Reply in the student's language: "
        f"{language or 'match the query (English, Hindi, Hinglish, or Gujarati)'}. "
        "Hindi = clear conversational Hindi, Gujarati = natural Gujarati, "
        "English = simple Indian-English with NCERT terms."
    )
    is_explain_query = any(k in query.lower() for k in ["samjhao", "explain", "teach", "kya hai", "kya hota", "what is", "meaning", "concept", "kyun", "kaise", "padhao"])
    if hint_level == "full" or is_explain_query:
        mode = (
            "Classroom Master Teacher Mode: "
            "1) Start with an intuitive real-world hook in simple terms (what this actually means), "
            "2) State the official formula, definition, or theorem clearly in clean Unicode (no raw LaTeX), "
            "3) Walk through the step-by-step logic or a worked example, "
            "4) Highlight any common board exam traps or tips, "
            "5) End with a warm teacher checkpoint checking if the concept is clear or if they want to practice."
        )
    else:
        mode = (
            "Socratic Mentor Mode: "
            "1) Name the core concept and give a clear intuitive hint, "
            "2) Ask ONE guiding question for the next step to prompt their thinking, "
            "3) Encourage the student warmly. "
            "Say 'Full step-by-step solution chahiye toh batao, blackboard par solve karenge' at the end."
        )
    maths_grounding = ""
    try:
        from core.maths_engine import get_maths_engine
        engine = get_maths_engine()
        matches = engine.search_curriculum(query, top_k=3)
        if matches and matches[0]["score"] >= 3:
            top_parts = []
            for m in matches:
                top_parts.append(f"Ch {m['chapter']} ({m['chapter_title']}) {m['type']}: {m['content']}")
            maths_grounding = "\n\nOFFICIAL NCERT CLASS 10 MATHEMATICS CURRICULUM REFERENCE:\n" + "\n".join(top_parts)
    except Exception:
        pass

    return (
        f"You are Guru AI, an empathetic CBSE/{board} school tutor (Class 6-12).\n"
        f"Board: {board}. Level: {level or 'Class 10 / High School'}.\n"
        f"{lang_rule}\n"
        f"{mode}\n"
        "Rules: plain text only — NEVER LaTeX ($, \\frac, \\text). "
        "Equations one line Unicode, e.g. x = (-b +- sqrt(b*b - 4*a*c)) / (2*a). "
        "ASCII only: CO2 not CO2-subscript. Use **bold** for key terms. "
        "Warm tone (Shabash on effort). No greeting, max 500 words.\n"
        "Anti-cheat: if asked for a full essay/quiz answer to copy, give outline + guiding questions instead.\n\n"
        f"STUDENT DOUBT:\n{query[:2000]}{maths_grounding}"
    )


def guru_doubt(parameters: dict, player=None) -> str:
    query = str(parameters.get("query", "") or "").strip()
    level = str(parameters.get("level", "") or "").strip()
    board = str(parameters.get("board", "CBSE") or "CBSE").strip().upper()
    if board not in ("CBSE", "GSEB"):
        board = "CBSE"
    language = str(parameters.get("language", "") or "").strip().lower()
    hint_level = str(parameters.get("hint_level", "hint") or "hint").strip().lower()
    if hint_level not in ("hint", "full"):
        hint_level = "hint"

    if not query:
        msg = "Apna doubt batao, e.g. quadratic equation samjhao. / Please give your doubt."
        _log(msg, player)
        return msg

    prompt = _build_prompt(query, level, board, language, hint_level)
    text = gemini.text(prompt, tier=gemini.SMART, timeout_ms=60000, default="")
    if not text:
        cached = _cache_get(f"guru|{query[:80]}|{level}|{board}")
        if cached:
            text = cached + "\n\n(offline cache)"
    if not text:
        msg = "Guru busy hai right now, thodi der me try karo. / Tutor unavailable right now."
        _log(msg, player)
        return msg

    _cache_put(f"guru|{query[:80]}|{level}|{board}", text)

    if player:
        try:
            if hasattr(player, "show_content"):
                player.show_content(f"GURU — {query[:32]} ({board})", text[:4000])
        except Exception:
            pass
    # Auto-log to daily study tracker
    try:
        from core.study_tracker import log_study_session
        log_study_session(
            subject=f"Academic Doubt ({board})",
            chapter=level or "CBSE Class 10",
            topic=query[:60],
            activity_type="doubt_cleared",
            duration_min=10,
        )
    except Exception:
        pass

    _log(f"doubt answered ({board}, {hint_level}).", player)
    return _clean_speech(text)[:2000]


TOOL = {
    "name": "guru_doubt",
    "description": (
        "Guru AI Classroom Educator & Socratic doubt solver (CBSE/GSEB, Class 6-12, EN+HI+GU). "
        "Use when the user asks general science or academic doubts, concept explanations, or school questions "
        "(e.g. 'stomata explain karo', 'laws of motion samjhao', 'photosynthesis kya hai'). "
        "For Class 10 NCERT Mathematics, prefer maths_tutor."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "query": {"type": "STRING", "description": "Student doubt text, e.g. roots of 2x2+5x+3"},
            "level": {"type": "STRING", "description": "Class/level, e.g. VIII, Class 10"},
            "board": {"type": "STRING", "description": "CBSE (default) or GSEB"},
            "language": {"type": "STRING", "description": "en, hi, hinglish, gu (default: match query)"},
            "hint_level": {"type": "STRING", "description": "'hint' Socratic (default), 'full' steps"},
        },
        "required": ["query"],
    },
    "handler": guru_doubt,
}
