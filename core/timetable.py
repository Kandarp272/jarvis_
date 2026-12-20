"""Class timetable storage and reminder helpers for Veridic 1.0."""
from __future__ import annotations

import json
import sys
import threading
import uuid
from datetime import datetime, date, timedelta
from pathlib import Path

_LOCK = threading.RLock()
_DAY_NAMES = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_DAY_LONG = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


def _path() -> Path:
    d = _base_dir() / "memory"
    d.mkdir(parents=True, exist_ok=True)
    return d / "timetable.json"


def _load() -> list[dict]:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
        rows = data.get("classes") if isinstance(data, dict) else data
        return rows if isinstance(rows, list) else []
    except Exception:
        return []


def _save(rows: list[dict]) -> None:
    p = _path()
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"classes": rows}, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)


def parse_days(value) -> list[int]:
    """Turn 'daily', 'weekdays', 'Mon,Wed', or [0,2] into weekday numbers."""
    if value is None or value == "":
        return list(range(7))
    if isinstance(value, (list, tuple, set)):
        parts = list(value)
    else:
        raw = str(value).strip().lower()
        if raw in ("all", "daily", "everyday", "every day", "*"):
            return list(range(7))
        if raw in ("weekday", "weekdays", "school"):
            return [0, 1, 2, 3, 4]
        if raw in ("weekend", "weekends"):
            return [5, 6]
        parts = [p for p in raw.replace("/", ",").replace(" ", ",").split(",") if p]
    out = []
    for part in parts:
        s = str(part).strip().lower()
        if not s:
            continue
        if s.isdigit():
            n = int(s)
            if 0 <= n <= 6:
                out.append(n)
            continue
        for i, names in enumerate(zip(_DAY_NAMES, _DAY_LONG)):
            if any(s == n or s.startswith(n) or n.startswith(s) for n in names):
                out.append(i)
                break
    return sorted(set(out)) or list(range(7))


def format_days(days: list[int]) -> str:
    clean = sorted(set(int(d) for d in days if 0 <= int(d) <= 6))
    if clean == list(range(7)):
        return "daily"
    if clean == [0, 1, 2, 3, 4]:
        return "weekdays"
    return ",".join(_DAY_NAMES[d].title() for d in clean)


def parse_time(value: str) -> tuple[int, int]:
    text = str(value or "").strip().lower().replace(".", ":")
    for fmt in ("%H:%M", "%I:%M %p", "%I %p", "%H"):
        try:
            dt = datetime.strptime(text, fmt)
            return dt.hour, dt.minute
        except ValueError:
            continue
    raise ValueError("time must be HH:MM (24-hour), for example 08:30")


def list_classes(day: int | None = None) -> list[dict]:
    with _LOCK:
        rows = _load()
    if day is not None:
        rows = [r for r in rows if day in parse_days(r.get("days"))]
    return sorted(rows, key=lambda r: str(r.get("time", "")))


def add_class(subject: str, time: str, days=None, class_name: str = "",
              room: str = "", minutes_before: int = 5) -> dict:
    subject = str(subject or "").strip()
    if not subject:
        raise ValueError("subject is required")
    hh, mm = parse_time(time)
    clean_time = f"{hh:02d}:{mm:02d}"
    try:
        lead = max(0, min(120, int(minutes_before)))
    except (TypeError, ValueError):
        lead = 5
    row = {
        "id": "cls-" + uuid.uuid4().hex[:8],
        "subject": subject,
        "time": clean_time,
        "days": parse_days(days),
        "className": str(class_name or "").strip(),
        "room": str(room or "").strip(),
        "minutes_before": lead,
        "enabled": True,
    }
    with _LOCK:
        rows = _load()
        rows.append(row)
        _save(rows)
    return row


def remove_class(query: str = "", class_id: str = "") -> int:
    q = str(query or "").strip().lower()
    cid = str(class_id or "").strip()
    with _LOCK:
        rows = _load()
        kept = []
        removed = 0
        for r in rows:
            match = False
            if cid and r.get("id") == cid:
                match = True
            elif q and (q == str(r.get("id", "")).lower()
                        or q == str(r.get("subject", "")).lower()):
                match = True
            if match:
                removed += 1
            else:
                kept.append(r)
        if removed:
            _save(kept)
    return removed


def clear_classes() -> int:
    with _LOCK:
        rows = _load()
        _save([])
    return len(rows)


def format_classes(day: int | None = None) -> str:
    if day is None:
        day = date.today().weekday()
    rows = list_classes(day)
    if not rows:
        return f"No classes set for {_DAY_LONG[day]}."
    lines = [f"Timetable for {_DAY_LONG[day]}:"]
    for r in rows:
        extra = " ".join(x for x in (r.get("className", ""), r.get("room", "")) if x)
        line = f"- {r['time']}  {r['subject']}"
        if extra:
            line += f" ({extra})"
        if r.get("minutes_before"):
            line += f" · remind {r['minutes_before']} min before"
        lines.append(line)
    return "\n".join(lines)


def due_reminders(now: datetime | None = None, grace_seconds: int = 120) -> list[dict]:
    """Classes whose reminder time is now (or up to grace_seconds late)."""
    now = now or datetime.now()
    out = []
    for r in list_classes(now.weekday()):
        if not r.get("enabled", True):
            continue
        try:
            hh, mm = parse_time(r.get("time", ""))
        except ValueError:
            continue
        start = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        lead = int(r.get("minutes_before", 5) or 0)
        remind_at = start - timedelta(minutes=lead)
        if remind_at <= now <= start + timedelta(seconds=grace_seconds):
            item = dict(r)
            item["start_iso"] = start.isoformat()
            item["remind_key"] = f"{now.date().isoformat()}:{r.get('id', '')}"
            item["minutes_left"] = max(0, int((start - now).total_seconds() // 60))
            out.append(item)
    return out
