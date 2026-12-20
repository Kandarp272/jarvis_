"""TEJAS-in-Python persistence layer (Phase 0).

Three JSON files under ``memory/`` replace the Electron app's localStorage:

* ``tejas_faces.json``      — enrolled students + 512-d embedding(s) each
* ``tejas_attendance.json`` — flat present/absent records (one row per
  student per day, exactly like TEJAS's ``face_attendance_records``)
* ``tejas_behavior.json``   — transition-only behaviour events (cap 5000)

Semantics are ported 1:1 from TEJAS ``src/utils/storage.ts`` so the CSV
exports open identically in Excel and the roster import round-trips.

This module is a helper (no ``TOOL`` dict) — ``core/action_loader.py``
silently ignores it. Thread-safe; writes are atomic (tmp + replace).
"""
from __future__ import annotations

import csv
import json
import os
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

_LOCK = threading.Lock()

_FACES_FILE = "tejas_faces.json"
_ATTENDANCE_FILE = "tejas_attendance.json"
_BEHAVIOR_FILE = "tejas_behavior.json"

MAX_BEHAVIOR_EVENTS = 5000
MAX_ATTENDANCE_RECORDS = 10000  # runaway guard normal use never approaches

_VALID_BEHAVIOR = ("ATTENTIVE", "INATTENTIVE", "BORED", "SLEEPING", "DROWSY")


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


def _memory_dir(root: Path | None = None) -> Path:
    d = (root or _base_dir()) / "memory"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _today() -> str:
    return datetime.now().date().isoformat()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ── low-level JSON helpers ──────────────────────────────────────────────────

def _read(path: Path, default: dict) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except FileNotFoundError:
        pass
    except Exception as e:
        print(f"[tejas_store] read failed ({path.name}): {e}")
    return dict(default)


def _write_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.stem, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# ── faces ───────────────────────────────────────────────────────────────────

def _norm_student(raw: dict) -> dict:
    raw = dict(raw or {})
    desc = raw.get("descriptor") or []
    descs = raw.get("descriptors") or []
    if not descs and desc:
        descs = [desc]
    try:
        desc_list = [float(v) for v in desc]
    except (TypeError, ValueError):
        desc_list = []
    clean_descs = []
    for d in descs:
        try:
            clean_descs.append([float(v) for v in d])
        except (TypeError, ValueError):
            continue
    if not clean_descs and desc_list:
        clean_descs = [desc_list]
    return {
        "id": str(raw.get("id") or ""),
        "name": str(raw.get("name") or ""),
        "rollNo": str(raw.get("rollNo") or raw.get("id") or ""),
        "grNumber": str(raw.get("grNumber") or ""),
        "className": str(raw.get("className") or ""),
        "division": str(raw.get("division") or ""),
        "mobile": str(raw.get("mobile") or ""),
        "parent_name": str(raw.get("parent_name") or raw.get("parentName") or ""),
        "telegram_chat_id": str(raw.get("telegram_chat_id") or raw.get("telegramChatId") or ""),
        "enrolled_at": str(raw.get("enrolled_at") or ""),
        "descriptor": desc_list,
        "descriptors": clean_descs,
    }


def load_students(root: Path | None = None) -> list[dict]:
    """All enrolled students, oldest first, schema-normalized."""
    with _LOCK:
        data = _read(_memory_dir(root) / _FACES_FILE, {"students": []})
    students = data.get("students")
    if not isinstance(students, list):
        return []
    return [_norm_student(s) for s in students if isinstance(s, dict)]


def _save_students(students: list[dict], root: Path | None = None) -> None:
    with _LOCK:
        _write_atomic(_memory_dir(root) / _FACES_FILE, {"students": students})


def add_student(student: dict, root: Path | None = None) -> dict:
    """Append a student. Raises ValueError on blank name or duplicate id/GR.

    The embedding itself is validated in Phase 1 (engine); here we only
    require the identity fields so CSV roster import works standalone.
    """
    s = _norm_student(student)
    if not s["name"].strip():
        raise ValueError("Student name is required.")
    if not s["id"].strip():
        s["id"] = s["rollNo"].strip() or f"stu-{int(time.time() * 1000)}"
        s["rollNo"] = s["rollNo"] or s["id"]
    students = load_students(root)
    ids = {x["id"].lower() for x in students if x["id"]}
    if s["id"].lower() in ids:
        raise ValueError(f"Duplicate student id '{s['id']}'.")
    if s["grNumber"]:
        grs = {x["grNumber"].lower() for x in students if x["grNumber"]}
        if s["grNumber"].lower() in grs:
            raise ValueError(f"GR Number {s['grNumber']} is already registered.")
    if not s["enrolled_at"]:
        s["enrolled_at"] = _today()
    students.append(s)
    _save_students(students, root)
    return s


