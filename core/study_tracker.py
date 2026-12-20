"""Local daily study log and parent report card helpers.

Stores study sessions in ``memory/study_log.json``. Telegram delivery goes
through the configured n8n webhook (see ``core/telegram_n8n.py``).
If delivery is not configured or fails, the report is still formatted and
returned so the caller can show it on the HUD.
"""
from __future__ import annotations

import json
import sys
import threading
from datetime import date, datetime
from pathlib import Path

from core.telegram_n8n import get_chat_id, send_text

_lock = threading.Lock()


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


_LOG_PATH = _base_dir() / "memory" / "study_log.json"


def _get_config() -> dict:
    try:
        from core.telegram_n8n import load_config
        return load_config()
    except Exception:
        return {}


def _load_log() -> list[dict]:
    try:
        data = json.loads(_LOG_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save_log(entries: list[dict]) -> None:
    try:
        _LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = _LOG_PATH.with_name(_LOG_PATH.name + ".tmp")
        tmp.write_text(json.dumps(entries, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(_LOG_PATH)
    except Exception:
        pass


def log_study_session(subject: str = "", chapter: str = "", topic: str = "",
                      activity_type: str = "lecture", duration_min: int = 0,
                      student_name: str = "") -> dict:
    """Append one study session to today's log and return the entry."""
    try:
        duration = max(0, int(duration_min or 0))
    except (TypeError, ValueError):
        duration = 0
    entry = {
        "date": date.today().isoformat(),
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "subject": str(subject or ""),
        "chapter": str(chapter or ""),
        "topic": str(topic or ""),
        "activity_type": str(activity_type or "lecture"),
        "duration_min": duration,
        "student_name": str(student_name or ""),
    }
    with _lock:
        entries = _load_log()
        entries.append(entry)
        _save_log(entries[-3000:])
    return entry


def _today_entries() -> list[dict]:
    today = date.today().isoformat()
    return [e for e in _load_log() if e.get("date") == today]


def _grade_for(minutes: int, activities: int) -> str:
    if minutes >= 90 or activities >= 6:
        return "A+"
    if minutes >= 60 or activities >= 4:
        return "A"
    if minutes >= 30 or activities >= 2:
        return "B"
    if minutes > 0 or activities >= 1:
        return "C"
    return "D"


def generate_daily_report_card(student_name: str = "Student") -> dict:
    """Build today's report card from the local session log."""
    entries = _today_entries()
    total_min = sum(int(e.get("duration_min", 0) or 0) for e in entries)
    hours, mins = divmod(total_min, 60)
    duration_str = f"{hours}h {mins}m" if hours else f"{mins} min"

    by_subject: dict[str, list[str]] = {}
    seen_topics: list[str] = []
    for e in entries:
        subj = e.get("subject") or "General"
        by_subject.setdefault(subj, [])
        topic = e.get("topic") or e.get("chapter") or ""
        if topic:
            by_subject[subj].append(topic)
            seen_topics.append(topic)

    plan = [f"Revise {t}" for t in seen_topics[:3]]
    if len(plan) < 3:
        defaults = [
            "NCERT Maths: practice 10 problems",
            "Revise today's formulas and theorem proofs",
            "Take a short self-test on today's topics",
        ]
        for d in defaults:
            if len(plan) >= 3:
                break
            plan.append(d)

    name = student_name or "Student"
    for e in entries:
        if e.get("student_name"):
            name = e["student_name"]
            break

    return {
        "student_name": name,
        "date": date.today().strftime("%d-%m-%Y"),
        "iso_date": date.today().isoformat(),
        "total_duration_min": total_min,
        "total_duration_str": duration_str,
        "session_count": len(entries),
        "subjects": {k: v[-5:] for k, v in by_subject.items()},
        "topics": seen_topics[-10:],
        "grade": _grade_for(total_min, len(entries)),
        "tomorrow_plan": plan,
    }


def format_telegram_report_message(report: dict, custom_notes: str = "") -> str:
    lines = [
        "*VERIDIC DAILY STUDY REPORT*",
        f"Student: {report.get('student_name', 'Student')}",
        f"Date: {report.get('date', '')}",
        f"Study time: {report.get('total_duration_str', '0 min')} | Grade: {report.get('grade', '-')}",
    ]
    subjects = report.get("subjects") or {}
    if subjects:
        lines.append("")
        lines.append("*Topics covered:*")
        for subj, topics in subjects.items():
            shown = ", ".join(topics[-3:]) if topics else "-"
            lines.append(f"- {subj}: {shown}")
    plan = report.get("tomorrow_plan") or []
    if plan:
        lines.append("")
        lines.append("*Tomorrow's plan:*")
        for p in plan:
            lines.append(f"- {p}")
    if custom_notes:
        lines.append("")
        lines.append(f"Note: {custom_notes}")
    return "\n".join(lines)


def send_telegram_study_report(target_chat_id: str = "", custom_notes: str = "") -> tuple[bool, str]:
    """Format today's report and send it through the n8n Telegram webhook."""
    report = generate_daily_report_card()
    message = format_telegram_report_message(report, custom_notes=custom_notes)
    cfg = _get_config()
    chat_id = get_chat_id(cfg, target_chat_id)
    sent, _detail = send_text(
        message,
        event="study_report",
        chat_id=chat_id,
        extra={
            "report": report,
            "student_name": report.get("student_name", ""),
            "date": report.get("iso_date", ""),
            "grade": report.get("grade", ""),
            "total_duration_str": report.get("total_duration_str", ""),
        },
        timeout=15,
    )
    return sent, message
