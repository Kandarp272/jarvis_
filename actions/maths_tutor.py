"""Veridic 1.0 Action: CBSE Class 10 NCERT Mathematics Specialist & Problem Solver.

Trained on all 14 official NCERT Class 10 textbook chapters:
  Ch 1: Real Numbers
  Ch 2: Polynomials
  Ch 3: Pair of Linear Equations in Two Variables
  Ch 4: Quadratic Equations
  Ch 5: Arithmetic Progressions (AP)
  Ch 6: Triangles (Similar Triangles & BPT)
  Ch 7: Coordinate Geometry
  Ch 8: Introduction to Trigonometry
  Ch 9: Some Applications of Trigonometry (Heights & Distances)
  Ch 10: Circles & Tangents
  Ch 11: Areas Related to Circles
  Ch 12: Surface Areas and Volumes
  Ch 13: Statistics (Mean, Median, Mode)
  Ch 14: Probability

Provides:
- Step-by-step problem solving following NCERT marking schemes
- Instant theorem lookup & proofs (Thales / BPT, Tangents, Fundamental Theorem)
- Master formula cards & chapter-wise revision summaries
- HUD content panel display for classroom presentation
"""
from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from core import gemini
from core.maths_engine import CHAPTER_METADATA, get_maths_engine


def _log(msg: str, player=None) -> None:
    try:
        print(f"[MathsTutor] {msg}")
    except UnicodeEncodeError:
        print(("[MathsTutor] " + msg).encode("ascii", "replace").decode("ascii"))
    if player:
        try:
            player.write_log(f"VERIDIC: {msg}")
        except Exception:
            pass


def _clean_speech(text: str) -> str:
    """Removes markdown artifacts and prepares text for speech."""
    t = re.sub(r"\*\*(.+?)\*\*", r"\1", text or "")
    t = t.replace("***", "---")
    t = re.sub(r"[#*_`]", "", t)
    lines = []
    for ln in t.split("\n"):
        s = ln.strip()
        if s.startswith("- ") or s.startswith("* "):
            lines.append("• " + s[2:].strip())
        else:
            lines.append(ln)
    return "\n".join(lines).strip()


