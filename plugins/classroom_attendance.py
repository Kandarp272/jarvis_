"""Classroom attendance plugin for MARK LVIII.

A thin plugin: all vision code lives in the separate classroom_attendance
package and is imported only when a classroom action runs, so plugin discovery
stays fast. The camera is opened by core.cameras, never directly here.
"""
from __future__ import annotations

import json
import threading
import time

_NAME = "classroom_attendance"

PLUGIN = {
    "name": _NAME,
    "description": (
        "Local classroom face-recognition attendance. Use for: enroll a student, "
        "start a classroom attendance session, stop the session, show attendance "
        "status, list who is present, export attendance as CSV or SQLite, delete "
        "one student's face data, or wipe all face data. Not for locking the "
        "computer or taking photos. Enrollment and deleting need on-screen "
        "confirmation. Recognition is local only."
    ),
    "brief": "Local classroom face attendance: enroll, start/stop session, status, who is present, export, delete.",
    "tier": "extra",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "enum": ["enroll", "start_session", "stop_session", "status",
                         "who_is_present", "export", "delete_person", "wipe_all"],
                "description": "The classroom attendance operation to run.",
            },
            "person_id": {"type": "STRING", "description": "Student id or name for enroll or delete_person."},
            "images": {"type": "ARRAY", "items": {"type": "STRING"},
                       "description": "5 to 10 local photo paths for enroll, with different angles and lighting."},
            "roster": {"type": "ARRAY", "items": {"type": "STRING"},
                       "description": "Optional enrolled person ids for the session. Default: all enrolled people."},
            "session_id": {"type": "STRING", "description": "Optional session name."},
            "consent": {"type": "BOOLEAN",
                        "description": "True only when the student has given recorded consent for face enrollment."},
            "consent_by": {"type": "STRING", "description": "Who recorded the consent (for example the teacher's name)."},
            "format": {"type": "STRING", "enum": ["csv", "sqlite"], "description": "Export format."},
        },
        "required": ["action"],
    },
}
PLUGIN_SETTINGS = {
    "namespace": _NAME,
    "title": "Classroom attendance",
    "fields": [
        {"key": "config_path", "label": "Config YAML path", "type": "text",
         "default": "classroom_attendance/config.yaml"},
    ],
}


class _Service:
    """One engine per process; all blocking work runs on worker threads."""

    def __init__(self):
        self.lock = threading.RLock()
        self.engine = None
        self.state = "idle"
        self.message = ""
        self.last_panel = 0.0
        self.player = None
        self.subscribed = False

    def get_engine(self):
        with self.lock:
            if self.engine is None:
                from classroom_attendance import FaceEngine
                cfg_path = None
                try:
                    from memory.config_manager import get_plugin_config
                    cfg_path = (get_plugin_config(_NAME) or {}).get("config_path") or None
                except Exception:
                    cfg_path = None
                self.engine = FaceEngine(cfg_path)
            return self.engine

    def panel(self, data: dict):
        player = self.player
        if player is None:
            return
        try:
            player.show_attendance(data)
        except Exception:
            pass

    def publish(self, player, data: dict, force: bool = False):
        now = time.monotonic()
        if not force and now - self.last_panel < 0.4:
            return
        self.last_panel = now
        self.panel(data)

    def _on_event(self, event: dict):
        player = self.player
        if player is None:
            return
        kind = event.get("type")
        try:
            if kind == "attendance":
                player.write_log(f"ATTENDANCE: {event.get('person_id')} marked {event.get('status')}.")
            elif kind == "error":
                player.write_log(f"ATTENDANCE: {str(event.get('message', ''))[:160]}")
            if kind in ("attendance", "frame", "session_started", "session_stopped"):
                eng = self.engine
                if eng is not None and getattr(eng, "_attendance", None) is not None:
                    st = eng.who_is_present()
                    self.publish(player, {"state": "RUNNING" if st.get("active") else "STOPPED",
                                          "active": bool(st.get("active")), "session_id": st.get("session_id"),
                                          "present": st.get("present", []), "records": st.get("records", [])},
                                 force=kind != "frame")
        except Exception:
            pass


_SVC = _Service()


def _outcome():
    from core import outcome
    return outcome


def _name(value) -> str:
    from core import outcome
    return outcome.untrusted("roster_name", str(value))


def _ok(action: str, **facts) -> str:
    return _outcome().done(_NAME, action=action, **facts)


def _fail(action: str, reason: str, **facts) -> str:
    return _outcome().failed(_NAME, reason, action=action, **facts)


def _gate(player, key: str, title: str, detail: str, work, report):
    """Put an action behind the UI-issued confirmation gate. No model token."""
    from core import confirm
    return confirm.request(key=key, title=title, detail=detail, run=work, report=report,
                           on_cancel=lambda: _safe_log(player, _t("attendance.log.cancelled")))


def _t(key: str, **values) -> str:
    try:
        from core.i18n import t
        return t(key, **values)
    except Exception:
        return key


