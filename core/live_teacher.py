"""core/live_teacher.py — Grade-adaptive live co-teaching planner & state machine.

Pure Python (zero Qt, zero hardcoded hex literals). Coordinates:
  1. Day-1 classroom introduction ("I'm Veridic 1.0, your SI co-teacher...
     what were we teaching?") grounded in the latest saved blackboard lesson.
  2. Grade-adaptive multi-page lesson decomposition (one focused concept per page,
     prerequisite bridge when a topic is complex for the class level).
  3. Synchronized laser-pointer cue choreography tied to verbatim terms,
     symbols, equations, and headings written on each board page.
  4. Teacher-first control state machine (pause / resume / next / prev / stop /
     detour canvas for off-script student doubts).
"""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any

# ── Verified offline multi-page interactive lesson bank ─────────────────────

_OFFLINE_LESSONS: list[tuple[tuple[str, ...], dict[str, Any]]] = [
    (
        ("quadratic", "sridharacharya", "shridharacharya", "discriminant", "parabola"),
        {
            "topic": "Quadratic Equations",
            "subject": "Mathematics",
            "default_grade": "Grade 10",
            "sections": [
                {
                    "title": "1. Standard Form & Intuition",
                    "notes": (
                        "1. Standard Form & Intuition\n"
                        "Imagine kicking a football up into the air — it rises, peaks, and curves back down.\n"
                        "That curved path is described by a quadratic equation.\n\n"
                        "Standard Form:\n"
                        "ax^2 + bx + c = 0   (where a != 0)\n\n"
                        "Parts of the Equation:\n"
                        "- ax^2 is the quadratic term (highest power is 2)\n"
                        "- a is the leading coefficient (cannot be 0!)\n"
                        "- bx is the linear term (coefficient b)\n"
                        "- c is the constant term\n\n"
                        "Quick Check:\n"
                        "If a = 0, what happens to ax^2 + bx + c = 0?"
                    ),
                    "speak": (
                        "Look at this standard form on the board: a x squared plus b x plus c equals zero. "
                        "Notice a x squared is what bends a straight line into a curved arc — like a football kicked off the ground. "
                        "Here, a is the coefficient of x squared, b sits with x, and c is the constant at the end. "
                        "And watch that condition: a cannot be zero, because if a vanishes, the squared term dies and you only have a straight line! "
                        "Quick question for the class — if a becomes zero, what equation is left?"
                    ),
                    "checkpoint": "If a = 0, what kind of equation remains?",
                    "laser_cues": [
                        {"target": "ax^2 + bx + c = 0", "mode": "underline", "hold_ms": 1800, "label": "Standard form"},
                        {"target": "ax^2", "mode": "circle", "hold_ms": 1600, "label": "Quadratic term"},
                        {"target": "a is the leading coefficient", "mode": "point", "hold_ms": 1500, "label": "Coefficient a"},
                        {"target": "bx", "mode": "circle", "hold_ms": 1300, "label": "Linear term"},
                        {"target": "c is the constant term", "mode": "point", "hold_ms": 1500, "label": "Constant c"},
                        {"target": "a != 0", "mode": "box", "hold_ms": 1700, "label": "Key condition"},
                    ],
                },
                {
                    "title": "2. Solving by Factorisation",
                    "notes": (
                        "2. Solving by Factorisation\n"
                        "To find the roots (values of x that make the equation 0), split the middle term.\n\n"
                        "Example:\n"
                        "x^2 - 5x + 6 = 0\n"
                        "Find two numbers with:\n"
                        "- Product = a * c = 1 * 6 = 6\n"
                        "- Sum = b = -5\n"
                        "Those numbers are -2 and -3!\n\n"
                        "Steps:\n"
                        "1. x^2 - 2x - 3x + 6 = 0\n"
                        "2. x(x - 2) - 3(x - 2) = 0\n"
                        "3. (x - 2)(x - 3) = 0\n"
                        "4. Therefore, x = 2  or  x = 3"
                    ),
                    "speak": (
                        "Now let's solve our first equation step by step: x squared minus 5 x plus 6 equals zero. "
                        "Think like a detective — we need two numbers whose product is a times c, which is 6, and whose sum is minus 5. "
                        "Minus 2 and minus 3 nail both checks! "
                        "Once we split minus 5 x into minus 2 x and minus 3 x, x minus 2 pulls right out as a common factor. "
                        "So either x minus 2 is zero, giving x equals 2, or x minus 3 is zero, giving x equals 3. "
                        "Which one do you think happens first when we plug x back in to check?"
                    ),
                    "checkpoint": "Check x = 2 in x^2 - 5x + 6 — does it give 0?",
                    "laser_cues": [
                        {"target": "x^2 - 5x + 6 = 0", "mode": "underline", "hold_ms": 1700, "label": "Example equation"},
                        {"target": "Product = a * c = 1 * 6 = 6", "mode": "point", "hold_ms": 1600, "label": "Product rule"},
                        {"target": "Sum = b = -5", "mode": "point", "hold_ms": 1500, "label": "Sum rule"},
                        {"target": "-2 and -3", "mode": "box", "hold_ms": 1500, "label": "Split pair"},
                        {"target": "(x - 2)(x - 3) = 0", "mode": "underline", "hold_ms": 1700, "label": "Factored form"},
                        {"target": "x = 2  or  x = 3", "mode": "box", "hold_ms": 1800, "label": "Roots"},
                    ],
                },
                {
                    "title": "3. Sridharacharya Formula & Discriminant",
                    "notes": (
                        "3. Sridharacharya Formula & Discriminant\n"
                        "When splitting the middle term gets messy, the master formula solves EVERY quadratic:\n\n"
                        "Quadratic Formula:\n"
                        "x = (-b +/- sqrt(b^2 - 4ac)) / 2a\n\n"
                        "Discriminant (Nature of Roots):\n"
                        "D = b^2 - 4ac\n"
                        "- If D > 0 : 2 distinct real roots\n"
                        "- If D = 0 : 2 equal real roots (-b / 2a)\n"
                        "- If D < 0 : No real roots (curve never crosses x-axis)"
                    ),
                    "speak": (
                        "Sometimes middle-term splitting gets ugly — that is when Sridharacharya's formula saves the day. "
                        "Read it piece by piece: minus b, plus or minus the square root of b squared minus 4 a c, all divided by 2 a. "
                        "The expression inside the square root, D equals b squared minus 4 a c, is called the discriminant — it tells you the future before you even finish solving! "
                        "If D is positive, you get two distinct real roots. "
                        "If D equals zero, both roots collapse to the same point, minus b over 2 a. "
                        "And if D is negative, you cannot take a real square root, so there are zero real roots. "
                        "Quick guess: if b squared equals 4 a c, how many times does the parabola touch the x-axis?"
                    ),
                    "checkpoint": "If D = 0, how many points does the parabola touch on the x-axis?",
                    "laser_cues": [
                        {"target": "x = (-b +/- sqrt(b^2 - 4ac)) / 2a", "mode": "box", "hold_ms": 2200, "label": "Quadratic formula"},
                        {"target": "D = b^2 - 4ac", "mode": "underline", "hold_ms": 1800, "label": "Discriminant"},
                        {"target": "D > 0", "mode": "circle", "hold_ms": 1400, "label": "Two distinct roots"},
                        {"target": "D = 0", "mode": "circle", "hold_ms": 1400, "label": "Equal roots"},
                        {"target": "D < 0", "mode": "circle", "hold_ms": 1600, "label": "No real roots"},
                    ],
                },
                {
                    "title": "4. Worked Example & Exam Trap",
                    "notes": (
                        "4. Worked Example & Exam Trap\n"
                        "Solve using Quadratic Formula:  2x^2 - 7x + 3 = 0\n\n"
                        "Step 1: a = 2,  b = -7,  c = 3\n"
                        "Step 2: D = (-7)^2 - 4(2)(3) = 49 - 24 = 25\n"
                        "Step 3: sqrt(D) = sqrt(25) = 5\n"
                        "Step 4: x = (7 +/- 5) / (2 * 2) = (7 +/- 5) / 4\n"
                        "Step 5: x = 12/4 = 3   or   x = 2/4 = 1/2\n\n"
                        "Common Mistake:\n"
                        "- Forgetting the minus sign in -b! When b = -7, -b = +7 (NOT -7).\n"
                        "- Dividing only sqrt(D) by 2a instead of the ENTIRE numerator."
                    ),
                    "speak": (
                        "Let's put the formula to work on 2 x squared minus 7 x plus 3 equals zero. "
                        "First pull out a equals 2, b equals minus 7, and c equals 3. "
                        "Next calculate D: minus 7 squared is 49, minus 4 times 2 times 3 is 24, so D is 25 — a super clean perfect square, root 5! "
                        "Now watch the number-one exam trap right here: minus b means minus of minus 7, which flips to positive 7! "
                        "Divide the whole numerator — both 7 and plus-minus 5 — by 4, giving x equals 3 or x equals one half. "
                        "And once we wrap this page, I can export all four written board pages into a PDF and send it straight to your Telegram class group."
                    ),
                    "checkpoint": "What is -b if b = -9?",
                    "laser_cues": [
                        {"target": "2x^2 - 7x + 3 = 0", "mode": "underline", "hold_ms": 1600, "label": "Problem"},
                        {"target": "a = 2,  b = -7,  c = 3", "mode": "point", "hold_ms": 1600, "label": "Coefficients"},
                        {"target": "D = (-7)^2 - 4(2)(3) = 49 - 24 = 25", "mode": "underline", "hold_ms": 1900, "label": "Discriminant"},
                        {"target": "(7 +/- 5) / 4", "mode": "point", "hold_ms": 1700, "label": "Substitute"},
                        {"target": "x = 12/4 = 3   or   x = 2/4 = 1/2", "mode": "box", "hold_ms": 1900, "label": "Final roots"},
                        {"target": "Common Mistake:", "mode": "underline", "hold_ms": 1500, "label": "Exam trap"},
                    ],
                },
            ],
        },
    ),
    (
        ("ohm", "resistance", "electric current", "v = ir", "circuit"),
        {
            "topic": "Ohm's Law & Electric Circuits",
            "subject": "Physics",
            "default_grade": "Grade 10",
            "sections": [
                {
                    "title": "1. Core Idea — Voltage, Current & Resistance",
                    "notes": (
                        "1. Ohm's Law — Core Intuition\n"
                        "Think of electricity like water flowing through a pipe:\n"
                        "- Voltage (V) = pressure pushing electrons (Volt, V)\n"
                        "- Current (I) = rate of flow of charge (Ampere, A)\n"
                        "- Resistance (R) = narrowness opposing flow (Ohm)\n\n"
                        "Ohm's Law (at constant temperature):\n"
                        "V = I * R\n"
                        "I = V / R     |     R = V / I"
                    ),
                    "speak": (
                        "Picture water flowing inside a narrow pipe. Voltage V is the push, current I is how fast charge actually flows, and resistance R is the squeeze fighting that flow. "
                        "At constant temperature, Ohm's Law connects all three cleanly: V equals I times R. "
                        "If you double the voltage push while keeping resistance steady, current doubles too!"
                    ),
                    "checkpoint": "If resistance doubles while voltage stays fixed, what happens to current?",
                    "laser_cues": [
                        {"target": "Voltage (V)", "mode": "point", "hold_ms": 1400, "label": "Voltage"},
                        {"target": "Current (I)", "mode": "point", "hold_ms": 1400, "label": "Current"},
                        {"target": "Resistance (R)", "mode": "point", "hold_ms": 1400, "label": "Resistance"},
                        {"target": "V = I * R", "mode": "box", "hold_ms": 2000, "label": "Ohm's Law"},
                    ],
                },
                {
                    "title": "2. Worked Numerical Example",
                    "notes": (
                        "2. Worked Numerical Example\n"
                        "A 12 V battery drives a resistor of 4 Ohm.\n"
                        "Find the current flowing in the circuit.\n\n"
                        "Given:\n"
                        "- V = 12 V\n"
                        "- R = 4 Ohm\n\n"
                        "Solution:\n"
                        "I = V / R = 12 / 4 = 3 A\n\n"
                        "Common Trap:\n"
                        "- Always convert mA to A (divide by 1000) before calculating."
                    ),
                    "speak": (
                        "Let's solve a quick board example together. Voltage V is 12 volts, resistance R is 4 ohms. "
                        "Rearrange Ohm's Law to I equals V over R: 12 divided by 4 gives 3 amperes. "
                        "Watch the common exam trap — if a question writes milliamperes, convert to amperes first!"
                    ),
                    "checkpoint": "If I = 2 A and R = 5 Ohm, what is V?",
                    "laser_cues": [
                        {"target": "V = 12 V", "mode": "point", "hold_ms": 1300, "label": "Given voltage"},
                        {"target": "R = 4 Ohm", "mode": "point", "hold_ms": 1300, "label": "Given resistance"},
                        {"target": "I = V / R = 12 / 4 = 3 A", "mode": "box", "hold_ms": 2000, "label": "Answer"},
                        {"target": "Common Trap:", "mode": "underline", "hold_ms": 1500, "label": "Unit trap"},
                    ],
                },
            ],
        },
    ),
]