def maths_tutor(parameters: dict, player=None) -> str:
    """Solves, explains, and summarizes Class 10 CBSE/NCERT Mathematics topics."""
    raw_action = str(parameters.get("action", "explain") or "explain").strip().lower()
    raw_chapter = parameters.get("chapter", "")
    query = str(parameters.get("query", "") or "").strip()

    engine = get_maths_engine()
    cnum = engine.resolve_chapter_number(raw_chapter) or engine.resolve_chapter_number(query)

    # 1. Action: List all 14 Chapters
    if raw_action in ("list_chapters", "list", "all_chapters"):
        lines = ["📚 NCERT Class 10 Mathematics — Complete Curriculum (14 Chapters):"]
        for num, meta in sorted(CHAPTER_METADATA.items()):
            lines.append(f"  Ch {num:2d}: {meta['title']}")
        result_text = "\n".join(lines)
        if player and hasattr(player, "show_content"):
            player.show_content("NCERT Class 10 Maths — All Chapters", result_text)
        return "NCERT Class 10 Maths includes 14 chapters: Real Numbers, Polynomials, Linear Equations, Quadratic Equations, AP, Triangles, Coordinate Geometry, Trigonometry, Heights and Distances, Circles, Areas Related to Circles, Surface Areas and Volumes, Statistics, and Probability, Sir."

    # 2. Action: Chapter Summary or Formulas
    if raw_action in ("summary", "formula") or (not query and cnum):
        if not cnum:
            cnum = 1
        summary = engine.get_chapter_summary(cnum)
        title = summary.get("title", f"Chapter {cnum}")
        formulas = summary.get("formulas", [])
        theorems = summary.get("theorems", [])
        concepts = summary.get("concepts", [])

        hud_lines = [f"# Chapter {cnum}: {title} (NCERT Class 10)", "\n### Key Concepts:"]
        for c in concepts:
            hud_lines.append(f"- {c}")

        if formulas:
            hud_lines.append("\n### Master Formulas:")
            for f in formulas:
                hud_lines.append(f"- {f}")

        if theorems:
            hud_lines.append("\n### Key Theorems:")
            for th in theorems:
                hud_lines.append(f"- {th}")

        hud_content = "\n".join(hud_lines)
        if player and hasattr(player, "show_content"):
            player.show_content(f"Ch {cnum}: {title} — Master Formula & Notes", hud_content)

        formula_str = "; ".join(formulas[:3])
        return f"Sir, here are the master formulas and theorems for Chapter {cnum}, {title}: {formula_str}."

    # 3. Action: Explain Concept / Solve Problem
    # Search local textbook index for authentic NCERT grounding
    curriculum_matches = engine.search_curriculum(query, chapter_num=cnum, top_k=4)
    grounding_parts = []
    if cnum:
        meta = CHAPTER_METADATA.get(cnum, {})
        grounding_parts.append(f"Chapter: {cnum} ({meta.get('title', '')})")
    for m in curriculum_matches:
        grounding_parts.append(f"[{m.get('type')}] Ch {m.get('chapter')} ({m.get('chapter_title')}): {m.get('content')}")

    grounding_text = "\n".join(grounding_parts)

    system_prompt = (
        "You are Veridic 1.0, an expert CBSE / NCERT Class 10 Mathematics Master Teacher and Classroom Mentor.\n"
        "You teach concepts, prove theorems, and solve problems strictly based on the official 14-chapter NCERT textbook.\n"
        "Teach like a world-class Indian educator (engaging Kota/Khan Academy style, fluent Hinglish or English matching student query).\n\n"
        "FORMAT YOUR RESPONSE EXACTLY INTO TWO LABELED BLOCKS:\n\n"
        "[BLACKBOARD]\n"
        "# 🏫 NCERT CLASS 10 MATHEMATICS | CLASSROOM BLACKBOARD\n"
        "## 📌 TOPIC: <Topic & Chapter Name>\n\n"
        "### 💡 1. CORE INTUITION & REAL-WORLD CONCEPT\n"
        "<Intuitive explanation of what this concept actually is in plain words>\n\n"
        "### 📐 2. OFFICIAL NCERT FORMULA / THEOREM STATEMENT\n"
        "<Official statement, standard form, variable definitions in clean Unicode>\n\n"
        "### 📝 3. STEP-BY-STEP DERIVATION / CBSE WORKED EXAMPLE\n"
        "<Step 1, Step 2, Step 3 with CBSE marking scheme logic>\n\n"
        "### ⚠️ 4. CBSE BOARD EXAM TRAPS & TIPS\n"
        "<Common errors made by students in board exams>\n"
        "[/BLACKBOARD]\n\n"
        "[SPOKEN_LECTURE]\n"
        "<Write the exact spoken script for the teacher to speak aloud to the student.\n"
        "Spoken Teaching Guidelines:\n"
        "1. Start with the intuition hook ('Pehle intuition samjho...' or 'Think of it this way...').\n"
        "2. State the key rule/formula clearly using NATURAL SPOKEN PHONETICS (NEVER write raw LaTeX or symbols like $, \\frac, ^. Say 'b square minus 4 a c', 'root d', 'side AD divided by DB').\n"
        "3. Walk through the logic step-by-step.\n"
        "4. Keep it cohesive and engaging, around 120-180 spoken words (~45 to 60 seconds of speech).\n"
        "5. Conclude with a warm teacher checkpoint (e.g. 'Maine blackboard par full formulas aur steps note kar diye hain. Yeh part clear hua, ya ek example solve karein?').>\n"
        "[/SPOKEN_LECTURE]\n\n"
        f"NCERT TEXTBOOK GROUNDING:\n{grounding_text}\n\n"
        f"STUDENT QUERY / PROBLEM:\n{query}"
    )

    text = gemini.text(system_prompt, tier=gemini.SMART, timeout_ms=45000, default="")

    # Offline fallback if internet / API is unavailable
    if not text:
        if curriculum_matches:
            top_match = curriculum_matches[0]
            text = (
                f"[BLACKBOARD]\n"
                f"# NCERT Class 10 Reference (Chapter {top_match.get('chapter')}: {top_match.get('chapter_title')}):\n\n"
                f"{top_match.get('content')}\n"
                f"[/BLACKBOARD]\n\n"
                f"[SPOKEN_LECTURE]\n"
                f"Sir, NCERT Class 10 Chapter {top_match.get('chapter')} ke textbook notes blackboard par load kar diye hain. "
                f"Topic hai: {top_match.get('chapter_title')}. Iska specific step ya formula explain karun?\n"
                f"[/SPOKEN_LECTURE]"
            )
        else:
            text = f"Sir, for {query}, please refer to Chapter {cnum or '10'} NCERT Class 10 Mathematics."

    blackboard_text = ""
    spoken_text = ""

    bb_match = re.search(r"\[BLACKBOARD\](.*?)\[/BLACKBOARD\]", text, re.DOTALL | re.IGNORECASE)
    sp_match = re.search(r"\[SPOKEN_LECTURE\](.*?)\[/SPOKEN_LECTURE\]", text, re.DOTALL | re.IGNORECASE)

    if bb_match:
        blackboard_text = bb_match.group(1).strip()
    if sp_match:
        spoken_text = sp_match.group(1).strip()

    if not blackboard_text:
        blackboard_text = text
    if not spoken_text:
        spoken_text = _clean_speech(text)

    if player and hasattr(player, "show_content"):
        disp_title = f"MATHS 10 — {query[:30]}"
        try:
            player.show_content(disp_title, blackboard_text)
        except Exception as e:
            _log(f"show_content error: {e}")

    # Auto-log to daily study tracker
    try:
        from core.study_tracker import log_study_session
        meta = CHAPTER_METADATA.get(cnum, {}) if cnum else {}
        ch_title = f"Ch {cnum}: {meta.get('title', '')}" if cnum else "NCERT Class 10 Maths"
        log_study_session(
            subject="Mathematics (NCERT 10th)",
            chapter=ch_title,
            topic=query[:60],
            activity_type="lecture",
            duration_min=15,
        )
    except Exception:
        pass

    _log(f"Maths query answered (Ch {cnum or 'general'}).", player)
    return _clean_speech(spoken_text)[:1800]


