"""core/exit_quiz.py — Pure-Python Spot-the-Bug active recall & Telegram exit quiz.

No Qt imports and zero hardcoded hex colour literals. Every offline bank item is
mathematically verified; arbitrary topics use core.gemini.as_json and fail
honestly when offline rather than fabricating placeholders.
"""
from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any

DEFAULT_HISTORY_PATH = Path(__file__).resolve().parent.parent / "memory" / "exit_quiz_history.json"


# ── Verified offline Spot-the-Bug banks ─────────────────────────────────────

_BUG_BANKS: dict[str, dict[str, Any]] = {
    "quadratic": {
        "title": "Spot the Bug — Quadratic Formula",
        "grade": "Grade 10",
        "notes": (
            "Spot the Bug! One line below has a hidden error.\n"
            "Solve: 2x^2 - 7x + 3 = 0\n"
            "Coefficients: a = 2, b = -7, c = 3\n"
            "Discriminant: D = b^2 - 4ac = (-7)^2 - 4(2)(3) = 49 - 24 = 25\n"
            "Formula: x = (-b +/- sqrt(D)) / (2a)\n"
            "Substitution: x = (-7 +/- 5) / 4\n"
            "Answer claimed: x = -3  or  x = -0.5\n"
            "Challenge: Find the EXACT mistake before Veridic reveals it!"
        ),
        "bug_description": (
            "In 'x = (-7 +/- 5) / 4', the leading minus sign in '-b' was dropped. "
            "Since b = -7, -b must be +7, NOT -7."
        ),
        "fix_explanation": (
            "With -b = -(-7) = +7: x = (7 +/- 5) / 4, giving x = 12/4 = 3 "
            "or x = 2/4 = 0.5. Check: 2(3)^2 - 7(3) + 3 = 18 - 21 + 3 = 0."
        ),
        "speak": (
            "Class, stop and put on your detective hats! One step on the board is "
            "deliberately wrong in solving 2x squared minus 7x plus 3 equals 0. "
            "Check the substitution line carefully — does x equals minus 3 actually "
            "satisfy the equation? Take 20 seconds, hands up when you spot the bug!"
        ),
        "laser_cues": [
            {"target": "b = -7", "mode": "circle", "label": "Watch b's sign"},
            {"target": "x = (-7 +/- 5) / 4", "mode": "box", "label": "Check this line!"},
            {"target": "x = -3", "mode": "underline", "label": "Test back!"},
        ],
    },
    "ohm": {
        "title": "Spot the Bug — Ohm's Law",
        "grade": "Grade 10",
        "notes": (
            "Spot the Bug! One line below has a hidden error.\n"
            "Given: Voltage V = 12 V, Resistance R = 4 ohm\n"
            "Find: Electric current I\n"
            "Law: V = I * R\n"
            "Rearranged: I = R / V\n"
            "Calculation: I = 4 / 12 = 0.33 A\n"
            "Challenge: Which line flips the physics upside down?"
        ),
        "bug_description": (
            "In 'I = R / V', Ohm's Law was inverted. Dividing both sides of "
            "V = I * R by R gives I = V / R, not R / V."
        ),
        "fix_explanation": (
            "Correct step: I = V / R = 12 / 4 = 3 A. Quick sanity check: "
            "higher voltage pushes MORE current, so V must stay in the numerator."
        ),
        "speak": (
            "Hold on, class — a sneaky physics bug just landed on the board! "
            "We have a 12-volt battery across a 4-ohm resistor, and the board claims "
            "only 0.33 amps flow. Look closely at the rearrangement line. "
            "Does doubling voltage make current smaller or larger? Spot the bug!"
        ),
        "laser_cues": [
            {"target": "V = I * R", "mode": "underline", "label": "Start here"},
            {"target": "I = R / V", "mode": "box", "label": "Check this flip!"},
            {"target": "0.33 A", "mode": "circle", "label": "Too tiny?"},
        ],
    },
    "pythagoras": {
        "title": "Spot the Bug — Pythagoras Theorem",
        "grade": "Grade 10",
        "notes": (
            "Spot the Bug! One line below has a hidden error.\n"
            "Right triangle with legs a = 3 cm, b = 4 cm; find hypotenuse c.\n"
            "Equation: c^2 = a^2 + b^2 = 3^2 + 4^2 = 9 + 16 = 25\n"
            "Step: c = 25 cm\n"
            "Challenge: Wait — can the hypotenuse be 25 cm long?"
        ),
        "bug_description": (
            "In 'c = 25 cm', we forgot to take the square root of 25. "
            "25 is c squared, not c."
        ),
        "fix_explanation": (
            "Take the positive square root: c = sqrt(25) = 5 cm. Sanity check: "
            "the hypotenuse must be longer than 4 cm, and less than 3 + 4 = 7 cm."
        ),
        "speak": (
            "Detective time! Legs are 3 cm and 4 cm, yet the board says the hypotenuse "
            "is 25 cm! Look at the final step — what operation did I forget on 25?"
        ),
        "laser_cues": [
            {"target": "c^2 = a^2 + b^2", "mode": "underline", "label": "Square first"},
            {"target": "c = 25 cm", "mode": "box", "label": "Missing root?"},
        ],
    },
}


