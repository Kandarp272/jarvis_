"""Weekly attendance and study report for Veridic 1.0."""
from __future__ import annotations

from datetime import date, timedelta

from core.telegram_n8n import get_chat_id, load_config, send_text


def _study_entries(start: date, end: date) -> list[dict]:
    try:
        from core import study_tracker as st
        entries = st._load_log()
    except Exception:
        return []
    out = []
    for e in entries:
        d = str(e.get("date") or "")
        if start.isoformat() <= d <= end.isoformat():
            out.append(e)
    return out


def build_weekly_summary(days: int = 7, today: date | None = None) -> dict:
    today = today or date.today()
    start = today - timedelta(days=max(1, int(days)) - 1)
    # Attendance from the TEJAS store.
    present = absent = 0
    dates_with_attendance: set[str] = set()
    enrolled = 0
    try:
        from actions import tejas_store as store
        enrolled = len(store.load_students())
        for r in store.load_records():
            d = str(r.get("date") or "")
            if not (start.isoformat() <= d <= today.isoformat()):
                continue
            dates_with_attendance.add(d)
            if r.get("status") == "present":
                present += 1
            elif r.get("status") == "absent":
                absent += 1
    except Exception:
        pass
    total_marks = present + absent
    attendance_pct = round((present / total_marks) * 100, 1) if total_marks else 0.0

    study = _study_entries(start, today)
    total_min = sum(int(e.get("duration_min", 0) or 0) for e in study)
    hours, mins = divmod(total_min, 60)
    duration_str = f"{hours}h {mins}m" if hours else f"{mins} min"
    by_subject: dict[str, int] = {}
    topics: list[str] = []
    for e in study:
        subj = str(e.get("subject") or "General")
        by_subject[subj] = by_subject.get(subj, 0) + int(e.get("duration_min", 0) or 0)
        topic = str(e.get("topic") or e.get("chapter") or "").strip()
        if topic and topic not in topics:
            topics.append(topic)
    return {
        "start_date": start.isoformat(),
        "end_date": today.isoformat(),
        "enrolled": enrolled,
        "attendance_days": len(dates_with_attendance),
        "present": present,
        "absent": absent,
        "attendance_pct": attendance_pct,
        "study_minutes": total_min,
        "study_duration": duration_str,
        "study_sessions": len(study),
        "subjects": dict(sorted(by_subject.items(), key=lambda kv: kv[1], reverse=True)),
        "topics": topics[-10:],
    }


def format_weekly_report(summary: dict | None = None) -> str:
    s = summary or build_weekly_summary()
    lines = [
        "*VERIDIC 1.0 WEEKLY REPORT*",
        f"Period: {s['start_date']} to {s['end_date']}",
        "",
        "*Attendance*",
        f"Enrolled students: {s['enrolled']}",
        f"Days with attendance: {s['attendance_days']}",
        f"Present: {s['present']} | Absent: {s['absent']}",
        f"Attendance rate: {s['attendance_pct']}%",
        "",
        "*Study*",
        f"Study time: {s['study_duration']} across {s['study_sessions']} session(s)",
    ]
    if s["subjects"]:
        lines.append("Subjects:")
        for subj, minutes in list(s["subjects"].items())[:6]:
            h, m = divmod(minutes, 60)
            dur = f"{h}h {m}m" if h else f"{m} min"
            lines.append(f"- {subj}: {dur}")
    if s["topics"]:
        lines.append("Recent topics: " + ", ".join(s["topics"][-6:]))
    return "\n".join(lines)


def send_weekly_report(chat_id: str = "") -> tuple[bool, str]:
    cfg = load_config()
    chat = get_chat_id(cfg, chat_id)
    text = format_weekly_report()
    ok, detail = send_text(text, event="weekly_report", chat_id=chat, timeout=15)
    return ok, (text if ok else detail)