TOOL = {
    "name": "maths_tutor",
    "description": (
        "CBSE Class 10 NCERT Mathematics Master Teacher, Specialist & Classroom Problem Solver. "
        "Trained on all 14 official Class 10 textbook chapters (Real Numbers, Polynomials, "
        "Linear Equations, Quadratic Equations, Arithmetic Progressions, Triangles, Coordinate Geometry, "
        "Trigonometry, Heights & Distances, Circles, Areas Related to Circles, Surface Areas & Volumes, "
        "Statistics, Probability). Retrieves exact theorems, NCERT formulas, proofs, and delivers "
        "interactive classroom lectures with full blackboard notes on the HUD Smart Board and natural spoken explanations. "
        "Triggered when the user asks maths doubts, formulas, theorems, proofs, or says 'maths samjhao', "
        "'ek teacher jaise samjhao', 'padhao', 'teach me', 'explain like a teacher', 'BPT theorem proof', "
        "'solve this maths problem', 'trigonometry formula', 'discriminant kya hai', 'AP ka nth term'."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "Action: 'explain' (explain concept/theorem), 'formula' (get master formulas), 'solve' (solve math problem step-by-step), 'summary' (chapter summary), 'list_chapters' (list all 14 chapters).",
                "enum": ["explain", "formula", "solve", "summary", "list_chapters"],
            },
            "chapter": {
                "type": "STRING",
                "description": "Chapter number (1 to 14) or chapter name (e.g. 'Triangles', 'Quadratic Equations', 'AP', 'Trigonometry').",
            },
            "query": {
                "type": "STRING",
                "description": "The specific math question, theorem, formula, or problem statement to explain/solve.",
            },
        },
        "required": ["query"],
    },
    "handler": maths_tutor,
}
