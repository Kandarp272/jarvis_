"""core/school_hub.py — Local-first, school-ready Timetable & Lecture Continuity Hub.

Runs locally inside SQLite (`memory/school_hub.db`) today with zero external
dependencies, while tagging every table with `school_id`, `teacher_id`, and
`section_id` so the exact same service + FastAPI routes migrate cleanly to a
central school server and optional Expo mobile app later.
"""
from __future__ import annotations

import csv
import io
import json
import re
import sqlite3
import sys
import threading
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterator

DEFAULT_SCHOOL_ID = "default-school"
_LOCK = threading.RLock()
_DB_OVERRIDE: Path | None = None
_DAY_NAMES = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_DAY_LONG = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")

_PENDING_REPLY: dict[str, dict[str, Any]] = {}


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


def get_db_path() -> Path:
    if _DB_OVERRIDE is not None:
        _DB_OVERRIDE.parent.mkdir(parents=True, exist_ok=True)
        return _DB_OVERRIDE
    mem = _base_dir() / "memory"
    mem.mkdir(parents=True, exist_ok=True)
    return mem / "school_hub.db"


def set_db_path(path: Path | str | None) -> None:
    """Override the SQLite path (primarily for isolated tests)."""
    global _DB_OVERRIDE
    _DB_OVERRIDE = Path(path) if path is not None else None
    if path is not None:
        init_db()


def _slug(value: str, prefix: str = "id") -> str:
    s = re.sub(r"[^a-z0-9]+", "-", str(value or "").strip().lower()).strip("-")
    return s[:40] if s else f"{prefix}-{uuid.uuid4().hex[:8]}"


def _normalize_subject(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip())


def _normalize_section_name(value: str) -> str:
    s = re.sub(r"\s+", " ", str(value or "").strip())
    s = re.sub(r"^(?:grade|class|std\.?)\s*", "", s, flags=re.IGNORECASE).strip()
    return s.upper() if re.fullmatch(r"\d+[a-zA-Z\- ]{0,4}", s) else s


def _extract_grade(section_name: str, fallback: str = "") -> str:
    fb = str(fallback or "").strip()
    if fb:
        m = re.search(r"(\d{1,2})", fb)
        return f"Grade {m.group(1)}" if m else fb
    m = re.search(r"(\d{1,2})", str(section_name or ""))
    return f"Grade {m.group(1)}" if m else ""


def _parse_hhmm(value: str) -> tuple[int, int]:
    text = str(value or "").strip().lower().replace(".", ":")
    for fmt in ("%H:%M", "%I:%M %p", "%I %p", "%H"):
        try:
            dt = datetime.strptime(text, fmt)
            return dt.hour, dt.minute
        except ValueError:
            continue
    raise ValueError(f"Invalid time '{value}'. Use HH:MM (24h), e.g. 08:30.")


def _fmt_hhmm(hh: int, mm: int) -> str:
    return f"{int(hh):02d}:{int(mm):02d}"


def _add_minutes(hhmm: str, minutes: int) -> str:
    hh, mm = _parse_hhmm(hhmm)
    total = (hh * 60 + mm + int(minutes)) % (24 * 60)
    return _fmt_hhmm(total // 60, total % 60)


def parse_days(value: Any) -> list[int]:
    if value is None or value == "":
        return [0, 1, 2, 3, 4, 5]
    if isinstance(value, (list, tuple, set)):
        parts = list(value)
    else:
        raw = str(value).strip().lower()
        if raw in ("all", "daily", "everyday", "every day", "*"):
            return list(range(7))
        if raw in ("weekday", "weekdays", "school"):
            return [0, 1, 2, 3, 4]
        if raw in ("mon-sat", "mon to sat", "school6"):
            return [0, 1, 2, 3, 4, 5]
        if raw in ("weekend", "weekends"):
            return [5, 6]
        parts = [p for p in re.split(r"[,/|;\s]+", raw) if p]
    out: list[int] = []
    for part in parts:
        s = str(part).strip().lower()
        if not s:
            continue
        if s.isdigit():
            n = int(s)
            if 0 <= n <= 6:
                out.append(n)
            continue
        for i, (short_n, long_n) in enumerate(zip(_DAY_NAMES, _DAY_LONG)):
            if s == short_n or s == long_n.lower() or long_n.lower().startswith(s[:3]):
                out.append(i)
                break
    return sorted(set(out)) or [0, 1, 2, 3, 4]


@contextmanager
def _connect(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    p = Path(db_path) if db_path is not None else get_db_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), timeout=10.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


_SCHEMA = """
CREATE TABLE IF NOT EXISTS teachers (
    teacher_id       TEXT PRIMARY KEY,
    school_id        TEXT NOT NULL DEFAULT 'default-school',
    name             TEXT NOT NULL,
    telegram_chat_id TEXT NOT NULL DEFAULT '',
    subjects_json    TEXT NOT NULL DEFAULT '[]',
    active           INTEGER NOT NULL DEFAULT 1,
    created_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sections (
    section_id          TEXT PRIMARY KEY,
    school_id           TEXT NOT NULL DEFAULT 'default-school',
    name                TEXT NOT NULL,
    grade               TEXT NOT NULL DEFAULT '',
    class_group_chat_id TEXT NOT NULL DEFAULT '',
    active              INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS timetable_slots (
    slot_id        TEXT PRIMARY KEY,
    school_id      TEXT NOT NULL DEFAULT 'default-school',
    legacy_id      TEXT NOT NULL DEFAULT '',
    day            INTEGER NOT NULL,
    start_time     TEXT NOT NULL,
    end_time       TEXT NOT NULL,
    room           TEXT NOT NULL DEFAULT '',
    section_id     TEXT NOT NULL,
    subject        TEXT NOT NULL,
    teacher_id     TEXT NOT NULL DEFAULT '',
    minutes_before INTEGER NOT NULL DEFAULT 5,
    enabled        INTEGER NOT NULL DEFAULT 1,
    FOREIGN KEY (section_id) REFERENCES sections(section_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS syllabus_topics (
    topic_id       TEXT PRIMARY KEY,
    school_id      TEXT NOT NULL DEFAULT 'default-school',
    grade          TEXT NOT NULL,
    subject        TEXT NOT NULL,
    seq            INTEGER NOT NULL,
    chapter        TEXT NOT NULL DEFAULT '',
    topic_title    TEXT NOT NULL,
    subtopics_json TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS lecture_log (
    log_id         TEXT PRIMARY KEY,
    school_id      TEXT NOT NULL DEFAULT 'default-school',
    section_id     TEXT NOT NULL,
    subject        TEXT NOT NULL,
    teacher_id     TEXT NOT NULL DEFAULT '',
    slot_id        TEXT NOT NULL DEFAULT '',
    taught_date    TEXT NOT NULL,
    last_topic     TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'done',
    next_topic     TEXT NOT NULL DEFAULT '',
    hw_summary     TEXT NOT NULL DEFAULT '',
    weak_point     TEXT NOT NULL DEFAULT '',
    board_page_ref TEXT NOT NULL DEFAULT '',
    source         TEXT NOT NULL DEFAULT 'manual',
    updated_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS proxy_overrides (
    proxy_id              TEXT PRIMARY KEY,
    school_id             TEXT NOT NULL DEFAULT 'default-school',
    proxy_date            TEXT NOT NULL,
    slot_id               TEXT NOT NULL,
    original_teacher_id   TEXT NOT NULL DEFAULT '',
    substitute_teacher_id TEXT NOT NULL,
    reason                TEXT NOT NULL DEFAULT '',
    notified_at           TEXT NOT NULL DEFAULT '',
    created_at            TEXT NOT NULL,
    UNIQUE(proxy_date, slot_id)
);

CREATE TABLE IF NOT EXISTS sent_alerts (
    alert_key TEXT PRIMARY KEY,
    kind      TEXT NOT NULL,
    sent_at   TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_slots_day ON timetable_slots(school_id, day, start_time);
CREATE INDEX IF NOT EXISTS idx_log_sec_sub ON lecture_log(school_id, section_id, subject, updated_at);
CREATE INDEX IF NOT EXISTS idx_syllabus_gs ON syllabus_topics(school_id, grade, subject, seq);
"""


def init_db(db_path: Path | None = None) -> None:
    with _LOCK, _connect(db_path) as conn:
        conn.executescript(_SCHEMA)


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


# ── Teachers ────────────────────────────────────────────────────────────────

def upsert_teacher(
    name: str,
    telegram_chat_id: str = "",
    subjects: list[str] | str | None = None,
    teacher_id: str = "",
    school_id: str = DEFAULT_SCHOOL_ID,
    active: bool = True,
) -> dict[str, Any]:
    init_db()
    clean_name = str(name or "").strip()
    if not clean_name:
        raise ValueError("Teacher name is required.")
    tid = str(teacher_id or "").strip() or f"tch-{_slug(clean_name, 'tch')}"
    if isinstance(subjects, str):
        subj_list = [s.strip() for s in re.split(r"[,;]+", subjects) if s.strip()]
    else:
        subj_list = [str(s).strip() for s in (subjects or []) if str(s).strip()]
    with _LOCK, _connect() as conn:
        existing = conn.execute(
            "SELECT * FROM teachers WHERE teacher_id=? OR lower(name)=lower(?)",
            (tid, clean_name),
        ).fetchone()
        if existing:
            tid = existing["teacher_id"]
            chat = str(telegram_chat_id or "").strip() or existing["telegram_chat_id"]
            merged_subj = subj_list if subjects is not None else json.loads(existing["subjects_json"] or "[]")
            conn.execute(
                """UPDATE teachers SET name=?, telegram_chat_id=?, subjects_json=?, active=?
                   WHERE teacher_id=?""",
                (clean_name, chat, json.dumps(merged_subj, ensure_ascii=False), 1 if active else 0, tid),
            )
        else:
            conn.execute(
                """INSERT INTO teachers (teacher_id, school_id, name, telegram_chat_id, subjects_json, active, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (tid, school_id, clean_name, str(telegram_chat_id or "").strip(),
                 json.dumps(subj_list, ensure_ascii=False), 1 if active else 0, _now_iso()),
            )
        row = conn.execute("SELECT * FROM teachers WHERE teacher_id=?", (tid,)).fetchone()
    return _row_teacher(row)


def _row_teacher(row: sqlite3.Row | None) -> dict[str, Any]:
    if row is None:
        return {}
    return {
        "teacher_id": row["teacher_id"],
        "school_id": row["school_id"],
        "name": row["name"],
        "telegram_chat_id": row["telegram_chat_id"],
        "subjects": json.loads(row["subjects_json"] or "[]"),
        "active": bool(row["active"]),
        "created_at": row["created_at"],
    }


def list_teachers(school_id: str = DEFAULT_SCHOOL_ID, active_only: bool = False) -> list[dict[str, Any]]:
    init_db()
    sql = "SELECT * FROM teachers WHERE school_id=?"
    params: list[Any] = [school_id]
    if active_only:
        sql += " AND active=1"
    sql += " ORDER BY name COLLATE NOCASE"
    with _LOCK, _connect() as conn:
        return [_row_teacher(r) for r in conn.execute(sql, params).fetchall()]


def get_teacher(teacher_id_or_name: str, school_id: str = DEFAULT_SCHOOL_ID) -> dict[str, Any] | None:
    q = str(teacher_id_or_name or "").strip()
    if not q:
        return None
    init_db()
    with _LOCK, _connect() as conn:
        r = conn.execute(
            """SELECT * FROM teachers WHERE school_id=? AND (
                 teacher_id=? OR lower(name)=lower(?) OR lower(name) LIKE lower(?)
               ) ORDER BY CASE WHEN teacher_id=? THEN 0 WHEN lower(name)=lower(?) THEN 1 ELSE 2 END LIMIT 1""",
            (school_id, q, q, f"%{q}%", q, q),
        ).fetchone()
    return _row_teacher(r) if r else None


def find_teacher_by_chat_id(chat_id: str, school_id: str = DEFAULT_SCHOOL_ID) -> dict[str, Any] | None:
    cid = str(chat_id or "").strip()
    if not cid:
        return None
    init_db()
    with _LOCK, _connect() as conn:
        r = conn.execute(
            "SELECT * FROM teachers WHERE school_id=? AND telegram_chat_id=? AND active=1 LIMIT 1",
            (school_id, cid),
        ).fetchone()
    return _row_teacher(r) if r else None


def delete_teacher(teacher_id: str) -> bool:
    init_db()
    with _LOCK, _connect() as conn:
        cur = conn.execute("DELETE FROM teachers WHERE teacher_id=?", (str(teacher_id or "").strip(),))
        return cur.rowcount > 0


# ── Sections ────────────────────────────────────────────────────────────────

def upsert_section(
    name: str,
    grade: str = "",
    class_group_chat_id: str = "",
    section_id: str = "",
    school_id: str = DEFAULT_SCHOOL_ID,
    active: bool = True,
) -> dict[str, Any]:
    init_db()
    clean_name = _normalize_section_name(name)
    if not clean_name:
        raise ValueError("Section name is required (e.g. 10-A).")
    sid = str(section_id or "").strip() or f"sec-{_slug(clean_name, 'sec')}"
    clean_grade = _extract_grade(clean_name, grade)
    with _LOCK, _connect() as conn:
        existing = conn.execute(
            "SELECT * FROM sections WHERE section_id=? OR (school_id=? AND lower(name)=lower(?))",
            (sid, school_id, clean_name),
        ).fetchone()
        if existing:
            sid = existing["section_id"]
            grp = str(class_group_chat_id or "").strip() or existing["class_group_chat_id"]
            grd = clean_grade or existing["grade"]
            conn.execute(
                "UPDATE sections SET name=?, grade=?, class_group_chat_id=?, active=? WHERE section_id=?",
                (clean_name, grd, grp, 1 if active else 0, sid),
            )
        else:
            conn.execute(
                """INSERT INTO sections (section_id, school_id, name, grade, class_group_chat_id, active)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (sid, school_id, clean_name, clean_grade, str(class_group_chat_id or "").strip(), 1 if active else 0),
            )
        row = conn.execute("SELECT * FROM sections WHERE section_id=?", (sid,)).fetchone()
    return _row_section(row)


def _row_section(row: sqlite3.Row | None) -> dict[str, Any]:
    if row is None:
        return {}
    return {
        "section_id": row["section_id"],
        "school_id": row["school_id"],
        "name": row["name"],
        "grade": row["grade"],
        "class_group_chat_id": row["class_group_chat_id"],
        "active": bool(row["active"]),
    }


def list_sections(school_id: str = DEFAULT_SCHOOL_ID) -> list[dict[str, Any]]:
    init_db()
    with _LOCK, _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM sections WHERE school_id=? ORDER BY grade, name COLLATE NOCASE",
            (school_id,),
        ).fetchall()
    return [_row_section(r) for r in rows]