def _safe_log(player, text: str):
    if player is not None:
        try:
            player.write_log(text)
        except Exception:
            pass


def _panel(player, state: str, active: bool = False, session_id=None, records=None, message=""):
    if player is not None:
        try:
            player.show_attendance({"state": state, "active": active, "session_id": session_id,
                                    "records": records or [], "message": message,
                                    "present": [r for r in (records or []) if r.get("status") in ("present", "late")]})
        except Exception:
            pass


def _enroll(params: dict, player) -> str:
    o = _outcome()
    person = str(params.get("person_id") or "").strip()
    images = [str(p) for p in (params.get("images") or []) if str(p).strip()]
    if not person:
        return o.ask(_NAME, "Which student should I enroll?", action="enroll")
    if not images:
        return o.ask(_NAME, "Which 5 to 10 local photos should I use to enroll this student?", action="enroll")
    if not bool(params.get("consent")):
        return o.ask(_NAME, "Has the student given recorded consent to store their face template? "
                            "Enrollment needs consent before it can proceed.", action="enroll")
    # Only image files that exist are passed on; the UI confirmation below is the real consent record.
    import os
    exts = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
    good = [p for p in images if os.path.isfile(p) and os.path.splitext(p)[1].lower() in exts]
    if len(good) != len(images):
        missing = [os.path.basename(p) for p in images if p not in good]
        return _fail("enroll", "Some photo paths do not exist or are not images: " + ", ".join(missing[:5]))

    def work():
        eng = _SVC.get_engine()
        eng.start(camera=False)
        try:
            consent_by = str(params.get("consent_by") or "").strip()
            if not consent_by:
                try:
                    from memory.config_manager import get_user_name
                    consent_by = get_user_name() or "user (HUD confirmation)"
                except Exception:
                    consent_by = "user (HUD confirmation)"
            res = eng.enroll(person, good, consent=True, consent_by=consent_by)
            if res.get("status") != "done":
                return _fail("enroll", str(res.get("reason") or "Enrollment failed."), person=person,
                             rejected=len(res.get("rejected") or []))
            return _ok("enroll", person=person, templates=res.get("templates", 0),
                       rejected=len(res.get("rejected") or []), consent="recorded")
        except Exception as exc:
            return _fail("enroll", f"{type(exc).__name__}: {exc}")

    def report(result):
        _safe_log(player, _t("attendance.log.enrolled", person=person))
        _panel(player, "ENROLLED", message=str(result)[:300])

    return _gate(player, "attendance_enroll",
                 f"Enroll {person} for classroom attendance",
                 f"Store face templates from {len(good)} photos for {person}. Consent must be recorded by you.",
                 work, report)


def _delete(params: dict, player) -> str:
    o = _outcome()
    person = str(params.get("person_id") or "").strip()
    if not person:
        return o.ask(_NAME, "Which student's face data should I delete?", action="delete_person")

    def work():
        eng = _SVC.get_engine()
        eng.start(camera=False)
        res = eng.delete_person(person)
        if res.get("status") != "done":
            return _fail("delete_person", "No enrolled person has that id.", person=person)
        return _ok("delete_person", person=person, templates="deleted")

    return _gate(player, "attendance_delete",
                 f"Delete face data for {person}?",
                 "This removes the student and every stored face template. It cannot be undone.",
                 work, lambda result: _safe_log(player, _t("attendance.log.deleted", person=person)))


def _wipe(params: dict, player) -> str:
    def work():
        eng = _SVC.get_engine()
        eng.start(camera=False)
        res = eng.wipe_all()
        return _ok("wipe_all", people_removed=res.get("people_removed", 0))

    return _gate(player, "attendance_wipe",
                 "Wipe ALL classroom face data?",
                 "This deletes every enrolled student and every face template. It cannot be undone.",
                 work, lambda result: _safe_log(player, _t("attendance.log.wiped")))


def _start(params: dict, player) -> str:
    o = _outcome()
    with _SVC.lock:
        if _SVC.state == "starting":
            return o.started(_NAME, action="start_session", message="Classroom session is already starting.")
        _SVC.state = "starting"
        _SVC.player = player
    roster = params.get("roster")
    session_id = str(params.get("session_id") or "").strip() or None

    def work():
        try:
            eng = _SVC.get_engine()
            eng.start(camera=True)
            if not _SVC.subscribed:
                eng.subscribe(_SVC._on_event)
                _SVC.subscribed = True
            res = eng.start_session(roster, session_id)
            if res.get("status") != "started":
                _SVC.state = "error"
                _SVC.message = str(res.get("reason") or "Session did not start.")
                _safe_log(player, _t("attendance.log.start_failed", error=_SVC.message))
                _panel(player, "ERROR", message=_SVC.message)
                return
            _SVC.state = "running"
            _SVC.message = "" if res.get("camera") else "Camera unavailable — session is open but no faces are being read."
            _safe_log(player, _t("attendance.log.session_started")
                      + ("" if res.get("camera") else " " + _t("attendance.log.camera_unavailable")))
            st = eng.who_is_present()
            _panel(player, "RUNNING", active=True, session_id=res.get("session_id"),
                   records=st.get("records", []), message=_SVC.message)
        except Exception as exc:
            _SVC.state = "error"
            _SVC.message = f"{type(exc).__name__}: {exc}"
            _safe_log(player, _t("attendance.log.start_failed", error=_SVC.message))
            _panel(player, "ERROR", message=_SVC.message)
    threading.Thread(target=work, daemon=True, name="classroom-start").start()
    return o.started(_NAME, action="start_session", message="Classroom attendance is starting on a worker thread.")