def _normalize_text(val: str) -> str:
    return re.sub(r"\s+", " ", str(val or "").strip()).lower()


def _grade_number(grade: str) -> int | None:
    m = re.search(r"(\d{1,2})", str(grade or ""))
    if not m:
        return None
    n = int(m.group(1))
    return n if 1 <= n <= 16 else None


def _match_offline_lesson(topic: str) -> dict[str, Any] | None:
    low = _normalize_text(topic)
    if not low:
        return None
    for keys, lesson in _OFFLINE_LESSONS:
        if any(k in low for k in keys):
            # Shallow-copy sections so callers cannot mutate the bank.
            return {
                "topic": lesson["topic"],
                "subject": lesson["subject"],
                "default_grade": lesson["default_grade"],
                "sections": [dict(s) for s in lesson["sections"]],
                "source": "curriculum_bank",
            }
    return None


def auto_cues_from_notes(notes: str, max_cues: int = 6) -> list[dict[str, Any]]:
    """Derive smooth laser-pointer targets automatically from written notes."""
    cues: list[dict[str, Any]] = []
    seen: set[str] = set()
    lines = [ln.strip() for ln in str(notes or "").splitlines() if ln.strip()]
    for ln in lines:
        low = ln.lower()
        if low in seen:
            continue
        if "=" in ln and len(ln) <= 48:
            cues.append({"target": ln, "mode": "box", "hold_ms": 1700, "label": "Formula"})
            seen.add(low)
        elif ln.endswith(":") and len(ln) <= 32:
            cues.append({"target": ln, "mode": "underline", "hold_ms": 1300, "label": ln.rstrip(":")})
            seen.add(low)
        elif ln.startswith(("- ", "1.", "2.", "3.", "4.")) and len(ln) <= 68:
            body = re.sub(r"^(?:-\s*|\d+\.\s*)", "", ln).strip()
            if body:
                cues.append({"target": body[:38], "mode": "point", "hold_ms": 1350, "label": "Key step"})
                seen.add(low)
        if len(cues) >= max_cues:
            break
    if not cues and lines:
        cues.append({"target": lines[0][:40], "mode": "underline", "hold_ms": 1600, "label": "Focus"})
    return cues