def get_section(section_id_or_name: str, school_id: str = DEFAULT_SCHOOL_ID) -> dict[str, Any] | None:
    q = str(section_id_or_name or "").strip()
    if not q:
        return None
    norm = _normalize_section_name(q)
    init_db()
    with _LOCK, _connect() as conn:
        r = conn.execute(
            """SELECT * FROM sections WHERE school_id=? AND (
                 section_id=? OR lower(name)=lower(?) OR lower(name)=lower(?)
               ) LIMIT 1""",
            (school_id, q, q, norm),
        ).fetchone()
    return _row_section(r) if r else None


# ── Timetable Slots ─────────────────────────────────────────────────────────

def _row_slot(row: sqlite3.Row, school_id: str = DEFAULT_SCHOOL_ID) -> dict[str, Any]:
    return {
        "slot_id": row["slot_id"],
        "school_id": row["school_id"],
        "legacy_id": row["legacy_id"],
        "day": int(row["day"]),
        "day_name": _DAY_LONG[int(row["day"])] if 0 <= int(row["day"]) <= 6 else "",
        "start_time": row["start_time"],
        "end_time": row["end_time"],
        "room": row["room"],
        "section_id": row["section_id"],
        "section_name": row["section_name"] if "section_name" in row.keys() else "",
        "grade": row["grade"] if "grade" in row.keys() else "",
        "subject": row["subject"],
        "teacher_id": row["teacher_id"],
        "teacher_name": row["teacher_name"] if "teacher_name" in row.keys() else "",
        "teacher_chat_id": row["teacher_chat_id"] if "teacher_chat_id" in row.keys() else "",
        "minutes_before": int(row["minutes_before"] or 5),
        "enabled": bool(row["enabled"]),
    }