def delete_student(student_id: str, root: Path | None = None) -> bool:
    """Remove face data. Past attendance/behaviour rows are kept (TEJAS rule)."""
    students = load_students(root)
    kept = [s for s in students if s["id"] != student_id]
    if len(kept) == len(students):
        return False
    _save_students(kept, root)
    return True


def update_student_face(student_id: str, descriptors: list[list[float]],
                        root: Path | None = None) -> bool:
    """Replace only the embeddings (haircut/beard/glasses) — id and all
    attendance/behaviour history stay intact. Mirrors updateRegistrationFace."""
    if not descriptors:
        raise ValueError("At least the front descriptor is required.")
    students = load_students(root)
    for s in students:
        if s["id"] == student_id:
            clean = [[float(v) for v in d] for d in descriptors]
            s["descriptor"] = list(clean[0])
            s["descriptors"] = clean
            _save_students(students, root)
            return True
    return False


# ── attendance ──────────────────────────────────────────────────────────────

def _norm_record(raw: dict) -> dict:
    raw = dict(raw or {})
    return {
        "id": str(raw.get("id") or ""),
        "name": str(raw.get("name") or ""),
        "rollNo": str(raw.get("rollNo") or raw.get("id") or ""),
        "grNumber": str(raw.get("grNumber") or ""),
        "className": str(raw.get("className") or ""),
        "division": str(raw.get("division") or ""),
        "timestamp": str(raw.get("timestamp") or ""),
        "date": str(raw.get("date") or ""),
        "status": raw.get("status") or "present",  # pre-absent rows were presents
    }


def load_records(root: Path | None = None) -> list[dict]:
    with _LOCK:
        data = _read(_memory_dir(root) / _ATTENDANCE_FILE, {"records": []})
    records = data.get("records")
    if not isinstance(records, list):
        return []
    return [_norm_record(r) for r in records if isinstance(r, dict)]


def _save_records(records: list[dict], root: Path | None = None) -> None:
    with _LOCK:
        trimmed = records[-MAX_ATTENDANCE_RECORDS:] if len(records) > MAX_ATTENDANCE_RECORDS else records
        _write_atomic(_memory_dir(root) / _ATTENDANCE_FILE, {"records": trimmed})


def mark_present(student: dict, root: Path | None = None) -> dict:
    """Mark one student present for today. Idempotent: a second call for the
    same student/day returns the existing row (TEJAS marks once per day)."""
    sid = str(student.get("id") or "")
    if not sid:
        raise ValueError("Student id is required to mark attendance.")
    today = _today()
    records = load_records(root)
    for r in records:
        if r["id"] == sid and r["date"] == today and r["status"] == "present":
            return r
    # A prior auto-absent row for today is replaced by the present mark.
    records = [r for r in records
               if not (r["id"] == sid and r["date"] == today and r["status"] == "absent")]
    row = {
        "id": sid,
        "name": str(student.get("name") or ""),
        "rollNo": str(student.get("rollNo") or sid),
        "grNumber": str(student.get("grNumber") or ""),
        "className": str(student.get("className") or ""),
        "division": str(student.get("division") or ""),
        "timestamp": _now_iso(),
        "date": today,
        "status": "present",
    }
    records.append(row)
    _save_records(records, root)
    return row


def mark_absents_for_date(date: str = "", root: Path | None = None) -> list[dict]:
    """Close a session: every enrolled student with no row for `date` gets an
    explicit absent row, so unscanned students read Absent instead of missing."""
    date = date or _today()
    students = load_students(root)
    if not students:
        return []
    records = load_records(root)
    have = {r["id"] for r in records if r["date"] == date}
    created = []
    for s in students:
        if s["id"] in have:
            continue
        created.append({
            "id": s["id"],
            "name": s["name"],
            "rollNo": s["rollNo"],
            "grNumber": s["grNumber"],
            "className": s["className"],
            "division": s["division"],
            "timestamp": _now_iso(),
            "date": date,
            "status": "absent",
        })
    if created:
        _save_records(records + created, root)
    return created


# ── behaviour ───────────────────────────────────────────────────────────────

def _norm_event(raw: dict) -> dict:
    raw = dict(raw or {})
    status = str(raw.get("status") or "ATTENTIVE").upper()
    return {
        "id": str(raw.get("id") or ""),
        "studentId": str(raw.get("studentId") or ""),
        "name": str(raw.get("name") or ""),
        "status": status if status in _VALID_BEHAVIOR else "ATTENTIVE",
        "reason": str(raw.get("reason") or ""),
        "timestamp": str(raw.get("timestamp") or ""),
        "date": str(raw.get("date") or ""),
        "sessionId": str(raw.get("sessionId") or ""),
    }