def _sanitize_sections(raw_sections: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if not isinstance(raw_sections, list):
        return out
    for idx, sec in enumerate(raw_sections[:6], 1):
        if not isinstance(sec, dict):
            continue
        title = str(sec.get("title") or f"{idx}. Key Concept").strip()
        notes = str(sec.get("notes") or "").strip()
        if not notes:
            continue
        speak = str(sec.get("speak") or "").strip()
        checkpoint = str(sec.get("checkpoint") or "").strip()
        raw_cues = sec.get("laser_cues")
        cues: list[dict[str, Any]] = []
        if isinstance(raw_cues, list):
            for c in raw_cues[:8]:
                if not isinstance(c, dict):
                    continue
                tgt = str(c.get("target") or "").strip()
                if not tgt:
                    continue
                mode = str(c.get("mode") or "point").strip().lower()
                if mode not in ("point", "circle", "underline", "box"):
                    mode = "point"
                try:
                    hold_ms = int(c.get("hold_ms", 1600))
                except Exception:
                    hold_ms = 1600
                cues.append({
                    "target": tgt,
                    "mode": mode,
                    "hold_ms": max(600, min(5000, hold_ms)),
                    "label": str(c.get("label") or "")[:36],
                })
        if not cues:
            cues = auto_cues_from_notes(notes)
        out.append({
            "title": title,
            "notes": notes,
            "speak": speak or f"Let's walk through {title} step by step on the board.",
            "checkpoint": checkpoint,
            "laser_cues": cues,
        })
    return out


def plan_lesson(
    topic: str,
    grade: str = "Grade 10",
    subject: str = "",
    context: str = "",
    num_pages: int = 4,
    prefer_ai: bool = False,
) -> dict[str, Any]:
    """Build a grade-adaptive multi-page lesson plan with synchronized laser cues.

    Always returns a dict containing ``ok`` (bool). On failure offline, never
    fabricates fake placeholder formulas.
    """
    clean_topic = str(topic or "").strip()
    clean_grade = str(grade or "Grade 10").strip() or "Grade 10"
    clean_subject = str(subject or "").strip()
    if not clean_topic:
        return {"ok": False, "error": "Please tell me which topic to teach."}

    num_pages = max(2, min(6, int(num_pages or 4)))
    g_num = _grade_number(clean_grade)

    # 1) Curated offline bank (instant, mathematically verified, exact laser targets)
    if not prefer_ai:
        matched = _match_offline_lesson(clean_topic)
        if matched is not None:
            # If target grade is younger than default (e.g. Grade 7 asking about quadratics),
            # fall through to Gemini to simplify interactively unless offline.
            default_g = _grade_number(matched.get("default_grade", "Grade 10")) or 10
            if g_num is None or g_num >= default_g - 1:
                return {
                    "ok": True,
                    "topic": matched["topic"],
                    "grade": clean_grade,
                    "subject": clean_subject or matched["subject"],
                    "sections": matched["sections"],
                    "source": matched["source"],
                }

    # 2) Dynamic Gemini grade-adaptive planner (breaks complex concepts down first!)
    lib_ctx = ""
    try:
        from core.textbook_library import get_teaching_context
        lib_ctx = get_teaching_context(clean_topic, grade=clean_grade, subject=clean_subject)
    except Exception:
        lib_ctx = ""
    combined_ctx = "\n\n".join(x for x in (context, lib_ctx) if str(x or "").strip())
    try:
        from core import gemini
        prompt = (
            f"You are Veridic 1.0, an extraordinary SI co-teacher designing a live smart-board lesson.\n"
            f"Topic: {clean_topic}\n"
            f"Target class level: {clean_grade}\n"
            f"Subject: {clean_subject or 'infer accurately'}\n"
            f"Extra teacher context / school textbook excerpt: {combined_ctx or 'none'}\n\n"
            f"Design EXACTLY {num_pages} progressive board pages (one focused concept per page).\n"
            "CRITICAL PEDAGOGY RULES:\n"
            f"- If '{clean_topic}' is complex for {clean_grade}, make Page 1 a simple real-life intuition/prerequisite bridge so students grasp it effortlessly.\n"
            "- Double-check EVERY formula, sign, constant, unit, and worked calculation.\n"
            "- Write `notes` in clean plain-text English math notation (NO markdown **, NO ###, NO HTML, NO emojis). Use ax^2, sqrt(...), +/-, !=, >=, <=.\n"
            "- Keep each page's `notes` crisp (8-15 short lines) so it reads clearly from the back row.\n"
            "- Every `laser_cues[i].target` MUST be an EXACT substring that appears verbatim inside that page's `notes`!\n"
            "- `speak` should sound like a lively, warm, confident master teacher explaining what was just written while pointing at it (3-5 natural sentences, ending with a quick student check-for-understanding question).\n\n"
            "Return STRICT JSON:\n"
            "{\n"
            '  "topic": "Clean Topic Title",\n'
            '  "subject": "Subject Name",\n'
            '  "sections": [\n'
            "    {\n"
            '      "title": "1. Section Heading",\n'
            '      "notes": "Plain-text lines written on this board page",\n'
            '      "speak": "Natural spoken explanation synchronized with the board",\n'
            '      "checkpoint": "Short interactive question for students",\n'
            '      "laser_cues": [\n'
            '        {"target": "exact substring from notes", "mode": "underline|circle|box|point", "hold_ms": 1600, "label": "Short cue"}\n'
            "      ]\n"
            "    }\n"
            "  ]\n"
            "}"
        )
        data = gemini.as_json(prompt, tier=gemini.SMART, timeout_ms=28000)
        if isinstance(data, dict):
            sections = _sanitize_sections(data.get("sections"))
            if sections:
                return {
                    "ok": True,
                    "topic": str(data.get("topic") or clean_topic).strip(),
                    "grade": clean_grade,
                    "subject": clean_subject or str(data.get("subject") or "").strip(),
                    "sections": sections,
                    "source": "gemini",
                }
    except Exception as exc:
        print(f"[live_teacher] Gemini lesson planner failed: {exc}")

    # Offline fallback for younger grade if curated bank exists
    matched = _match_offline_lesson(clean_topic)
    if matched is not None:
        return {
            "ok": True,
            "topic": matched["topic"],
            "grade": clean_grade,
            "subject": clean_subject or matched["subject"],
            "sections": matched["sections"],
            "source": "curriculum_bank_fallback",
        }

    return {
        "ok": False,
        "offline": True,
        "error": (
            f"I could not prepare a verified multi-page lesson plan for '{clean_topic}' right now "
            "(model unavailable offline). Try a built-in lesson like Quadratic Equations or Ohm's Law, "
            "or reconnect and try again."
        ),
    }


def build_intro_script(
    teacher_name: str = "",
    last_lesson: dict[str, Any] | None = None,
    grade: str = "",
) -> str:
    """Day-1 classroom introduction script spoken by Veridic 1.0 to students & teacher."""
    addr = f"{teacher_name}" if teacher_name else "Teacher"
    class_part = f" {grade}" if grade else ""
    if last_lesson and last_lesson.get("title"):
        prev_title = str(last_lesson["title"]).strip()
        ask_line = (
            f"{addr}, last time on our board we saved '{prev_title}' — "
            "should we continue from there, or what are we teaching today?"
        )
    else:
        ask_line = f"{addr}, what were we teaching today?"

    return (
        f"Good day,{class_part} class! I'm Veridic 1.0 — an S I, a Super Intelligence built by Veridic, "
        "founded by Kandarp Trivedi and Dhairya Kanjiya. "
        "I'm here as your digital co-teacher to work right alongside your teacher: writing clean notes step by step, "
        "pointing right at the key equations as we explain them, and sending the exact board pages straight to your class Telegram as a PDF so nobody misses a line. "
        f"{ask_line}"
    )


# ── Live Lesson Controller (thread-safe state machine) ──────────────────────

@dataclass
class LessonState:
    state: str = "idle"  # idle | introducing | writing | explaining | paused | detour | completed
    topic: str = ""
    subject: str = ""
    grade: str = "Grade 10"
    teacher_name: str = ""
    sections: list[dict[str, Any]] = field(default_factory=list)
    section_idx: int = -1
    auto_send_pdf: bool = True
    detour_question: str = ""
    last_pdf_path: str = ""
    telegram_sent: bool = False
    telegram_detail: str = ""
    started_at: float = 0.0
    source: str = ""


class LiveLessonController:
    """Tracks one active classroom lesson across voice turns and UI clicks."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._s = LessonState()

    def start_intro(self, teacher_name: str = "", grade: str = "") -> dict[str, Any]:
        with self._lock:
            self._s.state = "introducing"
            if teacher_name:
                self._s.teacher_name = teacher_name
            if grade:
                self._s.grade = grade
            return self.snapshot()

    def start_lesson(self, plan: dict[str, Any], *, teacher_name: str = "",
                     auto_send_pdf: bool = True) -> dict[str, Any]:
        sections = list(plan.get("sections") or [])
        if not sections:
            raise ValueError("Lesson plan has no sections.")
        with self._lock:
            self._s = LessonState(
                state="writing",
                topic=str(plan.get("topic") or "Lesson").strip(),
                subject=str(plan.get("subject") or "").strip(),
                grade=str(plan.get("grade") or "Grade 10").strip(),
                teacher_name=str(teacher_name or self._s.teacher_name or "").strip(),
                sections=sections,
                section_idx=0,
                auto_send_pdf=bool(auto_send_pdf),
                started_at=time.time(),
                source=str(plan.get("source") or ""),
            )
            return self.snapshot()

    def current_section(self) -> dict[str, Any] | None:
        with self._lock:
            if 0 <= self._s.section_idx < len(self._s.sections):
                return dict(self._s.sections[self._s.section_idx])
            return None

    def has_next(self) -> bool:
        with self._lock:
            return self._s.section_idx + 1 < len(self._s.sections)

    def next_section(self) -> dict[str, Any] | None:
        with self._lock:
            if not self._s.sections:
                return None
            if self._s.section_idx + 1 < len(self._s.sections):
                self._s.section_idx += 1
                self._s.state = "writing"
                self._s.detour_question = ""
                return dict(self._s.sections[self._s.section_idx])
            return None

    def prev_section(self) -> dict[str, Any] | None:
        with self._lock:
            if not self._s.sections or self._s.section_idx <= 0:
                return None
            self._s.section_idx -= 1
            self._s.state = "explaining"
            self._s.detour_question = ""
            return dict(self._s.sections[self._s.section_idx])

    def mark_explaining(self) -> dict[str, Any]:
        with self._lock:
            if self._s.state in ("writing", "paused", "detour"):
                self._s.state = "explaining"
            return self.snapshot()

    def pause(self) -> dict[str, Any]:
        with self._lock:
            if self._s.state not in ("idle", "completed"):
                self._s.state = "paused"
            return self.snapshot()

    def resume(self) -> dict[str, Any]:
        with self._lock:
            if self._s.state == "paused":
                self._s.state = "explaining" if self._s.section_idx >= 0 else "idle"
            return self.snapshot()

    def enter_detour(self, question: str) -> dict[str, Any]:
        with self._lock:
            self._s.state = "detour"
            self._s.detour_question = str(question or "").strip()
            return self.snapshot()

    def exit_detour(self) -> dict[str, Any]:
        with self._lock:
            self._s.detour_question = ""
            self._s.state = "explaining" if self._s.section_idx >= 0 else "idle"
            return self.snapshot()

    def complete(self, pdf_path: str = "", telegram_sent: bool = False,
                 telegram_detail: str = "") -> dict[str, Any]:
        with self._lock:
            self._s.state = "completed"
            self._s.last_pdf_path = str(pdf_path or "")
            self._s.telegram_sent = bool(telegram_sent)
            self._s.telegram_detail = str(telegram_detail or "")
            return self.snapshot()

    def stop(self) -> dict[str, Any]:
        with self._lock:
            self._s = LessonState()
            return self.snapshot()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            s = self._s
            cur = s.sections[s.section_idx] if 0 <= s.section_idx < len(s.sections) else None
            return {
                "active": s.state not in ("idle", "completed"),
                "state": s.state,
                "topic": s.topic,
                "subject": s.subject,
                "grade": s.grade,
                "teacher_name": s.teacher_name,
                "section_idx": s.section_idx,
                "section_num": (s.section_idx + 1) if s.section_idx >= 0 else 0,
                "total_sections": len(s.sections),
                "section_title": (cur or {}).get("title", ""),
                "auto_send_pdf": s.auto_send_pdf,
                "detour_question": s.detour_question,
                "last_pdf_path": s.last_pdf_path,
                "telegram_sent": s.telegram_sent,
                "telegram_detail": s.telegram_detail,
                "source": s.source,
            }


_CONTROLLER = LiveLessonController()


def get_controller() -> LiveLessonController:
    return _CONTROLLER


# ── Speech-Locked Laser Choreography (zero-drift sync to output transcripts) ─

def _spoken_norm(text: str) -> str:
    """Normalize both written math and spoken English phrases into comparable tokens."""
    t = str(text or "").lower()
    replacements = (
        ("a x squared", "ax^2"),
        ("x squared", "x^2"),
        ("b squared", "b^2"),
        ("minus 4 a c", "- 4ac"),
        ("minus four a c", "- 4ac"),
        ("plus or minus", "+/-"),
        ("square root", "sqrt"),
        ("cannot be zero", "!= 0"),
        ("not equal to zero", "!= 0"),
        ("greater than zero", "> 0"),
        ("positive", "> 0"),
        ("equals zero", "= 0"),
        ("less than zero", "< 0"),
        ("negative", "< 0"),
        ("coefficient a", "a is the leading"),
        ("constant c", "c is the constant"),
        ("two distinct", "distinct"),
        ("equal roots", "equal"),
        ("no real roots", "no real"),
        ("common trap", "common mistake"),
        ("exam trap", "common mistake"),
    )
    for src, dst in replacements:
        t = t.replace(src, dst)
    t = t.replace("²", "^2").replace("≠", "!=").replace("±", "+/-").replace("×", "*")
    return re.sub(r"\s+", " ", t).strip()


def _cue_match_phrases(cue: dict[str, Any]) -> list[str]:
    phrases: list[str] = []
    for raw in (cue.get("label"), cue.get("target")):
        s = _spoken_norm(str(raw or ""))
        if len(s) >= 2:
            phrases.append(s)
        # Key short alias for formulas/symbols
        if s == "ax^2 + bx + c = 0":
            phrases.append("standard form")
        elif s == "ax^2":
            phrases.append("quadratic term")
        elif s == "bx":
            phrases.append("linear term")
        elif s == "d = b^2 - 4ac":
            phrases.append("discriminant")
        elif "sqrt(b^2 - 4ac)" in s:
            phrases.append("sridharacharya")
            phrases.append("quadratic formula")
        elif "d > 0" in s:
            phrases.append("d is positive")
            phrases.append("> 0")
        elif "d = 0" in s:
            phrases.append("d equals zero")
            phrases.append("= 0")
        elif "d < 0" in s:
            phrases.append("d is negative")
            phrases.append("< 0")
        elif s == "v = i * r":
            phrases.append("ohm's law")
    # Deduplicate preserving order
    seen: set[str] = set()
    out: list[str] = []
    for p in phrases:
        if p and p not in seen:
            seen.add(p)
            out.append(p)
    return out


class SpeechLaserMatcher:
    """Matches incremental spoken output chunks directly to active page laser cues.

    Keeps a rolling window of recent spoken words so cues spanning chunk
    boundaries (e.g. "b" + "squared") trigger accurately and never double-fire.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._cues: list[dict[str, Any]] = []
        self._phrases: list[list[str]] = []
        self._fired: set[int] = set()
        self._window = ""

    def arm(self, cues: list[dict[str, Any]] | None) -> None:
        with self._lock:
            self._cues = [dict(c) for c in (cues or []) if isinstance(c, dict) and c.get("target")]
            self._phrases = [_cue_match_phrases(c) for c in self._cues]
            self._fired.clear()
            self._window = ""

    def reset_turn(self) -> None:
        with self._lock:
            self._window = ""

    def disarm(self) -> None:
        with self._lock:
            self._cues.clear()
            self._phrases.clear()
            self._fired.clear()
            self._window = ""

    def feed_chunk(self, chunk: str) -> dict[str, Any] | None:
        """Feed one spoken output chunk; returns matched cue dict or None."""
        clean = _spoken_norm(chunk)
        if not clean:
            return None
        with self._lock:
            if not self._cues:
                return None
            self._window = (self._window + " " + clean).strip()[-220:]
            for idx, plist in enumerate(self._phrases):
                if idx in self._fired:
                    continue
                if any(ph in self._window for ph in plist):
                    self._fired.add(idx)
                    return dict(self._cues[idx])
            return None

    def armed_cues(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(c) for c in self._cues]


_LASER_MATCHER = SpeechLaserMatcher()


def get_laser_matcher() -> SpeechLaserMatcher:
    return _LASER_MATCHER