def add_slot(
    *,
    day: int,
    start_time: str,
    section: str,
    subject: str,
    end_time: str = "",
    duration_min: int = 45,
    room: str = "",
    teacher: str = "",
    teacher_id: str = "",
    teacher_chat_id: str = "",
    grade: str = "",
    minutes_before: int = 5,
    legacy_id: str = "",
    enabled: bool = True,
    school_id: str = DEFAULT_SCHOOL_ID,
) -> dict[str, Any]:
    init_db()
    day_i = int(day)
    if not (0 <= day_i <= 6):
        raise ValueError("day must be 0 (Mon) .. 6 (Sun).")
    sh, sm = _parse_hhmm(start_time)
    st_clean = _fmt_hhmm(sh, sm)
    if end_time:
        eh, em = _parse_hhmm(end_time)
        et_clean = _fmt_hhmm(eh, em)
    else:
        et_clean = _add_minutes(st_clean, max(10, min(240, int(duration_min or 45))))
    subj = _normalize_subject(subject)
    if not subj:
        raise ValueError("subject is required.")
    sec_rec = get_section(section, school_id) or upsert_section(section, grade=grade, school_id=school_id)
    tid = str(teacher_id or "").strip()
    if not tid and teacher:
        t_rec = get_teacher(teacher, school_id) or upsert_teacher(
            teacher, telegram_chat_id=teacher_chat_id, subjects=[subj], school_id=school_id,
        )
        tid = t_rec["teacher_id"]
    elif tid and teacher_chat_id:
        t_rec = get_teacher(tid, school_id)
        if t_rec and not t_rec.get("telegram_chat_id"):
            upsert_teacher(t_rec["name"], telegram_chat_id=teacher_chat_id, teacher_id=tid, school_id=school_id)
    lead = max(0, min(120, int(minutes_before if minutes_before is not None else 5)))
    slot_id = f"slot-{uuid.uuid4().hex[:8]}"
    with _LOCK, _connect() as conn:
        dup = conn.execute(
            """SELECT slot_id FROM timetable_slots
               WHERE school_id=? AND day=? AND start_time=? AND section_id=? AND lower(subject)=lower(?)""",
            (school_id, day_i, st_clean, sec_rec["section_id"], subj),
        ).fetchone()
        if dup:
            slot_id = dup["slot_id"]
            conn.execute(
                """UPDATE timetable_slots
                   SET end_time=?, room=?, teacher_id=?, minutes_before=?, enabled=?, legacy_id=COALESCE(NULLIF(?,''), legacy_id)
                   WHERE slot_id=?""",
                (et_clean, str(room or "").strip(), tid, lead, 1 if enabled else 0, legacy_id, slot_id),
            )
        else:
            conn.execute(
                """INSERT INTO timetable_slots
                   (slot_id, school_id, legacy_id, day, start_time, end_time, room, section_id, subject, teacher_id, minutes_before, enabled)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (slot_id, school_id, str(legacy_id or ""), day_i, st_clean, et_clean,
                 str(room or "").strip(), sec_rec["section_id"], subj, tid, lead, 1 if enabled else 0),
            )
    return get_slot(slot_id) or {}


def get_slot(slot_id: str) -> dict[str, Any] | None:
    init_db()
    with _LOCK, _connect() as conn:
        r = conn.execute(
            """SELECT s.*, sec.name AS section_name, sec.grade AS grade,
                      COALESCE(t.name, '') AS teacher_name,
                      COALESCE(t.telegram_chat_id, '') AS teacher_chat_id
               FROM timetable_slots s
               LEFT JOIN sections sec ON sec.section_id = s.section_id
               LEFT JOIN teachers t ON t.teacher_id = s.teacher_id
               WHERE s.slot_id=?""",
            (str(slot_id or "").strip(),),
        ).fetchone()
    return _row_slot(r) if r else None


def list_slots(
    day: int | None = None,
    teacher_id: str = "",
    section_id: str = "",
    school_id: str = DEFAULT_SCHOOL_ID,
    target_date: date | str | None = None,
) -> list[dict[str, Any]]:
    init_db()
    sql = """
        SELECT s.*, sec.name AS section_name, sec.grade AS grade,
               COALESCE(t.name, '') AS teacher_name,
               COALESCE(t.telegram_chat_id, '') AS teacher_chat_id
        FROM timetable_slots s
        LEFT JOIN sections sec ON sec.section_id = s.section_id
        LEFT JOIN teachers t ON t.teacher_id = s.teacher_id
        WHERE s.school_id=?
    """
    params: list[Any] = [school_id]
    if day is not None:
        sql += " AND s.day=?"
        params.append(int(day))
    if section_id:
        sql += " AND s.section_id=?"
        params.append(section_id)
    sql += " ORDER BY s.day, s.start_time, sec.name"
    with _LOCK, _connect() as conn:
        rows = [_row_slot(r, school_id) for r in conn.execute(sql, params).fetchall()]
    d_str = _date_str(target_date) if target_date is not None else None
    out: list[dict[str, Any]] = []
    for sl in rows:
        if d_str:
            eff = get_effective_assignment(sl["slot_id"], d_str)
            if eff:
                sl["effective_teacher_id"] = eff["teacher_id"]
                sl["effective_teacher_name"] = eff["teacher_name"]
                sl["is_proxy"] = eff["is_proxy"]
                sl["proxy_reason"] = eff.get("reason", "")
        if teacher_id:
            eff_tid = sl.get("effective_teacher_id") or sl["teacher_id"]
            if eff_tid != teacher_id:
                continue
        out.append(sl)
    return out


def delete_slot(slot_id: str) -> bool:
    init_db()
    with _LOCK, _connect() as conn:
        cur = conn.execute("DELETE FROM timetable_slots WHERE slot_id=?", (str(slot_id or "").strip(),))
        return cur.rowcount > 0


def managed_legacy_ids(school_id: str = DEFAULT_SCHOOL_ID) -> set[str]:
    init_db()
    with _LOCK, _connect() as conn:
        rows = conn.execute(
            "SELECT legacy_id FROM timetable_slots WHERE school_id=? AND legacy_id<>''",
            (school_id,),
        ).fetchall()
    return {str(r["legacy_id"]) for r in rows}


def migrate_legacy_timetable(default_teacher_name: str = "", default_chat_id: str = "") -> int:
    """Idempotently import existing `core.timetable` JSON entries into SQLite."""
    from core import timetable as legacy_tt
    init_db()
    existing_legacy = managed_legacy_ids()
    imported = 0
    rows = legacy_tt.list_classes()
    for r in rows:
        lid = str(r.get("id") or "")
        if not lid or lid in existing_legacy:
            continue
        sec_name = str(r.get("className") or "General").strip() or "General"
        days = legacy_tt.parse_days(r.get("days"))
        for d in days:
            add_slot(
                day=d,
                start_time=str(r.get("time") or "09:00"),
                section=sec_name,
                subject=str(r.get("subject") or "Class"),
                room=str(r.get("room") or ""),
                teacher=default_teacher_name,
                teacher_chat_id=default_chat_id,
                minutes_before=int(r.get("minutes_before", 5) or 5),
                legacy_id=lid,
                enabled=bool(r.get("enabled", True)),
            )
            imported += 1
    return imported


# ── Proxy / Substitute Assignments ──────────────────────────────────────────

def _date_str(val: date | str | None) -> str:
    if isinstance(val, datetime):
        return val.date().isoformat()
    if isinstance(val, date):
        return val.isoformat()
    s = str(val or "").strip()
    return s if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s) else date.today().isoformat()


def assign_proxy(
    slot_id: str,
    substitute_teacher: str,
    proxy_date: date | str | None = None,
    reason: str = "",
    school_id: str = DEFAULT_SCHOOL_ID,
) -> dict[str, Any]:
    init_db()
    slot = get_slot(slot_id)
    if not slot:
        raise ValueError(f"Timetable slot '{slot_id}' not found.")
    sub = get_teacher(substitute_teacher, school_id) or upsert_teacher(
        substitute_teacher, subjects=[slot["subject"]], school_id=school_id,
    )
    d_str = _date_str(proxy_date)
    pid = f"pxy-{uuid.uuid4().hex[:8]}"
    with _LOCK, _connect() as conn:
        conn.execute(
            """INSERT INTO proxy_overrides
               (proxy_id, school_id, proxy_date, slot_id, original_teacher_id, substitute_teacher_id, reason, notified_at, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, '', ?)
               ON CONFLICT(proxy_date, slot_id) DO UPDATE SET
                 substitute_teacher_id=excluded.substitute_teacher_id,
                 reason=excluded.reason,
                 notified_at='',
                 created_at=excluded.created_at""",
            (pid, school_id, d_str, slot["slot_id"], slot["teacher_id"],
             sub["teacher_id"], str(reason or "").strip(), _now_iso()),
        )
        row = conn.execute(
            "SELECT * FROM proxy_overrides WHERE proxy_date=? AND slot_id=?",
            (d_str, slot["slot_id"]),
        ).fetchone()
    return {
        "proxy_id": row["proxy_id"],
        "proxy_date": row["proxy_date"],
        "slot_id": row["slot_id"],
        "original_teacher_id": row["original_teacher_id"],
        "substitute_teacher_id": sub["teacher_id"],
        "substitute_teacher_name": sub["name"],
        "substitute_chat_id": sub["telegram_chat_id"],
        "reason": row["reason"],
        "notified_at": row["notified_at"],
        "created_at": row["created_at"],
    }


def list_proxies(proxy_date: date | str | None = None, school_id: str = DEFAULT_SCHOOL_ID) -> list[dict[str, Any]]:
    init_db()
    sql = """
        SELECT p.*, s.start_time, s.end_time, s.room, s.subject,
               sec.name AS section_name,
               COALESCE(to_.name, '') AS original_name,
               COALESCE(ts.name, '') AS substitute_name,
               COALESCE(ts.telegram_chat_id, '') AS substitute_chat_id
        FROM proxy_overrides p
        JOIN timetable_slots s ON s.slot_id = p.slot_id
        LEFT JOIN sections sec ON sec.section_id = s.section_id
        LEFT JOIN teachers to_ ON to_.teacher_id = p.original_teacher_id
        LEFT JOIN teachers ts ON ts.teacher_id = p.substitute_teacher_id
        WHERE p.school_id=?
    """
    params: list[Any] = [school_id]
    if proxy_date is not None:
        sql += " AND p.proxy_date=?"
        params.append(_date_str(proxy_date))
    sql += " ORDER BY p.proxy_date DESC, s.start_time"
    with _LOCK, _connect() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def get_effective_assignment(slot_id: str, target_date: date | str | None = None) -> dict[str, Any] | None:
    slot = get_slot(slot_id)
    if not slot:
        return None
    d_str = _date_str(target_date)
    with _LOCK, _connect() as conn:
        px = conn.execute(
            "SELECT * FROM proxy_overrides WHERE proxy_date=? AND slot_id=?",
            (d_str, slot["slot_id"]),
        ).fetchone()
    if px:
        sub = get_teacher(px["substitute_teacher_id"])
        return {
            "teacher_id": px["substitute_teacher_id"],
            "teacher_name": sub["name"] if sub else px["substitute_teacher_id"],
            "telegram_chat_id": sub["telegram_chat_id"] if sub else "",
            "is_proxy": True,
            "original_teacher_id": px["original_teacher_id"],
            "reason": px["reason"],
            "proxy_id": px["proxy_id"],
        }
    return {
        "teacher_id": slot["teacher_id"],
        "teacher_name": slot["teacher_name"],
        "telegram_chat_id": slot["teacher_chat_id"],
        "is_proxy": False,
        "original_teacher_id": slot["teacher_id"],
        "reason": "",
        "proxy_id": "",
    }


def mark_proxy_notified(proxy_id: str) -> None:
    init_db()
    with _LOCK, _connect() as conn:
        conn.execute("UPDATE proxy_overrides SET notified_at=? WHERE proxy_id=?", (_now_iso(), proxy_id))


def _minutes_of_day(hhmm: str) -> int:
    hh, mm = _parse_hhmm(hhmm)
    return hh * 60 + mm


def _intervals_overlap(s1: int, e1: int, s2: int, e2: int) -> bool:
    return s1 < e2 and s2 < e1


def _subjects_match(slot_subject: str, teacher_subjects: list[str], taught_subjects: set[str]) -> bool:
    ss = _normalize_subject(slot_subject).lower()
    if not ss:
        return False
    ss_root = ss[:4] if len(ss) >= 4 else ss
    for cand in list(teacher_subjects or []) + list(taught_subjects):
        cs = _normalize_subject(cand).lower()
        if not cs:
            continue
        if cs == ss or cs in ss or ss in cs:
            return True
        if len(cs) >= 4 and len(ss) >= 4 and cs[:4] == ss_root:
            return True
    return False


def find_available_substitutes(
    slot_id: str,
    target_date: date | str | None = None,
    *,
    exclude_teacher_ids: set[str] | None = None,
    tentative_busy: dict[str, list[tuple[int, int, str]]] | None = None,
    school_id: str = DEFAULT_SCHOOL_ID,
) -> dict[str, Any]:
    """Find every active teacher who is FREE during `slot_id` on `target_date`.

    Checks BOTH regular timetable slots AND already-assigned proxy overrides
    using real minute-interval overlap (so staggered periods never double-book),
    and ranks free teachers transparently by subject match, section/grade
    familiarity, back-to-back buffer, and lower daily workload.
    """
    init_db()
    slot = get_slot(slot_id)
    if not slot:
        raise ValueError(f"Timetable slot '{slot_id}' not found.")
    d_str = _date_str(target_date)
    d_obj = date.fromisoformat(d_str)
    s_start = _minutes_of_day(slot["start_time"])
    s_end = _minutes_of_day(slot["end_time"])
    if s_end <= s_start:
        s_end = s_start + 45

    excluded = set(exclude_teacher_ids or set())
    if slot.get("teacher_id"):
        excluded.add(slot["teacher_id"])

    all_teachers = list_teachers(school_id=school_id, active_only=True)
    all_slots = list_slots(school_id=school_id)
    day_slots = list_slots(day=d_obj.weekday(), school_id=school_id, target_date=d_str)

    # Precompute teacher familiarity across entire week
    taught_subjects: dict[str, set[str]] = {}
    taught_sections: dict[str, set[str]] = {}
    taught_grades: dict[str, set[str]] = {}
    for sl in all_slots:
        tid = sl.get("teacher_id") or ""
        if not tid:
            continue
        taught_subjects.setdefault(tid, set()).add(sl["subject"])
        taught_sections.setdefault(tid, set()).add(sl["section_id"])
        if sl.get("grade"):
            taught_grades.setdefault(tid, set()).add(sl["grade"].lower())

    # Build effective schedule map for `d_str` (honoring existing proxies!)
    day_busy_map: dict[str, list[tuple[int, int, str]]] = {}
    for sl in day_slots:
        if not sl.get("enabled", True):
            continue
        eff_tid = sl.get("effective_teacher_id") or sl.get("teacher_id") or ""
        if not eff_tid:
            continue
        st = _minutes_of_day(sl["start_time"])
        et = _minutes_of_day(sl["end_time"])
        if et <= st:
            et = st + 45
        tag = f"{'Proxy ' if sl.get('is_proxy') else 'Teaching '}{sl['section_name']} {sl['subject']} ({sl['start_time']}–{sl['end_time']})"
        day_busy_map.setdefault(eff_tid, []).append((st, et, tag))

    # Merge any tentative assignments (used by absence cover planner)
    if tentative_busy:
        for tid, items in tentative_busy.items():
            day_busy_map.setdefault(tid, []).extend(items)

    available: list[dict[str, Any]] = []
    busy: list[dict[str, Any]] = []

    for t in all_teachers:
        tid = t["teacher_id"]
        if tid in excluded:
            continue
        sched = day_busy_map.get(tid, [])
        conflicts = [tag for st, et, tag in sched if _intervals_overlap(s_start, s_end, st, et)]
        if conflicts:
            busy.append({
                "teacher_id": tid,
                "name": t["name"],
                "subjects": t["subjects"],
                "reason": conflicts[0],
            })
            continue

        subj_match = _subjects_match(slot["subject"], t["subjects"], taught_subjects.get(tid, set()))
        knows_sec = slot["section_id"] in taught_sections.get(tid, set())
        knows_grade = bool(slot.get("grade")) and slot["grade"].lower() in taught_grades.get(tid, set())
        daily_load = len(sched)
        back_to_back = any(abs(et - s_start) <= 5 or abs(s_end - st) <= 5 for st, et, _ in sched)

        score = 0
        reasons: list[str] = []
        if subj_match:
            score += 100
            reasons.append(f"Teaches {slot['subject']}")
        if knows_sec:
            score += 25
            reasons.append(f"Knows {slot['section_name']}")
        elif knows_grade:
            score += 12
            reasons.append(f"Teaches {slot['grade']}")
        if not back_to_back:
            score += 10
            reasons.append(f"Free buffer around {slot['start_time']}–{slot['end_time']}")
        else:
            reasons.append("Back-to-back period")
        score -= daily_load * 6
        reasons.append(f"{daily_load} period(s) today")

        available.append({
            "teacher_id": tid,
            "name": t["name"],
            "telegram_chat_id": t["telegram_chat_id"],
            "subjects": t["subjects"],
            "subject_match": subj_match,
            "knows_section": knows_sec,
            "knows_grade": knows_grade,
            "back_to_back": back_to_back,
            "daily_load": daily_load,
            "score": score,
            "reasons": reasons,
        })

    available.sort(key=lambda c: (-c["score"], c["daily_load"], c["name"].lower()))
    busy.sort(key=lambda c: c["name"].lower())
    return {
        "slot": slot,
        "date": d_str,
        "available": available,
        "busy": busy,
    }


def auto_assign_proxy(
    slot_id: str,
    proxy_date: date | str | None = None,
    *,
    reason: str = "",
    school_id: str = DEFAULT_SCHOOL_ID,
) -> dict[str, Any]:
    """Automatically assign the top-ranked free teacher for `slot_id` on `proxy_date`."""
    res = find_available_substitutes(slot_id, target_date=proxy_date, school_id=school_id)
    avail = res.get("available") or []
    if not avail:
        raise ValueError("No free teachers are available during this period.")
    best = avail[0]
    px = assign_proxy(slot_id, best["teacher_id"], proxy_date=proxy_date, reason=reason, school_id=school_id)
    px["match"] = best
    return px


def build_absence_cover_plan(
    absent_teacher: str,
    target_date: date | str | None = None,
    *,
    school_id: str = DEFAULT_SCHOOL_ID,
) -> dict[str, Any]:
    """Generate a conflict-free substitute cover plan for every period an absent teacher has."""
    tch = get_teacher(absent_teacher, school_id=school_id)
    if not tch:
        raise ValueError(f"Teacher '{absent_teacher}' not found.")
    d_str = _date_str(target_date)
    d_obj = date.fromisoformat(d_str)
    slots = [
        sl for sl in list_slots(day=d_obj.weekday(), school_id=school_id, target_date=d_str)
        if sl.get("enabled", True) and (sl.get("effective_teacher_id") or sl.get("teacher_id")) == tch["teacher_id"]
    ]
    tentative_busy: dict[str, list[tuple[int, int, str]]] = {}
    plan: list[dict[str, Any]] = []
    for sl in slots:
        found = find_available_substitutes(
            sl["slot_id"],
            target_date=d_str,
            exclude_teacher_ids={tch["teacher_id"]},
            tentative_busy=tentative_busy,
            school_id=school_id,
        )
        best = found["available"][0] if found["available"] else None
        if best is not None:
            st = _minutes_of_day(sl["start_time"])
            et = _minutes_of_day(sl["end_time"])
            if et <= st:
                et = st + 45
            tentative_busy.setdefault(best["teacher_id"], []).append(
                (st, et, f"Planned cover {sl['section_name']} {sl['subject']} ({sl['start_time']}–{sl['end_time']})")
            )
        plan.append({
            "slot": sl,
            "recommended": best,
            "alternatives": found["available"][1:4],
            "busy_count": len(found["busy"]),
        })
    return {
        "absent_teacher": tch,
        "date": d_str,
        "periods": plan,
    }


# ── Syllabus Topics ─────────────────────────────────────────────────────────

def upsert_syllabus_topic(
    grade: str,
    subject: str,
    seq: int,
    topic_title: str,
    chapter: str = "",
    subtopics: list[str] | str | None = None,
    school_id: str = DEFAULT_SCHOOL_ID,
) -> dict[str, Any]:
    init_db()
    clean_grade = _extract_grade(grade, grade)
    clean_subj = _normalize_subject(subject)
    clean_title = str(topic_title or "").strip()
    if not (clean_grade and clean_subj and clean_title):
        raise ValueError("grade, subject, and topic_title are required.")
    if isinstance(subtopics, str):
        subs = [x.strip() for x in re.split(r"[;|]+", subtopics) if x.strip()]
    else:
        subs = [str(x).strip() for x in (subtopics or []) if str(x).strip()]
    tid = f"top-{_slug(clean_grade)}-{_slug(clean_subj)}-{int(seq):03d}"
    with _LOCK, _connect() as conn:
        conn.execute(
            """INSERT INTO syllabus_topics
               (topic_id, school_id, grade, subject, seq, chapter, topic_title, subtopics_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(topic_id) DO UPDATE SET
                 chapter=excluded.chapter,
                 topic_title=excluded.topic_title,
                 subtopics_json=excluded.subtopics_json""",
            (tid, school_id, clean_grade, clean_subj, int(seq),
             str(chapter or "").strip(), clean_title, json.dumps(subs, ensure_ascii=False)),
        )
        r = conn.execute("SELECT * FROM syllabus_topics WHERE topic_id=?", (tid,)).fetchone()
    return _row_topic(r)


def _row_topic(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "topic_id": row["topic_id"],
        "school_id": row["school_id"],
        "grade": row["grade"],
        "subject": row["subject"],
        "seq": int(row["seq"]),
        "chapter": row["chapter"],
        "topic_title": row["topic_title"],
        "subtopics": json.loads(row["subtopics_json"] or "[]"),
    }


def list_syllabus(grade: str = "", subject: str = "", school_id: str = DEFAULT_SCHOOL_ID) -> list[dict[str, Any]]:
    init_db()
    sql = "SELECT * FROM syllabus_topics WHERE school_id=?"
    params: list[Any] = [school_id]
    if grade:
        sql += " AND lower(grade)=lower(?)"
        params.append(_extract_grade(grade, grade))
    if subject:
        sql += " AND lower(subject)=lower(?)"
        params.append(_normalize_subject(subject))
    sql += " ORDER BY grade, subject, seq"
    with _LOCK, _connect() as conn:
        return [_row_topic(r) for r in conn.execute(sql, params).fetchall()]


def _topic_match_idx(topics: list[dict[str, Any]], query: str) -> int:
    q = str(query or "").strip().lower()
    if not q or not topics:
        return -1
    for i, t in enumerate(topics):
        if t["topic_title"].lower() == q:
            return i
    q_tokens = set(re.findall(r"[a-z0-9]+", q))
    best_i, best_score = -1, 0.0
    for i, t in enumerate(topics):
        title_low = t["topic_title"].lower()
        if q in title_low or title_low in q:
            return i
        t_tokens = set(re.findall(r"[a-z0-9]+", title_low + " " + t["chapter"].lower()))
        if q_tokens and t_tokens:
            score = len(q_tokens & t_tokens) / max(1, len(q_tokens | t_tokens))
            if score > best_score and score >= 0.34:
                best_i, best_score = i, score
    return best_i


def suggest_next_topic(
    section_id_or_name: str,
    subject: str,
    current_topic: str = "",
    status: str = "done",
    school_id: str = DEFAULT_SCHOOL_ID,
) -> str:
    sec = get_section(section_id_or_name, school_id)
    grade = sec["grade"] if sec else _extract_grade(section_id_or_name)
    st = str(status or "done").strip().lower()
    if st in ("partial", "halfway", "in_progress") and current_topic:
        return f"Continue: {current_topic}"
    if st == "skipped" and current_topic:
        return current_topic
    topics = list_syllabus(grade=grade, subject=subject, school_id=school_id)
    if not topics:
        return ""
    if not current_topic:
        return topics[0]["topic_title"]
    idx = _topic_match_idx(topics, current_topic)
    if 0 <= idx < len(topics) - 1:
        return topics[idx + 1]["topic_title"]
    if idx == len(topics) - 1:
        return f"Revision & Practice: {topics[idx]['chapter'] or topics[idx]['topic_title']}"
    return ""


# ── Lecture Progress Log ────────────────────────────────────────────────────

def record_lecture_progress(
    section: str,
    subject: str,
    last_topic: str,
    *,
    status: str = "done",
    next_topic: str = "",
    teacher_id: str = "",
    slot_id: str = "",
    taught_date: date | str | None = None,
    hw_summary: str = "",
    weak_point: str = "",
    board_page_ref: str = "",
    source: str = "manual",
    school_id: str = DEFAULT_SCHOOL_ID,
) -> dict[str, Any]:
    init_db()
    clean_subj = _normalize_subject(subject)
    topic = str(last_topic or "").strip()
    if not (section and clean_subj and topic):
        raise ValueError("section, subject, and last_topic are required.")
    sec = get_section(section, school_id) or upsert_section(section, school_id=school_id)
    st = str(status or "done").strip().lower()
    if st in ("finished", "completed", "done"):
        st = "done"
    elif st in ("halfway", "partial", "continue", "in_progress"):
        st = "partial"
    elif st in ("skipped", "changed", "postponed"):
        st = "skipped"
    else:
        st = "done"
    d_str = _date_str(taught_date)
    computed_next = str(next_topic or "").strip() or suggest_next_topic(
        sec["section_id"], clean_subj, current_topic=topic, status=st, school_id=school_id,
    )
    lid = f"log-{uuid.uuid4().hex[:8]}"
    now_iso = _now_iso()
    with _LOCK, _connect() as conn:
        conn.execute(
            """INSERT INTO lecture_log
               (log_id, school_id, section_id, subject, teacher_id, slot_id, taught_date,
                last_topic, status, next_topic, hw_summary, weak_point, board_page_ref, source, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (lid, school_id, sec["section_id"], clean_subj, str(teacher_id or ""),
             str(slot_id or ""), d_str, topic, st, computed_next,
             str(hw_summary or "").strip(), str(weak_point or "").strip(),
             str(board_page_ref or "").strip(), str(source or "manual"), now_iso),
        )
        r = conn.execute(
            """SELECT l.*, sec.name AS section_name, sec.grade AS grade,
                      COALESCE(t.name, '') AS teacher_name
               FROM lecture_log l
               LEFT JOIN sections sec ON sec.section_id = l.section_id
               LEFT JOIN teachers t ON t.teacher_id = l.teacher_id
               WHERE l.log_id=?""",
            (lid,),
        ).fetchone()
    return dict(r) if r else {}


def get_latest_progress(
    section_id_or_name: str,
    subject: str,
    school_id: str = DEFAULT_SCHOOL_ID,
) -> dict[str, Any] | None:
    sec = get_section(section_id_or_name, school_id)
    if not sec:
        return None
    clean_subj = _normalize_subject(subject)
    init_db()
    with _LOCK, _connect() as conn:
        r = conn.execute(
            """SELECT l.*, sec.name AS section_name, sec.grade AS grade,
                      COALESCE(t.name, '') AS teacher_name
               FROM lecture_log l
               LEFT JOIN sections sec ON sec.section_id = l.section_id
               LEFT JOIN teachers t ON t.teacher_id = l.teacher_id
               WHERE l.school_id=? AND l.section_id=? AND lower(l.subject)=lower(?)
               ORDER BY l.taught_date DESC, l.updated_at DESC, l.rowid DESC LIMIT 1""",
            (school_id, sec["section_id"], clean_subj),
        ).fetchone()
    return dict(r) if r else None


def has_log_for_date(section_id: str, subject: str, taught_date: str,
                     school_id: str = DEFAULT_SCHOOL_ID) -> bool:
    init_db()
    with _LOCK, _connect() as conn:
        r = conn.execute(
            """SELECT 1 FROM lecture_log
               WHERE school_id=? AND section_id=? AND lower(subject)=lower(?) AND taught_date=? LIMIT 1""",
            (school_id, section_id, _normalize_subject(subject), taught_date),
        ).fetchone()
    return r is not None


def list_recent_progress(limit: int = 20, section_id: str = "",
                         subject: str = "", school_id: str = DEFAULT_SCHOOL_ID) -> list[dict[str, Any]]:
    init_db()
    sql = """
        SELECT l.*, sec.name AS section_name, sec.grade AS grade,
               COALESCE(t.name, '') AS teacher_name
        FROM lecture_log l
        LEFT JOIN sections sec ON sec.section_id = l.section_id
        LEFT JOIN teachers t ON t.teacher_id = l.teacher_id
        WHERE l.school_id=?
    """
    params: list[Any] = [school_id]
    if section_id:
        sql += " AND l.section_id=?"
        params.append(section_id)
    if subject:
        sql += " AND lower(l.subject)=lower(?)"
        params.append(_normalize_subject(subject))
    sql += " ORDER BY l.taught_date DESC, l.updated_at DESC, l.rowid DESC LIMIT ?"
    params.append(max(1, min(200, int(limit or 20))))
    with _LOCK, _connect() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def get_pacing_overview(grade: str = "", subject: str = "",
                        school_id: str = DEFAULT_SCHOOL_ID) -> list[dict[str, Any]]:
    """Compare topic progress across sections sharing the same (grade, subject)."""
    init_db()
    secs = list_sections(school_id)
    if grade:
        g_norm = _extract_grade(grade, grade).lower()
        secs = [s for s in secs if s["grade"].lower() == g_norm]
    slots = list_slots(school_id=school_id)
    pairs: set[tuple[str, str, str]] = set()
    for sl in slots:
        sec = next((s for s in secs if s["section_id"] == sl["section_id"]), None)
        if not sec:
            continue
        if subject and sl["subject"].lower() != subject.lower():
            continue
        pairs.add((sec["grade"], sl["subject"], sec["section_id"]))
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for grd, subj, sid in sorted(pairs):
        sec = next(s for s in secs if s["section_id"] == sid)
        topics = list_syllabus(grade=grd, subject=subj, school_id=school_id)
        latest = get_latest_progress(sid, subj, school_id=school_id)
        seq = 0
        if latest and topics:
            idx = _topic_match_idx(topics, latest["last_topic"])
            if idx >= 0:
                seq = topics[idx]["seq"]
        groups.setdefault((grd, subj), []).append({
            "section_id": sid,
            "section_name": sec["name"],
            "grade": grd,
            "subject": subj,
            "last_topic": latest["last_topic"] if latest else "",
            "next_topic": latest["next_topic"] if latest else (topics[0]["topic_title"] if topics else ""),
            "status": latest["status"] if latest else "not_started",
            "taught_date": latest["taught_date"] if latest else "",
            "seq": seq,
            "total_topics": len(topics),
            "periods_behind": 0,
        })
    out: list[dict[str, Any]] = []
    for (grd, subj), items in sorted(groups.items()):
        max_seq = max((it["seq"] for it in items), default=0)
        for it in items:
            if max_seq > 0 and it["seq"] < max_seq:
                it["periods_behind"] = max_seq - it["seq"]
        out.append({
            "grade": grd,
            "subject": subj,
            "total_topics": items[0]["total_topics"] if items else 0,
            "sections": items,
        })
    return out


# ── Walk-In Brief & Telegram Formatting ─────────────────────────────────────

def _latest_quiz_weak_point(subject: str = "", topic: str = "") -> str:
    try:
        from core.exit_quiz import latest_quiz_digest
        d = latest_quiz_digest() or {}
        if not d:
            return ""
        dt = str(d.get("topic") or "").lower()
        subj_low = str(subject or "").lower()
        topic_low = str(topic or "").lower()
        if (subj_low and subj_low in dt) or (topic_low and any(w in dt for w in topic_low.split() if len(w) > 3)):
            qs = d.get("questions") or []
            if qs:
                return f"Last exit quiz covered {d.get('topic')} ({len(qs)} Qs)"
        return ""
    except Exception:
        return ""


def build_walk_in_brief(
    slot_id: str,
    target_date: date | str | None = None,
    minutes_left: int | None = None,
    school_id: str = DEFAULT_SCHOOL_ID,
) -> dict[str, Any]:
    slot = get_slot(slot_id)
    if not slot:
        raise ValueError(f"Slot '{slot_id}' not found.")
    d_str = _date_str(target_date)
    eff = get_effective_assignment(slot["slot_id"], d_str) or {}
    latest = get_latest_progress(slot["section_id"], slot["subject"], school_id=school_id)
    next_topic = (
        latest["next_topic"]
        if (latest and latest.get("next_topic"))
        else suggest_next_topic(slot["section_id"], slot["subject"],
                                current_topic=latest["last_topic"] if latest else "",
                                status=latest["status"] if latest else "done",
                                school_id=school_id)
    )
    weak_point = (latest.get("weak_point") if latest else "") or _latest_quiz_weak_point(
        slot["subject"], latest["last_topic"] if latest else next_topic,
    )
    pacing_note = ""
    for grp in get_pacing_overview(grade=slot["grade"], subject=slot["subject"], school_id=school_id):
        this_sec = next((s for s in grp["sections"] if s["section_id"] == slot["section_id"]), None)
        if this_sec and this_sec["periods_behind"] > 0:
            leader = max(grp["sections"], key=lambda s: s["seq"])
            pacing_note = f"{slot['section_name']} is {this_sec['periods_behind']} topic(s) behind {leader['section_name']}"
    head = "🔁 Proxy Lecture Brief" if eff.get("is_proxy") else "⏰ Next Lecture Brief"
    when_txt = ""
    if minutes_left is not None:
        when_txt = " (now)" if minutes_left <= 0 else f" (in {minutes_left} min)"
    lines = [
        f"{head}{when_txt}",
        f"{slot['section_name']} · {slot['subject']} · {slot['start_time']}–{slot['end_time']}"
        + (f" · Room {slot['room']}" if slot["room"] else ""),
    ]
    if eff.get("teacher_name"):
        role = "Substitute" if eff.get("is_proxy") else "Teacher"
        lines.append(f"{role}: {eff['teacher_name']}")
    if eff.get("is_proxy") and eff.get("reason"):
        lines.append(f"Reason: {eff['reason']}")
    if latest:
        st_lbl = {"done": "Completed", "partial": "In progress", "skipped": "Skipped"}.get(latest["status"], latest["status"])
        lines.append(f"Last time ({latest['taught_date']}): {latest['last_topic']} [{st_lbl}]")
        if latest.get("hw_summary"):
            lines.append(f"Homework: {latest['hw_summary']}")
    else:
        lines.append("Last time: Not logged yet — reply with where you stopped or tap after class.")
    if next_topic:
        lines.append(f"Continue with: {next_topic}")
    if weak_point:
        lines.append(f"Watch out: {weak_point}")
    if pacing_note:
        lines.append(f"Pacing: {pacing_note}")
    reply_markup = {
        "inline_keyboard": [
            [{"text": "🚀 Open Board Ready", "callback_data": f"hub:prep:{slot['slot_id']}:{d_str}"}],
        ]
    }
    return {
        "slot_id": slot["slot_id"],
        "date": d_str,
        "section_id": slot["section_id"],
        "section_name": slot["section_name"],
        "grade": slot["grade"],
        "subject": slot["subject"],
        "room": slot["room"],
        "start_time": slot["start_time"],
        "end_time": slot["end_time"],
        "teacher_id": eff.get("teacher_id", ""),
        "teacher_name": eff.get("teacher_name", ""),
        "teacher_chat_id": eff.get("telegram_chat_id", ""),
        "is_proxy": bool(eff.get("is_proxy")),
        "last_topic": latest["last_topic"] if latest else "",
        "last_status": latest["status"] if latest else "",
        "hw_summary": latest["hw_summary"] if latest else "",
        "board_page_ref": latest["board_page_ref"] if latest else "",
        "next_topic": next_topic,
        "weak_point": weak_point,
        "pacing_note": pacing_note,
        "text": "\n".join(lines),
        "reply_markup": reply_markup,
    }


def build_post_lecture_checkin(slot_id: str, target_date: date | str | None = None) -> dict[str, Any]:
    brief = build_walk_in_brief(slot_id, target_date=target_date)
    d_str = brief["date"]
    planned = brief["next_topic"] or brief["last_topic"] or "today's planned topic"
    text = (
        f"📝 Quick check-in: {brief['section_name']} · {brief['subject']} ({brief['start_time']}–{brief['end_time']})\n"
        f"Planned: {planned}\n"
        "Tap below — or reply with `stopped at <topic>` to update manually:"
    )
    reply_markup = {
        "inline_keyboard": [
            [
                {"text": "✅ Finished", "callback_data": f"hub:log:{slot_id}:{d_str}:done"},
                {"text": "⏸ Halfway", "callback_data": f"hub:log:{slot_id}:{d_str}:partial"},
            ],
            [
                {"text": "⏭ Skipped / Changed", "callback_data": f"hub:log:{slot_id}:{d_str}:skipped"},
            ],
        ]
    }
    return {
        "slot_id": slot_id,
        "date": d_str,
        "section_name": brief["section_name"],
        "subject": brief["subject"],
        "planned_topic": planned,
        "teacher_id": brief["teacher_id"],
        "teacher_chat_id": brief["teacher_chat_id"],
        "text": text,
        "reply_markup": reply_markup,
    }


# ── Due Alerts & Dedup ──────────────────────────────────────────────────────

def is_alert_sent(alert_key: str) -> bool:
    init_db()
    with _LOCK, _connect() as conn:
        return conn.execute("SELECT 1 FROM sent_alerts WHERE alert_key=?", (alert_key,)).fetchone() is not None


def mark_alert_sent(alert_key: str, kind: str) -> None:
    init_db()
    with _LOCK, _connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO sent_alerts (alert_key, kind, sent_at) VALUES (?, ?, ?)",
            (alert_key, kind, _now_iso()),
        )


def due_pre_lecture_alerts(now: datetime | None = None, grace_seconds: int = 120,
                           school_id: str = DEFAULT_SCHOOL_ID) -> list[dict[str, Any]]:
    now = now or datetime.now()
    d_str = now.date().isoformat()
    out: list[dict[str, Any]] = []
    for sl in list_slots(day=now.weekday(), school_id=school_id, target_date=d_str):
        if not sl["enabled"]:
            continue
        try:
            hh, mm = _parse_hhmm(sl["start_time"])
        except ValueError:
            continue
        start = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        remind_at = start - timedelta(minutes=int(sl["minutes_before"] or 5))
        if remind_at <= now <= start + timedelta(seconds=grace_seconds):
            eff_tid = sl.get("effective_teacher_id") or sl["teacher_id"]
            key = f"pre:{d_str}:{sl['slot_id']}:{eff_tid or 'default'}"
            if is_alert_sent(key):
                continue
            mins_left = max(0, int((start - now).total_seconds() // 60))
            brief = build_walk_in_brief(sl["slot_id"], target_date=d_str, minutes_left=mins_left, school_id=school_id)
            brief["alert_key"] = key
            brief["minutes_left"] = mins_left
            out.append(brief)
    return out


def due_post_lecture_checkins(now: datetime | None = None, delay_minutes: int = 2,
                              window_minutes: int = 25, school_id: str = DEFAULT_SCHOOL_ID) -> list[dict[str, Any]]:
    now = now or datetime.now()
    d_str = now.date().isoformat()
    out: list[dict[str, Any]] = []
    for sl in list_slots(day=now.weekday(), school_id=school_id, target_date=d_str):
        if not sl["enabled"]:
            continue
        if has_log_for_date(sl["section_id"], sl["subject"], d_str, school_id=school_id):
            continue
        try:
            eh, em = _parse_hhmm(sl["end_time"])
        except ValueError:
            continue
        end_dt = now.replace(hour=eh, minute=em, second=0, microsecond=0)
        fire_at = end_dt + timedelta(minutes=max(0, delay_minutes))
        expire_at = end_dt + timedelta(minutes=max(delay_minutes + 1, window_minutes))
        if fire_at <= now <= expire_at:
            eff_tid = sl.get("effective_teacher_id") or sl["teacher_id"]
            key = f"post:{d_str}:{sl['slot_id']}:{eff_tid or 'default'}"
            if is_alert_sent(key):
                continue
            chk = build_post_lecture_checkin(sl["slot_id"], target_date=d_str)
            chk["alert_key"] = key
            out.append(chk)
    return out


# ── Telegram Inline Callbacks & DM Overrides ────────────────────────────────

def handle_telegram_callback(callback_data: str, chat_id: str = "",
                             board_prep_cb=None) -> tuple[bool, str, str]:
    """Process `hub:...` inline keyboard taps.

    Returns ``(handled, toast_answer, reply_message)``.
    """
    raw = str(callback_data or "").strip()
    if not raw.startswith("hub:"):
        return False, "", ""
    parts = raw.split(":")
    action = parts[1] if len(parts) > 1 else ""
    if action == "log" and len(parts) >= 5:
        slot_id, d_str, status = parts[2], parts[3], parts[4]
        slot = get_slot(slot_id)
        if not slot:
            return True, "Slot not found", "Could not find that timetable period."
        eff = get_effective_assignment(slot_id, d_str) or {}
        brief = build_walk_in_brief(slot_id, target_date=d_str)
        planned = brief["next_topic"] or brief["last_topic"] or slot["subject"]
        rec = record_lecture_progress(
            slot["section_id"], slot["subject"], planned,
            status=status, teacher_id=eff.get("teacher_id", ""),
            slot_id=slot_id, taught_date=d_str, source="telegram_button",
        )
        if chat_id and status in ("partial", "skipped"):
            _PENDING_REPLY[str(chat_id)] = {
                "section_id": slot["section_id"],
                "subject": slot["subject"],
                "slot_id": slot_id,
                "date": d_str,
                "teacher_id": eff.get("teacher_id", ""),
            }
        nxt = f"\nNext time: {rec['next_topic']}" if rec.get("next_topic") else ""
        if status == "done":
            return True, "Logged as Finished", f"✅ Saved {slot['section_name']} · {slot['subject']}: Finished '{planned}'.{nxt}"
        if status == "partial":
            return True, "Logged as Halfway", f"⏸ Saved {slot['section_name']} · {slot['subject']}: Halfway through '{planned}'. Reply with exact stopping point if needed.{nxt}"
        return True, "Marked Skipped", f"⏭ Marked {slot['section_name']} · {slot['subject']} skipped/changed. Reply with `stopped at <topic>` to set the actual topic."
    if action == "prep" and len(parts) >= 3:
        slot_id = parts[2]
        d_str = parts[3] if len(parts) >= 4 else date.today().isoformat()
        brief = build_walk_in_brief(slot_id, target_date=d_str)
        if callable(board_prep_cb):
            try:
                board_prep_cb(brief)
                return True, "Board ready", f"🚀 Smart Blackboard prepared for {brief['section_name']} · {brief['subject']} ({brief['next_topic'] or 'New Lesson'})."
            except Exception as exc:
                return True, "Could not open board", f"Board prep failed: {exc}"
        return True, "Brief loaded", f"🚀 Walk-in brief ready:\n{brief['text']}"
    return True, "Unknown action", "Unknown School Hub button action."


def handle_teacher_dm(text: str, chat_id: str) -> tuple[bool, str]:
    """Handle natural topic updates and `/next` from registered teachers' private DMs."""
    raw = str(text or "").strip()
    cid = str(chat_id or "").strip()
    if not raw or not cid:
        return False, ""
    low = raw.lower()
    teacher = find_teacher_by_chat_id(cid)
    if not teacher and cid not in _PENDING_REPLY:
        return False, ""

    if low in ("/myday", "/next", "my classes", "next class"):
        today_slots = list_slots(day=date.today().weekday(),
                                 teacher_id=teacher["teacher_id"] if teacher else "",
                                 target_date=date.today())
        if not today_slots:
            return True, "No lectures scheduled for you today."
        chunks = [build_walk_in_brief(sl["slot_id"], target_date=date.today())["text"] for sl in today_slots]
        return True, "\n\n---\n\n".join(chunks)

    # Explicit pattern: "10-B Maths stopped at Word Problems" or "/last 10-B Maths | Word Problems"
    m = re.match(r"^(?:/last\s+)?([0-9]{1,2}\s*[- ]?[A-Za-z]|General)\s+([^|:]+?)\s*(?:\||stopped at|taught|finished|:)\s*(.+)$",
                 raw, flags=re.IGNORECASE)
    if m:
        sec_txt, subj_txt, topic_txt = m.group(1).strip(), m.group(2).strip(), m.group(3).strip()
        hw = ""
        hw_m = re.search(r"\b(?:hw|homework)\s*[:\-]?\s*(.+)$", topic_txt, flags=re.IGNORECASE)
        if hw_m:
            hw = hw_m.group(1).strip()
            topic_txt = topic_txt[:hw_m.start()].rstrip(" ,.;")
        rec = record_lecture_progress(
            sec_txt, subj_txt, topic_txt,
            status="partial" if "stopped at" in low else "done",
            teacher_id=teacher["teacher_id"] if teacher else "",
            hw_summary=hw,
            source="telegram_dm",
        )
        nxt = f" · Next: {rec['next_topic']}" if rec.get("next_topic") else ""
        return True, f"✅ Updated {rec['section_name']} · {rec['subject']}: {rec['last_topic']}{nxt}"

    # Context reply right after tapping Halfway / Skipped
    pending = _PENDING_REPLY.get(cid)
    if pending and (low.startswith(("stopped at", "last topic", "taught", "at ", "finished")) or len(raw) <= 80):
        if low.startswith("/"):
            return False, ""
        cleaned = re.sub(r"^(?:stopped at|last topic|taught|finished|at)\s*[:\-]?\s*", "", raw, flags=re.IGNORECASE).strip()
        if cleaned:
            _PENDING_REPLY.pop(cid, None)
            rec = record_lecture_progress(
                pending["section_id"], pending["subject"], cleaned,
                status="partial" if "stopped" in low else "done",
                teacher_id=pending.get("teacher_id", ""),
                slot_id=pending.get("slot_id", ""),
                taught_date=pending.get("date"),
                source="telegram_dm",
            )
            nxt = f"\nNext time: {rec['next_topic']}" if rec.get("next_topic") else ""
            return True, f"✅ Updated {rec['section_name']} · {rec['subject']}: {cleaned}{nxt}"
    return False, ""


# ── CSV Imports ─────────────────────────────────────────────────────────────

def import_timetable_csv(csv_text: str, school_id: str = DEFAULT_SCHOOL_ID) -> dict[str, Any]:
    """Bulk import timetable slots from CSV text (columns: day/days, time/start_time, end_time/duration_min, section/class, grade, subject, teacher, teacher_chat_id, room, minutes_before)."""
    init_db()
    reader = csv.DictReader(io.StringIO(str(csv_text or "").strip()))
    stats = {"added": 0, "skipped": 0, "errors": [], "teachers_created": 0, "sections_created": 0}
    if not reader.fieldnames:
        stats["errors"].append("CSV header row is missing.")
        return stats
    known_teachers = {t["name"].lower() for t in list_teachers(school_id)}
    known_sections = {s["name"].lower() for s in list_sections(school_id)}

    for idx, raw_row in enumerate(reader, start=2):
        row = {str(k or "").strip().lower(): str(v or "").strip() for k, v in raw_row.items()}
        subject = row.get("subject") or ""
        st = row.get("start_time") or row.get("time") or ""
        section = row.get("section") or row.get("class") or row.get("class_name") or row.get("classname") or ""
        if not (subject and st and section):
            stats["skipped"] += 1
            stats["errors"].append(f"Row {idx}: missing subject, time, or section.")
            continue
        days = parse_days(row.get("days") or row.get("day") or "mon-fri")
        teacher_name = row.get("teacher") or row.get("teacher_name") or ""
        teacher_chat = row.get("teacher_chat_id") or row.get("chat_id") or ""
        dur_raw = row.get("duration_min") or row.get("duration") or "45"
        lead_raw = row.get("minutes_before") or row.get("remind_before") or "5"
        try:
            dur = int(dur_raw)
        except ValueError:
            dur = 45
        try:
            lead = int(lead_raw)
        except ValueError:
            lead = 5
        sec_norm = _normalize_section_name(section).lower()
        try:
            for d in days:
                add_slot(
                    day=d,
                    start_time=st,
                    end_time=row.get("end_time") or "",
                    duration_min=dur,
                    section=section,
                    grade=row.get("grade") or "",
                    subject=subject,
                    teacher=teacher_name,
                    teacher_chat_id=teacher_chat,
                    room=row.get("room") or "",
                    minutes_before=lead,
                    school_id=school_id,
                )
                stats["added"] += 1
            if teacher_name and teacher_name.lower() not in known_teachers:
                known_teachers.add(teacher_name.lower())
                stats["teachers_created"] += 1
            if sec_norm and sec_norm not in known_sections:
                known_sections.add(sec_norm)
                stats["sections_created"] += 1
        except Exception as exc:
            stats["skipped"] += 1
            stats["errors"].append(f"Row {idx}: {exc}")
    return stats


def import_syllabus_csv(csv_text: str, school_id: str = DEFAULT_SCHOOL_ID) -> dict[str, Any]:
    """Bulk import ordered syllabus topics (columns: grade, subject, seq, chapter, topic/topic_title, subtopics)."""
    init_db()
    reader = csv.DictReader(io.StringIO(str(csv_text or "").strip()))
    stats = {"added": 0, "skipped": 0, "errors": []}
    if not reader.fieldnames:
        stats["errors"].append("CSV header row is missing.")
        return stats
    auto_seq: dict[tuple[str, str], int] = {}
    for idx, raw_row in enumerate(reader, start=2):
        row = {str(k or "").strip().lower(): str(v or "").strip() for k, v in raw_row.items()}
        grade = row.get("grade") or row.get("class") or ""
        subject = row.get("subject") or ""
        title = row.get("topic_title") or row.get("topic") or row.get("title") or ""
        if not (grade and subject and title):
            stats["skipped"] += 1
            stats["errors"].append(f"Row {idx}: missing grade, subject, or topic.")
            continue
        key = (_extract_grade(grade, grade).lower(), _normalize_subject(subject).lower())
        raw_seq = row.get("seq") or row.get("order") or ""
        if raw_seq.isdigit():
            seq = int(raw_seq)
            auto_seq[key] = max(auto_seq.get(key, 0), seq)
        else:
            seq = auto_seq.get(key, 0) + 1
            auto_seq[key] = seq
        try:
            upsert_syllabus_topic(
                grade=grade, subject=subject, seq=seq,
                topic_title=title, chapter=row.get("chapter") or "",
                subtopics=row.get("subtopics") or "", school_id=school_id,
            )
            stats["added"] += 1
        except Exception as exc:
            stats["skipped"] += 1
            stats["errors"].append(f"Row {idx}: {exc}")
    return stats


# ── Smart Blackboard Auto-Capture Hook ──────────────────────────────────────

def record_board_save_hook(
    *,
    title: str,
    subject: str,
    grade: str,
    pdf_path: str = "",
    pages: list[dict[str, Any]] | None = None,
    school_id: str = DEFAULT_SCHOOL_ID,
) -> dict[str, Any] | None:
    """Auto-log lecture progress when the teacher saves a taught Smart Blackboard lesson."""
    clean_subj = _normalize_subject(subject)
    clean_title = str(title or "").strip()
    if not (clean_subj and clean_title):
        return None
    init_db()
    # Try to infer section from grade/title (e.g. "10-A" or "Grade 10-B")
    sec_match = re.search(r"\b(\d{1,2}\s*[- ]?\s*[A-Za-z])\b", f"{grade} {clean_title}")
    target_sec = None
    if sec_match:
        target_sec = get_section(sec_match.group(1), school_id)
    if target_sec is None:
        today_slots = list_slots(day=date.today().weekday(), school_id=school_id)
        for sl in today_slots:
            if sl["subject"].lower() == clean_subj.lower():
                if not grade or _extract_grade(grade, grade).lower() == sl["grade"].lower():
                    target_sec = get_section(sl["section_id"], school_id)
                    break
    if target_sec is None:
        # Match any section registered for this subject+grade; do not invent bogus sections on solo test saves
        all_secs = list_sections(school_id)
        if all_secs and grade:
            g_norm = _extract_grade(grade, grade).lower()
            target_sec = next((s for s in all_secs if s["grade"].lower() == g_norm), None)
    if target_sec is None:
        return None

    hw_labels: list[str] = []
    for pg in (pages or []):
        for hw in (pg.get("hw_regions") or pg.get("hw_tags") or []):
            hw_labels.append(str(hw.get("label") or "HW"))
    hw_summary = f"{len(hw_labels)} homework box(es) tagged on board" if hw_labels else ""
    weak = _latest_quiz_weak_point(clean_subj, clean_title)
    return record_lecture_progress(
        target_sec["section_id"], clean_subj, clean_title,
        status="done",
        hw_summary=hw_summary,
        weak_point=weak,
        board_page_ref=str(pdf_path or ""),
        source="smart_board_save",
        school_id=school_id,
    )


# ── Snapshot for FastAPI / Backstage UI / Future Expo App ───────────────────

def get_hub_snapshot(target_date: date | str | None = None,
                     school_id: str = DEFAULT_SCHOOL_ID) -> dict[str, Any]:
    init_db()
    d_obj = date.fromisoformat(_date_str(target_date))
    d_str = d_obj.isoformat()
    today_slots = list_slots(day=d_obj.weekday(), school_id=school_id, target_date=d_str)
    briefs = [build_walk_in_brief(sl["slot_id"], target_date=d_str, school_id=school_id) for sl in today_slots]
    return {
        "school_id": school_id,
        "date": d_str,
        "day_name": _DAY_LONG[d_obj.weekday()],
        "teachers": list_teachers(school_id),
        "sections": list_sections(school_id),
        "today_schedule": briefs,
        "all_slots": list_slots(school_id=school_id),
        "proxies": list_proxies(proxy_date=d_str, school_id=school_id),
        "recent_logs": list_recent_progress(limit=20, school_id=school_id),
        "pacing": get_pacing_overview(school_id=school_id),
        "syllabus_count": len(list_syllabus(school_id=school_id)),
    }
