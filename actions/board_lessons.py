"""actions/board_lessons.py — Voice-controlled Smart Blackboard writing & lesson recall."""
from __future__ import annotations

from typing import Any

from core.board_store import format_lesson_detail, list_lessons, load_lesson

TOOL = {
    "name": "board_lessons",
    "description": (
        "Write detailed, verified classroom notes, full step-by-step derivations, and multiple worked examples "
        "directly onto the built-in Smart Blackboard in Veridic's live animated handwriting (no PDF created!), "
        "control the board (open/new_page/clear/save), or recall saved Smart Blackboard lessons "
        "(latest/list/search/read). Use this whenever the user asks to 'write on the board', 'board par likho', "
        "'explain on the blackboard', or teach a derivation/formula visually on the board. "
        "NEVER use this when the user asks for a PDF — use notes_generator for PDFs."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "enum": ["write", "open", "new_page", "clear", "save", "latest", "list", "search", "read"],
                "description": (
                    "write: open Smart Blackboard and hand-write notes live; "
                    "open/new_page/clear/save: control the built-in Smart Blackboard; "
                    "latest/list/search/read: read saved lessons from memory."
                ),
            },
            "topic": {
                "type": "STRING",
                "description": "Topic or heading for action='write' (e.g. 'Sridharacharya Formula', 'Ohm's Law').",
            },
            "content": {
                "type": "STRING",
                "description": (
                    "Optional verified notes in clean English plain-text math notation (no markdown **, no HTML, no emojis): "
                    "standard form & conditions, full step-by-step derivation, final formula, and at least 2 complete worked "
                    "examples with double-checked algebra and signs."
                ),
            },
            "subject": {
                "type": "STRING",
                "description": "Optional subject label (e.g. Mathematics, Physics, Chemistry, English).",
            },
            "grade": {
                "type": "STRING",
                "description": "Optional class/grade (e.g. Grade 10).",
            },
            "new_page": {
                "type": "BOOLEAN",
                "description": "If true, add a fresh blank page before writing.",
            },
            "query": {
                "type": "STRING",
                "description": "Search keyword, subject, topic, or grade for action='search'.",
            },
            "lesson_id": {
                "type": "STRING",
                "description": "Lesson ID for action='read'.",
            },
        },
        "required": ["action"],
    },
}


def _draft_verified_notes(topic: str) -> str:
    """Draft accurate detailed derivation + worked examples via Gemini FAST (never fake placeholders)."""
    # First check curated verified curriculum bank so common topics work accurately even offline.
    try:
        from plugins.smart_board import _match_curriculum_topic
        matched = _match_curriculum_topic(topic)
    except Exception:
        matched = None

    try:
        from core import gemini
        prompt = (
            f"Write accurate, verified classroom blackboard notes in clean English math notation for: '{topic}'.\n"
            "Rules:\n"
            "- Double-check EVERY formula, sign, algebra step, constant, and numerical answer carefully.\n"
            "- Plain text only (no markdown **, no HTML, no emojis). Use ax^2, sqrt(...), +/-, !=, >=, <=.\n"
            "- Include ALL of these clearly:\n"
            "  1. Heading, standard form/definition, and conditions.\n"
            "  2. Full step-by-step proof or derivation (show each algebraic step clearly).\n"
            "  3. Final formula(s).\n"
            "  4. Two complete worked examples (Example 1 & Example 2) with verified final answers.\n"
            "  5. One short common mistake to avoid."
        )
        ans = gemini.text(prompt, tier=gemini.FAST, timeout_ms=20000)
        if ans and ans.strip():
            return ans.strip()
    except Exception:
        pass

    if matched:
        lines: list[str] = []
        for x in (matched.get("intuition") or [])[:2]:
            lines.append(str(x).lstrip("- "))
        for f in (matched.get("formulas") or [])[:4]:
            lines.append(str(f))
        for s in (matched.get("steps") or [])[:2]:
            lines.append(str(s))
        return "\n".join(lines).strip()

    return ""


def execute(parameters: dict[str, Any] | None = None, player=None, **_kw) -> str:
    params = parameters or {}
    action = str(params.get("action") or "latest").strip().lower()

    if action in ("open", "new_page", "clear", "save"):
        if player and hasattr(player, "board_command"):
            player.board_command(action, {
                "title": str(params.get("topic") or "").strip(),
                "run_ai": True,
            })
            return f"Smart Blackboard action '{action}' completed."
        return "Smart Blackboard UI is not attached in this session."

    if action == "write":
        topic = str(params.get("topic") or "").strip()
        content = str(params.get("content") or "").strip()
        if not content and topic:
            content = _draft_verified_notes(topic)
        if not content:
            return (
                f"I could not verify accurate notes for '{topic or 'this topic'}' right now "
                "(model unavailable offline). Please retry when online or provide the exact formula."
            )
        subject = str(params.get("subject") or "").strip()
        grade = str(params.get("grade") or "").strip()
        new_page = bool(params.get("new_page", False))
        if player and hasattr(player, "board_command"):
            player.board_command("write", {
                "title": topic,
                "content": content,
                "subject": subject,
                "grade": grade,
                "animate": True,
                "new_page": new_page,
                "auto_save": True,
            })
            return f"Opened Smart Blackboard and started writing accurate handwritten notes for '{topic or 'Lesson'}'."
        return f"Prepared blackboard notes for '{topic or 'Lesson'}':\n{content}"

    if action == "latest":
        items = list_lessons(limit=1)
        if not items:
            return "No Smart Blackboard lessons have been saved yet."
        rec = load_lesson(items[0]["id"])
        return format_lesson_detail(rec) if rec else "Latest lesson could not be loaded."
    if action == "read":
        lid = str(params.get("lesson_id") or "").strip()
        if not lid:
            return "Please provide a lesson_id to read."
        rec = load_lesson(lid)
        return format_lesson_detail(rec) if rec else f"Lesson '{lid}' was not found."
    if action in ("list", "search"):
        query = str(params.get("query") or "").strip() if action == "search" else ""
        items = list_lessons(query=query, limit=15)
        if not items:
            return f"No saved board lessons matched '{query}'." if query else "No Smart Blackboard lessons have been saved yet."
        lines = []
        for e in items:
            meta = " • ".join(p for p in (e.get("subject"), e.get("grade"), str(e.get("updated_at") or "")[:10]) if p)
            snip = (e.get("summary") or e.get("extracted_text") or "").replace("\n", " ").strip()
            if len(snip) > 120:
                snip = snip[:117] + "..."
            lines.append(f"- [{e['id']}] {e.get('title','Untitled')} ({meta}, {e.get('page_count',1)}p)" + (f": {snip}" if snip else ""))
        return "\n".join(lines)
    return f"Unknown board_lessons action: {action}"