# ── Verified offline Exit Quiz banks ────────────────────────────────────────

_QUIZ_BANKS: dict[str, list[dict[str, Any]]] = {
    "quadratic": [
        {
            "question": "In ax^2 + bx + c = 0, what condition keeps it a quadratic equation?",
            "options": ["a != 0", "b != 0", "c != 0", "b^2 < 4ac"],
            "correct_idx": 0,
            "explanation": "If a = 0, the x^2 term disappears and it becomes linear.",
            "concept": "Standard form",
        },
        {
            "question": "When discriminant D = b^2 - 4ac equals 0, what are the roots?",
            "options": ["Two equal real roots", "Two distinct real roots", "No real roots", "Always x = 0"],
            "correct_idx": 0,
            "explanation": "When D = 0, sqrt(D) = 0 so both roots equal -b / (2a).",
            "concept": "Discriminant",
        },
        {
            "question": "What are the roots of 2x^2 - 7x + 3 = 0?",
            "options": ["x = 3 and x = 1/2", "x = -3 and x = -1/2", "x = 3 and x = -1/2", "x = 6 and x = 1"],
            "correct_idx": 0,
            "explanation": "x = (7 +/- sqrt(49 - 24)) / 4 = (7 +/- 5) / 4, giving 3 and 1/2.",
            "concept": "Quadratic formula",
        },
    ],
    "ohm": [
        {
            "question": "At constant temperature, Ohm's Law gives electric current I as:",
            "options": ["I = V / R", "I = R / V", "I = V * R", "I = V - R"],
            "correct_idx": 0,
            "explanation": "Rearranging V = I * R by dividing by R gives I = V / R.",
            "concept": "Ohm's Law formula",
        },
        {
            "question": "A 12 V battery is connected across a 4 ohm resistor. Find the current.",
            "options": ["3 A", "0.33 A", "48 A", "8 A"],
            "correct_idx": 0,
            "explanation": "I = V / R = 12 V / 4 ohm = 3 A.",
            "concept": "Current calculation",
        },
        {
            "question": "If voltage doubles across a fixed resistor, the current:",
            "options": ["Doubles", "Halves", "Stays unchanged", "Quadruples"],
            "correct_idx": 0,
            "explanation": "I is directly proportional to V when resistance R is constant.",
            "concept": "Proportionality",
        },
    ],
    "pythagoras": [
        {
            "question": "In a right triangle with legs a and b and hypotenuse c:",
            "options": ["c^2 = a^2 + b^2", "c = a + b", "c^2 = a^2 - b^2", "c = a^2 + b^2"],
            "correct_idx": 0,
            "explanation": "The square on the hypotenuse equals the sum of squares on the legs.",
            "concept": "Pythagoras relation",
        },
        {
            "question": "If legs are 3 cm and 4 cm, what is the hypotenuse?",
            "options": ["5 cm", "7 cm", "25 cm", "1 cm"],
            "correct_idx": 0,
            "explanation": "c = sqrt(3^2 + 4^2) = sqrt(25) = 5 cm.",
            "concept": "3-4-5 triple",
        },
        {
            "question": "Which side of a right triangle is always the longest?",
            "options": ["Hypotenuse", "Base", "Perpendicular", "All are equal"],
            "correct_idx": 0,
            "explanation": "The hypotenuse lies opposite the 90-degree angle.",
            "concept": "Right triangle parts",
        },
    ],
}


def _match_bank_key(topic: str, pages_text: str = "") -> str:
    blob = f"{topic} {pages_text}".lower()
    if any(k in blob for k in ("quadratic", "discriminant", "ax^2", "ax2", "sridharacharya", "parabola")):
        return "quadratic"
    if any(k in blob for k in ("ohm", "v = i", "v=ir", "resistor", "electric current")):
        return "ohm"
    if any(k in blob for k in ("pythagor", "hypotenuse", "right triangle")):
        return "pythagoras"
    return ""