def load_events(root: Path | None = None) -> list[dict]:
    with _LOCK:
        data = _read(_memory_dir(root) / _BEHAVIOR_FILE, {"events": []})
    events = data.get("events")
    if not isinstance(events, list):
        return []
    return [_norm_event(e) for e in events if isinstance(e, dict)]


def log_event(student_id: str, name: str, status: str, reason: str = "",
              session_id: str = "", root: Path | None = None) -> dict:
    """Append one transition row. Callers log on status flips only — logging
    every frame would flood storage (TEJAS rule: transitions, ~1% of rows)."""
    status = (status or "ATTENTIVE").upper()
    if status not in _VALID_BEHAVIOR:
        raise ValueError(f"Unknown behaviour status '{status}'.")
    now = datetime.now(timezone.utc)
    event = {
        "id": f"{int(now.timestamp() * 1000)}-{student_id}",
        "studentId": student_id,
        "name": name,
        "status": status,
        "reason": reason,
        "timestamp": now.isoformat(),
        "date": now.date().isoformat(),
        "sessionId": session_id,
    }
    with _LOCK:
        mem = _memory_dir(root)
        data = _read(mem / _BEHAVIOR_FILE, {"events": []})
        events = data.get("events") if isinstance(data.get("events"), list) else []
        events.append(event)
        if len(events) > MAX_BEHAVIOR_EVENTS:
            events = events[-MAX_BEHAVIOR_EVENTS:]
        _write_atomic(mem / _BEHAVIOR_FILE, {"events": events})
    return event


def summarize_behavior(events: list[dict], now_ms: int | None = None) -> list[dict]:
    """Per-student attentiveness derived from transition timestamps: each
    event's status lasts until that student's next event (or now). Sorted
    least-attentive first. Port of TEJAS summarizeBehavior."""
    now_ms = now_ms if now_ms is not None else int(time.time() * 1000)

    def _ms(ts: str) -> int:
        try:
            return int(datetime.fromisoformat(ts).timestamp() * 1000)
        except (ValueError, TypeError):
            return now_ms

    by_student: dict[str, list[dict]] = {}
    for e in events:
        by_student.setdefault(e["studentId"], []).append(e)
    out = []
    for sid, rows in by_student.items():
        rows = sorted(rows, key=lambda e: _ms(e["timestamp"]))
        total = attentive = 0
        bored = sleeping = inatt = drowsy = 0
        for i, cur in enumerate(rows):
            nxt = _ms(rows[i + 1]["timestamp"]) if i + 1 < len(rows) else now_ms
            dur = max(0, min(nxt - _ms(cur["timestamp"]), 30 * 60 * 1000))
            total += dur
            if cur["status"] == "ATTENTIVE":
                attentive += dur
            if cur["status"] == "BORED":
                bored += 1
            if cur["status"] == "SLEEPING":
                sleeping += 1
            if cur["status"] == "INATTENTIVE":
                inatt += 1
            if cur["status"] == "DROWSY":
                drowsy += 1
        out.append({
            "studentId": sid,
            "name": rows[-1]["name"] or sid,
            "totalMs": total,
            "attentiveMs": attentive,
            "attentivePct": round(attentive / total * 100) if total else 100,
            "boredCount": bored,
            "sleepingCount": sleeping,
            "inattentiveCount": inatt,
            "drowsyCount": drowsy,
            "events": len(rows),
        })
    return sorted(out, key=lambda s: s["attentivePct"])


# ── CSV: export (mirrors TEJAS reports) + roster import ─────────────────────

def _q(value) -> str:
    return '"%s"' % str(value).replace('"', '""')


def export_attendance_csv(records: list[dict], total_students: int,
                          path: str | Path, date_label: str = "") -> Path:
    """Summary header + rows — the file teachers open in Excel."""
    path = Path(path)
    present = sum(1 for r in records if r.get("status") != "absent")
    absent = sum(1 for r in records if r.get("status") == "absent")
    pct = round(present / len(records) * 100) if records else 0
    lines = [
        "Attendance Summary",
        f"Date,{_q(date_label)}",
        f"Total Students Registered,{total_students}",
        f"Present,{present}",
        f"Absent,{absent}",
        f"Total Marked (in this export),{len(records)}",
        f"Present %,{pct}%",
        "",
        "Name,GR No,Roll,Class-Div,Date,Time,Status",
    ]
    for r in records:
        try:
            t = datetime.fromisoformat(r.get("timestamp") or "").strftime("%H:%M:%S")
        except (ValueError, TypeError):
            t = ""
        class_div = f"{r.get('className')}-{r.get('division')}" if r.get("className") else ""
        lines.append(",".join([
            _q(r.get("name")), _q(r.get("grNumber")), _q(r.get("rollNo")),
            _q(class_div), _q(r.get("date")), _q(t), _q(r.get("status")),
        ]))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")
    return path