def _stop(player) -> str:
    with _SVC.lock:
        eng = _SVC.engine
        if eng is None or _SVC.state == "idle":
            return _fail("stop_session", "No classroom session is active.")
        try:
            data = eng.stop_session()
            if hasattr(eng, "stop_camera"):
                eng.stop_camera()
            _SVC.state = "stopped"
            if data is None:
                return _fail("stop_session", "No classroom session is active.")
            recs = [r for r in (data.get("records") or [])]
            _safe_log(player, _t("attendance.log.stopped"))
            _panel(player, "STOPPED", session_id=data.get("id"), records=recs,
                   message="Session saved. Use export for CSV or SQLite.")
            return _ok("stop_session", session_id=data.get("id"), roster=len(recs),
                       present=sum(1 for r in recs if r.get("status") in ("present", "late")))
        except Exception as exc:
            return _fail("stop_session", f"{type(exc).__name__}: {exc}")


def _status(player) -> str:
    o = _outcome()
    eng = _SVC.engine
    if eng is None:
        return o.done(_NAME, action="status", state=_SVC.state, people=0, session="none")
    try:
        if not eng._started:
            return o.done(_NAME, action="status", state=_SVC.state, people=0, session="none")
        st = eng.status()
        sess = st.get("session") or {}
        return o.done(_NAME, action="status", state=_SVC.state, camera=st.get("camera"),
                      recognition_active=st.get("recognition_active"), detector=st.get("detector"),
                      recognizer=st.get("recognizer"), people=st.get("people"),
                      session_id=(sess.get("session") or {}).get("id") or "none",
                      session_active=sess.get("active"))
    except Exception as exc:
        return _fail("status", f"{type(exc).__name__}: {exc}")


def _who(player) -> str:
    o = _outcome()
    eng = _SVC.engine
    if eng is None or not eng._started:
        return o.done(_NAME, action="who_is_present", present="none", roster_data="none")
    try:
        st = eng.who_is_present()
        present = [{"person_id": r.get("person_id"), "status": r.get("status"), "confidence": r.get("confidence")}
                   for r in st.get("present", [])]
        data = o.untrusted("classroom_roster", json.dumps({"present": present, "records": st.get("records", [])},
                                                           ensure_ascii=False))
        _safe_log(player, _t("attendance.log.present", count=len(present)))
        return o.done(_NAME, action="who_is_present", present_count=len(present), roster_data=data)
    except Exception as exc:
        return _fail("who_is_present", f"{type(exc).__name__}: {exc}")


def _export(params: dict, player) -> str:
    o = _outcome()
    eng = _SVC.engine
    if eng is None or not eng._started:
        return _fail("export", "No attendance session has been started.")
    fmt = str(params.get("format") or "csv").lower()
    if fmt not in ("csv", "sqlite"):
        fmt = "csv"
    try:
        res = eng.export(fmt)
        if res.get("status") != "done":
            return _fail("export", str(res.get("reason") or "Export failed."))
        _safe_log(player, _t("attendance.log.exported", fmt=fmt))
        return _ok("export", format=fmt, path=res.get("path"))
    except Exception as exc:
        return _fail("export", f"{type(exc).__name__}: {exc}")


def run(parameters: dict, player=None, session_memory=None) -> str:
    """Tool entry. Never raises and returns quickly; slow work runs on worker threads."""
    try:
        params = dict(parameters or {})
        action = str(params.get("action") or "").strip().lower()
        if action == "enroll":
            return _enroll(params, player)
        if action == "start_session":
            return _start(params, player)
        if action == "stop_session":
            return _stop(player)
        if action == "status":
            return _status(player)
        if action == "who_is_present":
            return _who(player)
        if action == "export":
            return _export(params, player)
        if action == "delete_person":
            return _delete(params, player)
        if action == "wipe_all":
            return _wipe(params, player)
        return _outcome().ask(_NAME, "Which classroom attendance action should I run?", action=action or "missing")
    except Exception as exc:
        try:
            return _outcome().failed(_NAME, f"{type(exc).__name__}: {exc}", action="classroom_attendance")
        except Exception:
            return f"status=failed action=classroom_attendance reason=\"{exc}\""


# Self-describing alias used by standalone tooling; MARK LVIII's plugin loader reads PLUGIN.
TOOL = {**PLUGIN, "handler": run}
