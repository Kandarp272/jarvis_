"""Shikshak-style AI study content for Veridic 1.0 (CBSE-first, Hindi + English).

Generates syllabus-aligned notes / assignments / quizzes from a topic name.
Uses the shared Gemini ladder (core/gemini.py) — never hardcodes a model.
Results mirror to the HUD content/quiz panels; outputs are cached locally for
offline reuse.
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
        print(f"[Study] {msg}")
    except UnicodeEncodeError:
        print(("[Study] " + msg).encode("ascii", "replace").decode("ascii"))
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
        # keep cache bounded
        while len(data) > 60:
            data.pop(next(iter(data)))
        _CACHE.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception as e:
        print(f"[Study] cache failed: {e}")


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def _grade_mcq(question: dict, given: str):
    try:
        exp, got = _norm(question.get("answer", "")), _norm(given)
        if not got:
            return None
        # Accept letter (A/B/C/D) or full text
        exp_letter = ""
        opts = question.get("options") or []
        for i, o in enumerate(opts):
            if _norm(str(o)) == exp or _norm(str(o)).startswith(exp[:12]):
                exp_letter = "abcd"[i] if i < 4 else ""
                break
        if len(got) == 1 and got in "abcd":
            if exp_letter:
                return got == exp_letter
            return got == exp[:1]
        return got == exp or got in exp or exp in got
    except Exception:
        return None


def _ask_notes(topic: str, level: str) -> str:
    prompt = (
        f"You are a CBSE school teacher. Topic: {topic}. Class/level: {level or 'middle school'}.\n"
        "Write concise exam-ready study notes in TWO parts:\n"
        "PART 1 — English (simple, CBSE NCERT style: key points, definitions, 1 example).\n"
        "PART 2 — Hindi (सरल हिंदी में वही मुख्य बातें, परिभाषा, 1 उदाहरण).\n"
        "Rules: plain text only — NEVER use LaTeX ($, \\xrightarrow, \\text). "
        "Write equations on one line with Unicode, e.g. "
        "CO2 + Water --sunlight/chlorophyll--> Glucose + Oxygen. "
        "ASCII only: write CO2 not CO₂, H2O not H₂O, C6H12O6 not C₆H₁₂O₆. "
        "Use **bold** for key terms (Definition, Equation, Site) — the HUD renders it bold.\n"
        "End with 2-line Quick check: 1 question in English + same in Hindi.\n"
        "Keep total under 700 words. No greeting, just the notes."
    )
    text = gemini.text(prompt, tier=gemini.SMART, timeout_ms=60000, default="")
    if not text:
        cached = _cache_get(f"notes|{topic}|{level}")
        if cached:
            return cached + "\n\n(offline cache / ऑफ़लाइन कैश)"
    return text or "Study content unavailable right now. / अभी सामग्री उपलब्ध नहीं है।"


def _ask_assignment(topic: str, level: str) -> str:
    prompt = (
        f"You are a CBSE school teacher. Topic: {topic}. Class/level: {level or 'middle school'}.\n"
        "Create a short assignment: 3 questions (1 easy, 1 medium, 1 think).\n"
        "Give it in English first, then the same 3 questions in Hindi (सरल हिंदी).\n"
        "Rules: plain text only — NEVER use LaTeX ($, \\xrightarrow, \\text). Use Unicode arrows like -->.\n"
        "No greeting, just the assignment."
    )
    text = gemini.text(prompt, tier=gemini.SMART, timeout_ms=60000, default="")
    if not text:
        cached = _cache_get(f"assignment|{topic}|{level}")
        if cached:
            return cached + "\n\n(offline cache / ऑफ़लाइन कैश)"
    return text or "Assignment unavailable right now. / अभी असाइनमेंट उपलब्ध नहीं है।"


def _ask_quiz(topic: str, level: str) -> list[dict]:
    prompt = (
        f"You are a CBSE quiz setter. Topic: {topic}. Class/level: {level or 'middle school'}.\n"
        'Return ONLY JSON: a list of 5 MCQ items, each {"question": "...", '
        '"options": ["A..", "B..", "C..", "D.."], "answer": "<exact correct option text>", '
        '"note": "one-line explain"}. Bilingual: question in English with Hindi in brackets.'
    )
    data = gemini.as_json(prompt, tier=gemini.SMART, timeout_ms=60000, default=None)
    if isinstance(data, dict):
        for k in ("questions", "quiz", "items"):
            if isinstance(data.get(k), list):
                data = data[k]
                break
    if not isinstance(data, list):
        return []
    out = []
    for q in data[:5]:
        if not isinstance(q, dict) or not q.get("question"):
            continue
        opts = q.get("options") or []
        opts = [str(o)[:120] for o in opts[:4]]
        if len(opts) < 2:
            continue
        out.append({
            "question": str(q.get("question"))[:300],
            "options": opts,
            "answer": str(q.get("answer", opts[0]))[:120],
            "type": "mcq",
            "note": str(q.get("note", ""))[:160],
        })
    return out


def _clean_speech(text: str) -> str:
    """Strip markdown for log/voice: **bold** → bold, bullets stay readable."""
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


def study_content(parameters: dict, player=None) -> str:
    topic = str(parameters.get("topic", "") or "").strip()
    output = str(parameters.get("output", "notes") or "notes").strip().lower()
    level = str(parameters.get("level", "") or "").strip()
    board = str(parameters.get("board", "CBSE") or "CBSE").strip().upper()
    if board != "CBSE":
        board = "CBSE"  # CBSE-first in this release
    if not topic:
        msg = "Please give a topic, e.g. photosynthesis. / कृपया विषय बताइए, जैसे प्रकाश-संश्लेषण।"
        _log(msg, player)
        return msg
    if output not in ("notes", "quiz", "assignment"):
        output = "notes"

    if output == "quiz":
        questions = _ask_quiz(topic, level)
        if not questions:
            msg = "Quiz unavailable right now (models busy). Try notes instead. / क्विज़ अभी उपलब्ध नहीं है।"
            _log(msg, player)
            return msg
        if player:
            try:
                if hasattr(player, "show_quiz"):
                    player.show_quiz(f"{topic[:30]} — CBSE Quiz", questions, _grade_mcq)
            except Exception:
                pass
        msg = (f"Quiz ready: {len(questions)} CBSE questions on '{topic}' on the board. "
               f"/ क्विज़ तैयार है: '{topic}' पर {len(questions)} प्रश्न बोर्ड पर हैं।")
        _log(msg, player)
        return msg + " Answer on screen; I will mark MCQs instantly. / स्क्रीन पर उत्तर दीजिए।"

    if output == "assignment":
        text = _ask_assignment(topic, level)
        _cache_put(f"assignment|{topic}|{level}", text)
    else:
        text = _ask_notes(topic, level)
        _cache_put(f"notes|{topic}|{level}", text)

    if player:
        try:
            if hasattr(player, "show_content"):
                player.show_content(f"{output.upper()} — {topic[:32]} (CBSE)", text[:4000])
        except Exception:
            pass
    clean = _clean_speech(text)
    _log(f"{output} ready for '{topic}' (CBSE, EN+HI).", player)
    return clean[:2000]


TOOL = {
    "name": "study_content",
    "description": (
        "Shikshak-style CBSE study material (English + Hindi). Use when the user asks for "
        "notes, assignment, quiz, samjhao, notes banao, quiz banao on a school topic, e.g. "
        "'photosynthesis notes', 'fractions quiz'. CBSE-first. Quiz renders on the HUD board."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "topic": {"type": "STRING", "description": "Chapter/topic, e.g. photosynthesis, fractions"},
            "output": {"type": "STRING", "description": "'notes' (default), 'quiz', 'assignment'"},
            "level": {"type": "STRING", "description": "Class/level, e.g. VII, Class 6"},
            "board": {"type": "STRING", "description": "CBSE (default; only CBSE in this release)"},
        },
        "required": ["topic"],
    },
    "handler": study_content,
}
