"""Manage the class timetable and its Telegram reminders."""
from __future__ import annotations


def _log(msg: str, player=None) -> None:
    try:
        print(f"[timetable] {msg}")
    except Exception:
        pass
    if player is not None:
        try:
            player.write_log(f"Veridic 1.0: {msg}")
        except Exception:
            pass


def timetable_tool(parameters: dict | None = None, player=None, **_kwargs) -> str:
    from core import timetable

    p = dict(parameters or {})
    action = str(p.get("action") or "list").strip().lower()
    try:
        if action in ("list", "show", "today"):
            msg = timetable.format_classes()
        elif action in ("add", "set"):
            row = timetable.add_class(
                subject=p.get("subject", ""),
                time=p.get("time", ""),
                days=p.get("days") or "daily",
                class_name=p.get("class_name") or p.get("className") or "",
                room=p.get("room") or "",
                minutes_before=p.get("minutes_before", 5),
            )
            msg = (f"Class added: {row['subject']} at {row['time']} "
                   f"({timetable.format_days(row['days'])}), reminder {row['minutes_before']} min before.")
        elif action in ("remove", "delete"):
            removed = timetable.remove_class(
                query=str(p.get("subject") or p.get("query") or ""),
                class_id=str(p.get("id") or ""),
            )
            msg = f"Removed {removed} class(es)." if removed else "No matching class found."
        elif action == "clear":
            removed = timetable.clear_classes()
            msg = f"Cleared {removed} class(es)."
        else:
            msg = f"Unknown timetable action '{action}'. Use list, add, remove, or clear."
    except Exception as exc:
        msg = f"Timetable error: {exc}"
    _log(msg, player)
    return msg


TOOL = {
    "name": "timetable",
    "description": (
        "Manage the class timetable and automatic 5-minute-before Telegram reminders. "
        "Use when the user says 'add my timetable', 'add Maths class at 8:00', "
        "'show timetable', 'remove class', or 'class reminders'. "
        "Actions: list (show today's classes), add (needs subject and time HH:MM; "
        "days can be daily, weekdays, or Mon,Wed), remove (id or subject), clear."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "enum": ["list", "add", "remove", "clear"],
                "description": "Timetable action.",
            },
            "subject": {"type": "STRING", "description": "Class or subject name"},
            "time": {"type": "STRING", "description": "Start time in HH:MM (24h), e.g. 08:30"},
            "days": {"type": "STRING", "description": "daily, weekdays, weekend, or Mon,Wed,Fri"},
            "class_name": {"type": "STRING", "description": "Class name, e.g. 10 A"},
            "room": {"type": "STRING", "description": "Room or location"},
            "minutes_before": {"type": "INTEGER", "description": "Minutes before class to remind (default 5)"},
            "id": {"type": "STRING", "description": "Class id for remove"},
        },
        "required": [],
    },
    "handler": timetable_tool,
}
