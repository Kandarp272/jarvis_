"""Per-session roster and attendance decisions, exported to CSV and SQLite."""
from __future__ import annotations

import csv
import json
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path


def _iso(ts: float | None = None) -> str:
    return datetime.fromtimestamp(ts if ts is not None else time.time(), timezone.utc).isoformat(timespec="seconds")


class AttendanceSession:
    def __init__(self, session_id: str, roster: list[str], cfg: dict, started_at: float | None = None):
        self.id = session_id
        self.roster = list(dict.fromkeys(roster))
        self.cfg = cfg
        self.started_at = started_at if started_at is not None else time.time()
        self.confirmations: dict[str, list[float]] = {p: [] for p in self.roster}
        self.records: dict[str, dict] = {
            p: {"person_id": p, "status": "absent", "first_seen": None, "confirmed_at": None,
                "confidence": None, "confirmations": 0} for p in self.roster
        }
        self.dirty = True

    def _eligible(self, person_id: str, now: float, window_s: float) -> bool:
        return 0 <= now - self.started_at <= window_s

    def observe(self, person_id: str | None, similarity: float = 0.0, now: float | None = None) -> dict | None:
        """Record one confirmed identity observation. Returns a record when the status changes."""
        if person_id is None or person_id not in self.records:
            return None
        now = time.time() if now is None else now
        acfg = self.cfg["attendance"]
        window_s = float(acfg.get("present_window_minutes", 10)) * 60.0
        rec = self.records[person_id]
        if not self._eligible(person_id, now, window_s):
            return None
        # One confirmation counts at most once per 2 seconds for the same person.
        marks = self.confirmations[person_id]
        if marks and now - marks[-1] < 2.0:
            return None
        marks.append(now)
        rec["confirmations"] = len(marks)
        if similarity > (rec["confidence"] or -1.0):
            rec["confidence"] = round(float(similarity), 4)
        needed = int(acfg.get("confirmations", 3))
        if len(marks) >= needed and rec["status"] == "absent":
            rec["first_seen"] = _iso(marks[0])
            rec["confirmed_at"] = _iso(now)
            late = now - self.started_at > float(acfg.get("late_after_minutes", 10)) * 60.0
            rec["status"] = "late" if late else "present"
            self.dirty = True
            return dict(rec, changed=True)
        return None

    def mark_absent(self, now: float | None = None) -> list[str]:
        """Close the window: anyone with fewer than the needed confirmations stays absent."""
        now = time.time() if now is None else now
        missing = [p for p, r in self.records.items() if r["status"] == "absent"]
        return missing

    def to_dict(self) -> dict:
        return {"id": self.id, "started_at": _iso(self.started_at), "roster": self.roster,
                "records": list(self.records.values())}

    def summary_rows(self) -> list[dict]:
        return [dict(r) for r in self.records.values()]

    def export_csv(self, path: str | Path) -> str:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=["person_id", "status", "first_seen", "confirmed_at",
                                               "confidence", "confirmations"])
            w.writeheader()
            w.writerows(self.summary_rows())
        return str(path)

    def export_sqlite(self, path: str | Path) -> str:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(path)
        try:
            con.execute("""CREATE TABLE IF NOT EXISTS attendance (
                session_id TEXT, person_id TEXT, status TEXT, first_seen TEXT,
                confirmed_at TEXT, confidence REAL, confirmations INTEGER,
                PRIMARY KEY (session_id, person_id))""")
            for r in self.summary_rows():
                con.execute("INSERT OR REPLACE INTO attendance VALUES (?,?,?,?,?,?,?)",
                            (self.id, r["person_id"], r["status"], r["first_seen"],
                             r["confirmed_at"], r["confidence"], r["confirmations"]))
            con.commit()
        finally:
            con.close()
        return str(path)


def _export_rows(session_id: str, rows: list[dict], fmt: str, path: str | Path) -> str:
    fields = ["person_id", "status", "first_seen", "confirmed_at", "confidence", "confirmations"]
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if fmt == "sqlite":
        con = sqlite3.connect(path)
        try:
            con.execute("""CREATE TABLE IF NOT EXISTS attendance (
                session_id TEXT, person_id TEXT, status TEXT, first_seen TEXT,
                confirmed_at TEXT, confidence REAL, confirmations INTEGER,
                PRIMARY KEY (session_id, person_id))""")
            for r in rows:
                con.execute("INSERT OR REPLACE INTO attendance VALUES (?,?,?,?,?,?,?)",
                            (session_id, r.get("person_id"), r.get("status"), r.get("first_seen"),
                             r.get("confirmed_at"), r.get("confidence"), r.get("confirmations")))
            con.commit()
        finally:
            con.close()
        return str(path)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    return str(path)


class AttendanceManager:
    def __init__(self, store, cfg: dict):
        self.store = store
        self.cfg = cfg
        self.session: AttendanceSession | None = None
        self._last: dict | None = None
        self._lock = threading.RLock()

    def start(self, roster: list[str], session_id: str | None = None) -> AttendanceSession:
        with self._lock:
            sid = session_id or datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
            self.session = AttendanceSession(sid, roster, self.cfg)
            return self.session

    def stop(self) -> dict | None:
        with self._lock:
            if self.session is None:
                return None
            data = self.session.to_dict()
            all_sessions = self.store.sessions()
            all_sessions.setdefault("sessions", {})[self.session.id] = data
            self.store.save_sessions(all_sessions)
            self._last = data
            self.session = None
            return data

    def observe(self, person_id: str | None, similarity: float = 0.0,
                now: float | None = None) -> dict | None:
        with self._lock:
            if self.session is None:
                return None
            changed = self.session.observe(person_id, similarity, now=now)
            if changed:
                self._persist_live()
            return changed

    def _persist_live(self) -> None:
        if self.session is not None:
            data = self.store.sessions()
            data.setdefault("sessions", {})[self.session.id] = self.session.to_dict()
            self.store.save_sessions(data)

    def status(self) -> dict:
        with self._lock:
            if self.session is None:
                return {"active": False, "session": None}
            return {"active": True, "session": self.session.to_dict()}

    def who_is_present(self) -> list[dict]:
        with self._lock:
            if self.session is None:
                return []
            return [r for r in self.session.summary_rows() if r["status"] in ("present", "late")]

    def export(self, fmt: str = "csv", path: str | None = None) -> str:
        """Export the active session, or the most recently finished one."""
        with self._lock:
            if self.session is not None:
                if path is None:
                    path = self.store.dir / f"attendance-{self.session.id}.{fmt}"
                if fmt == "sqlite":
                    return self.session.export_sqlite(path)
                return self.session.export_csv(path)
            data = self._last
            if data is None:
                sessions = self.store.sessions().get("sessions", {})
                data = next(reversed(list(sessions.values())), None) if sessions else None
            if data is None:
                raise RuntimeError("No attendance session to export.")
            if path is None:
                path = self.store.dir / f"attendance-{data['id']}.{fmt}"
            return _export_rows(data["id"], data.get("records", []), fmt, path)