def export_behavior_csv(summaries: list[dict], events: list[dict],
                        path: str | Path, date_label: str = "") -> Path:
    path = Path(path)
    lines = [
        "Behaviour Summary (TEJAS)",
        f"Date,{_q(date_label)}",
        "",
        "Name,Attentive %,Tracked time,Bored events,Sleeping events,Inattentive events,Drowsy warnings",
    ]
    for s in summaries:
        lines.append(",".join([
            _q(s["name"]), f"{s['attentivePct']}%",
            _q(f"{s['totalMs'] / 60000:.1f} min"),
            str(s["boredCount"]), str(s["sleepingCount"]),
            str(s["inattentiveCount"]), str(s["drowsyCount"]),
        ]))
    lines += ["", "Transition Log", "Name,Status,Reason,Date,Time"]
    for e in sorted(events, key=lambda x: x.get("timestamp") or ""):
        try:
            t = datetime.fromisoformat(e.get("timestamp") or "").strftime("%H:%M:%S")
        except (ValueError, TypeError):
            t = ""
        lines.append(",".join([
            _q(e.get("name")), _q(e.get("status")), _q(e.get("reason")),
            _q(e.get("date")), _q(t),
        ]))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")
    return path


_ROSTER_FIELDS = {
    "name": ("name", "student", "full name"),
    "rollNo": ("roll", "rollno", "roll no", "roll_no", "id"),
    "grNumber": ("gr", "gr no", "grno", "gr_number", "grnumber"),
    "className": ("class", "classname", "class_name", "std",
                  "class-div", "class div", "classdiv", "class/div"),
    "division": ("division", "div", "section"),
    "mobile": ("mobile", "phone", "contact", "mobileno"),
}


def import_roster_csv(path: str | Path, root: Path | None = None) -> dict:
    """Import names from a TEJAS Records CSV export (or any Name/Roll/GR/
    Class/Division/Mobile sheet). Matches existing students by GR number
    (else roll/id) and only ADDS newcomers — never overwrites. Returns
    ``{"added": [...], "skipped": [...], "rows": n}``."""
    path = Path(path)
    with path.open(encoding="utf-8-sig", newline="") as f:
        # Skip TEJAS summary preamble: the real header is the first row whose
        # first cell names a student field.
        rows = list(csv.reader(f))
    header_idx = None
    for i, row in enumerate(rows):
        cells = {str(c or "").strip().lower() for c in row}
        known = {a for aliases in _ROSTER_FIELDS.values() for a in aliases}
        if cells & known and ("name" in cells or "student" in cells or "full name" in cells):
            header_idx = i
            break
    if header_idx is None:
        raise ValueError(f"No student header row found in {path.name}.")
    header = [str(c or "").strip().lower() for c in rows[header_idx]]

    def _pick(row: list[str], key: str) -> str:
        for alias in _ROSTER_FIELDS[key]:
            if alias in header:
                try:
                    return row[header.index(alias)].strip()
                except IndexError:
                    return ""
        return ""

    added, skipped, n = [], [], 0
    for row in rows[header_idx + 1:]:
        if not any((c or "").strip() for c in row):
            continue
        n += 1
        name = _pick(row, "name")
        if not name or name.lower() in ("name", "student"):
            continue
        class_div = ""
        class_name = _pick(row, "className")
        division = _pick(row, "division")
        if class_name and "-" in class_name and not division:
            # "10-A" style combined cell.
            class_name, _, division = class_name.partition("-")
            class_name, division = class_name.strip(), division.strip()
        candidate = {
            "id": _pick(row, "rollNo"),
            "name": name,
            "rollNo": _pick(row, "rollNo"),
            "grNumber": _pick(row, "grNumber"),
            "className": class_name,
            "division": division.upper(),
            "mobile": "".join(c for c in _pick(row, "mobile") if c.isdigit())[:10],
        }
        _ = class_div
        try:
            added.append(add_student(candidate, root)["id"])
        except ValueError:
            skipped.append(name)
    return {"added": added, "skipped": skipped, "rows": n}


def clear_all(root: Path | None = None) -> None:
    """Delete all TEJAS data (faces + attendance + behaviour). Irreversible."""
    with _LOCK:
        mem = _memory_dir(root)
        for fname in (_FACES_FILE, _ATTENDANCE_FILE, _BEHAVIOR_FILE):
            try:
                (mem / fname).unlink()
            except FileNotFoundError:
                pass