def _sanitize_questions(raw_list: Any, limit: int = 3) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if not isinstance(raw_list, list):
        return out
    for item in raw_list:
        if not isinstance(item, dict):
            continue
        q = str(item.get("question") or "").strip()[:300]
        raw_opts = item.get("options") or []
        opts = [str(o or "").strip()[:100] for o in raw_opts if str(o or "").strip()][:4]
        if not q or len(opts) < 2:
            continue
        try:
            ci = int(item.get("correct_idx", 0))
        except Exception:
            ci = 0
        ci = max(0, min(len(opts) - 1, ci))
        out.append({
            "question": q,
            "options": opts,
            "correct_idx": ci,
            "explanation": str(item.get("explanation") or "").strip()[:200],
            "concept": str(item.get("concept") or "").strip()[:80],
        })
        if len(out) >= max(1, int(limit or 3)):
            break
    return out


def build_spot_the_bug(topic: str, grade: str = "Grade 10") -> dict[str, Any]:
    """Build a Spot-the-Bug active-recall board problem containing ONE deliberate error."""
    clean_topic = str(topic or "").strip()
    clean_grade = str(grade or "Grade 10").strip() or "Grade 10"
    bank_key = _match_bank_key(clean_topic)

    # Try Gemini for arbitrary/non-bank topics first so teachers get topic-specific bugs.
    if not bank_key and clean_topic:
        try:
            from core.gemini import SMART, as_json
            prompt = (
                f"Create ONE classroom 'Spot the Bug' active-recall problem for {clean_grade} "
                f"on '{clean_topic}'. Include a worked solution with EXACTLY ONE realistic, "
                "provably wrong sign/algebra/formula mistake students commonly make. "
                "Return strict JSON with keys: "
                "title (str), notes (plain-text multi-line board text, max 8 lines, no markdown **), "
                "bug_description (str), fix_explanation (str), speak (2-3 lively sentences inviting "
                "students to spot the bug without spoiling it), "
                "laser_cues (list of {target, mode, label} where target is an exact substring of notes)."
            )
            data = as_json(prompt, tier=SMART)
            if isinstance(data, dict) and str(data.get("notes") or "").strip() and str(data.get("bug_description") or "").strip():
                notes = str(data["notes"]).strip()
                cues = []
                for c in (data.get("laser_cues") or []):
                    if isinstance(c, dict) and str(c.get("target") or "").strip() in notes:
                        cues.append({
                            "target": str(c["target"]).strip(),
                            "mode": str(c.get("mode") or "box").strip().lower(),
                            "label": str(c.get("label") or "").strip()[:32],
                        })
                return {
                    "ok": True,
                    "source": "gemini",
                    "topic": clean_topic,
                    "grade": clean_grade,
                    "title": str(data.get("title") or f"Spot the Bug — {clean_topic}").strip(),
                    "notes": notes,
                    "bug_description": str(data["bug_description"]).strip(),
                    "fix_explanation": str(data.get("fix_explanation") or "").strip(),
                    "speak": str(data.get("speak") or "Find the single mistake hidden on this board!").strip(),
                    "laser_cues": cues,
                }
        except Exception:
            pass

    if not bank_key:
        if not clean_topic:
            bank_key = "quadratic"
        else:
            return {
                "ok": False,
                "offline": True,
                "error": (
                    f"Could not generate a Spot-the-Bug challenge for '{clean_topic}' offline. "
                    "Try Quadratic Equations, Ohm's Law, or Pythagoras, or connect Gemini."
                ),
            }

    bank = _BUG_BANKS[bank_key]
    return {
        "ok": True,
        "source": "offline_bank",
        "topic": clean_topic or bank["title"].replace("Spot the Bug — ", ""),
        "grade": clean_grade,
        "title": bank["title"],
        "notes": bank["notes"],
        "bug_description": bank["bug_description"],
        "fix_explanation": bank["fix_explanation"],
        "speak": bank["speak"],
        "laser_cues": [dict(c) for c in bank["laser_cues"]],
    }


def generate_exit_quiz(topic: str, pages_text: str = "", grade: str = "Grade 10",
                       num_questions: int = 3) -> dict[str, Any]:
    """Generate native-poll MCQs grounded strictly in the taught Smart Blackboard pages."""
    clean_topic = str(topic or "").strip()
    clean_grade = str(grade or "Grade 10").strip() or "Grade 10"
    taught = str(pages_text or "").strip()
    n = max(1, min(5, int(num_questions or 3)))

    # When actual board text is present, ask Gemini first so quiz strictly reflects taught content.
    if taught:
        try:
            from core.gemini import SMART, as_json
            prompt = (
                f"Create EXACTLY {n} multiple-choice Telegram exit-quiz questions for {clean_grade} "
                f"strictly grounded in ONLY the classroom board notes below (topic: '{clean_topic or 'Lesson'}'). "
                "Do not test facts that were not taught in these notes. Double-check every calculation.\n\n"
                f"BOARD NOTES:\n{taught[:4500]}\n\n"
                "Return strict JSON: {\"questions\": [{\"question\": str (<=240 chars), "
                "\"options\": [4 short strings <=90 chars], \"correct_idx\": int (0-3), "
                "\"explanation\": str (<=180 chars), \"concept\": str (<=40 chars)}]}."
            )
            data = as_json(prompt, tier=SMART)
            qs = _sanitize_questions(data.get("questions") if isinstance(data, dict) else None, limit=n)
            if qs:
                return {
                    "ok": True,
                    "source": "gemini",
                    "topic": clean_topic or "Classroom Lesson",
                    "grade": clean_grade,
                    "questions": qs,
                }
        except Exception:
            pass

    bank_key = _match_bank_key(clean_topic, taught)
    if bank_key:
        qs = [
            {
                "question": q["question"],
                "options": list(q["options"]),
                "correct_idx": int(q["correct_idx"]),
                "explanation": q["explanation"],
                "concept": q["concept"],
            }
            for q in _QUIZ_BANKS[bank_key][:n]
        ]
        return {
            "ok": True,
            "source": "offline_bank",
            "topic": clean_topic or bank_key.title(),
            "grade": clean_grade,
            "questions": qs,
        }

    return {
        "ok": False,
        "offline": True,
        "error": (
            f"Could not build an exact-lesson exit quiz for '{clean_topic or 'this board'}' offline. "
            "Connect Gemini or write a lesson with core formulas first."
        ),
        "questions": [],
    }


def send_telegram_quiz_polls(questions: list[dict[str, Any]], chat_id: str = "") -> dict[str, Any]:
    """Send each MCQ as a native Telegram quiz poll via core.telegram_n8n.send_poll."""
    clean_qs = _sanitize_questions(questions, limit=10)
    if not clean_qs:
        return {"ok": False, "partial": False, "sent_count": 0, "total": 0, "details": ["No valid questions to send."]}

    from core.telegram_n8n import send_poll

    sent_count = 0
    details: list[str] = []
    for i, q in enumerate(clean_qs, start=1):
        ok, msg = send_poll(
            q["question"],
            q["options"],
            correct_option_id=q["correct_idx"],
            explanation=q.get("explanation", ""),
            chat_id=chat_id,
        )
        if ok:
            sent_count += 1
        details.append(f"Q{i}: {'sent' if ok else 'failed'} — {msg}")

    return {
        "ok": sent_count == len(clean_qs),
        "partial": 0 < sent_count < len(clean_qs),
        "sent_count": sent_count,
        "total": len(clean_qs),
        "details": details,
    }


def _read_history(path: Path) -> list[dict[str, Any]]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, list) else []
    except Exception:
        return []


def _write_history(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".exit_quiz_", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(rows, fh, ensure_ascii=False, indent=2)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def record_quiz_sent(topic: str, questions: list[dict[str, Any]], sent_count: int,
                     grade: str = "", path: Path | None = None) -> dict[str, Any]:
    """Atomically record a sent exit quiz for Backstage Glass & Day-2 warm-up."""
    target = Path(path) if path is not None else DEFAULT_HISTORY_PATH
    rows = _read_history(target)
    concepts: list[str] = []
    for q in (questions or []):
        c = str(q.get("concept") or "").strip()
        if c and c not in concepts:
            concepts.append(c)
    entry = {
        "timestamp": time.strftime("%Y-%m-%d %H:%M"),
        "topic": str(topic or "Classroom Lesson").strip(),
        "grade": str(grade or "").strip(),
        "total": len(questions or []),
        "sent_count": int(sent_count),
        "concepts": concepts[:6],
        "questions": [str(q.get("question") or "").strip()[:140] for q in (questions or [])[:5]],
    }
    rows.append(entry)
    rows = rows[-25:]
    _write_history(target, rows)
    return entry


def latest_quiz_digest(path: Path | None = None, limit: int = 3) -> dict[str, Any]:
    """Return a compact digest of recent sent exit quizzes for Backstage Glass."""
    target = Path(path) if path is not None else DEFAULT_HISTORY_PATH
    rows = _read_history(target)
    recent = list(reversed(rows[-max(1, int(limit or 3)):]))
    latest = recent[0] if recent else None
    concepts: list[str] = []
    for row in recent:
        for c in (row.get("concepts") or []):
            cs = str(c).strip()
            if cs and cs not in concepts:
                concepts.append(cs)
    return {
        "count": len(rows),
        "latest": latest,
        "recent_concepts": concepts[:8],
        "entries": recent,
    }
