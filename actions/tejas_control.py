"""Veridic 1.0 voice control for the Python-native TEJAS face system.

Actions: 'enroll' registers a face from the webcam, 'start' runs a group
attendance scan, 'behavior' watches attentiveness, 'list' shows enrolled
students, 'status' reports enrollments + today's present/absent, 'export'
writes attendance/behavior CSVs to disk.

Voice routing: "take attendance", "mark attendance", "hazri lo",
"enroll Aarav", "register a face", "check behaviour", "watch the class",
"show records", "export attendance".
"""
from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

# Legacy Electron page names still arrive in speech ("open attendance",
# "show records") — route them to the Python action that does the job.
_PAGE_TO_ACTION = {
    "home": "status",
    "register": "enroll",
    "attendance": "start",
    "records": "export",
    "tejas": "behavior",
    "webhook": "webhook",
    "n8n": "webhook",
    "notify": "notify",
    "telegram": "notify", "whatsapp": "notify",
    "message": "notify",
}
_PAGE_ALIASES = {
    "home": "home", "main": "home", "dashboard": "home",
    "register": "register", "registration": "register",
    "register face": "register", "enroll": "register", "enrol": "register",
    "attendance": "attendance", "take attendance": "attendance",
    "mark attendance": "attendance", "smart attendance": "attendance",
    "records": "records", "view records": "records",
    "attendance records": "records", "report": "records", "export": "records",
    "tejas": "tejas", "behaviour": "tejas", "behavior": "tejas",
    "behavior monitor": "tejas", "behaviour monitor": "tejas", "monitor": "tejas",
    "webhook": "webhook", "n8n": "webhook",
    "telegram": "notify", "whatsapp": "notify", "notify": "notify",
    "send message": "notify", "drop message": "notify", "message": "notify",
}

_CANONICAL = ("enroll", "start", "list", "status", "export", "behavior", "webhook", "notify", "unenroll")


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent

try:
    from core.dns_guard import install_dns_guard
    install_dns_guard()
except Exception:
    pass


def _normalize_page(raw: str) -> str:
    key = (raw or "").strip().lower()
    if key in _PAGE_ALIASES:
        return _PAGE_ALIASES[key]
    for alias, page in _PAGE_ALIASES.items():
        if alias in key or key in alias:
            return page
    return "home"


def _log(msg: str, player=None) -> None:
    try:
        print(f"[tejas] {msg}")
    except UnicodeEncodeError:
        print(("[tejas] " + msg).encode("ascii", "replace").decode("ascii"))



def _strip_enroll_name(low: str) -> str:
    for prefix in ("enroll ", "enrol ", "register face ", "register ",
                   "add student ", "new student "):
        if low.startswith(prefix):
            name = low[len(prefix):].strip().title()
            # Bare "register face" / "enroll someone" carries no identity —
            # ask instead of enrolling a student literally called "Face".
            if name.lower() in ("", "face", "faces", "student", "someone",
                                "person", "them", "him", "her", "somebody"):
                return ""
            return name
    return ""


def _strip_unenroll_name(low: str) -> str:
    for prefix in ("unenroll ", "un-enroll ", "delete student ", "remove student ",
                   "delete ", "remove ", "hatao "):
        if low.startswith(prefix):
            return low[len(prefix):].strip().title()
    return ""


def _make_feeder(dashboard, player):
    """frame_cb closure: overlay already drawn by the loop; publish it."""
    def _cb(frame, info):
        try:
            from actions import tejas_engine as _e
            _e.publish_frame(frame, dashboard, player)
        except Exception:
            pass
    return _cb


def format_attendance_telegram_message(present_names: list[str], absent_names: list[str], date_str: str = "") -> str:
    """Builds a formatted attendance report for Telegram."""
    from datetime import datetime
    now = datetime.now()
    time_str = now.strftime("%I:%M %p")
    date_display = date_str or now.strftime("%d-%m-%Y")

    p_str = ", ".join(present_names) if present_names else "None"
    a_str = ", ".join(absent_names) if absent_names else "None"

    return (
        "📋 *Veridic 1.0 SMART ATTENDANCE* 📋\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        f"✅ *PRESENT:* {p_str}\n"
        f"❌ *ABSENT:* {a_str}\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        f"📊 *Summary:* {p_str} present, {a_str} absent\n"
        f"🕒 *Time:* {time_str} | 📅 *Date:* {date_display}\n"
        "✨ *Marked via TEJAS AI Face Recognition*"
    )


_LAST_ATTENDANCE_DISPATCH: dict = {"key": "", "ts": 0.0}


def _send_n8n_webhook(res: dict, player=None) -> None:
    """Dispatches attendance results to Telegram through the bot API or n8n webhook."""
    try:
        from actions import tejas_store as _store
        from core.telegram_n8n import get_bot_token, get_chat_id, get_webhook_url, load_config, send_text

        cfg = load_config()
        webhook_url = get_webhook_url(cfg)
        bot_token = get_bot_token(cfg)
        chat_id = get_chat_id(cfg)
        if not webhook_url and not bot_token:
            _log("[telegram] Bot token or webhook URL is not configured — set telegram_bot_token or n8n_webhook_url in config/api_keys.json.", player)
            return

        date_str = _store._today()
        present_names = res.get("present") or []
        absent_names = res.get("absent") or []
        students = _store.load_students()

        # Debounce: suppress duplicate Telegram dispatch within 25s window
        import time as _t
        now_ts = _t.time()
        dedup_key = f"{date_str}:{sorted(present_names)}:{sorted(absent_names)}"
        if dedup_key == _LAST_ATTENDANCE_DISPATCH.get("key") and (now_ts - _LAST_ATTENDANCE_DISPATCH.get("ts", 0)) < 25.0:
            _log("[telegram] ⏳ Duplicate attendance report suppressed within 25s debounce window.", player)
            return
        _LAST_ATTENDANCE_DISPATCH["key"] = dedup_key
        _LAST_ATTENDANCE_DISPATCH["ts"] = now_ts

        formatted_msg = format_attendance_telegram_message(present_names, absent_names, date_str)

        extra = {
            "date": date_str,
            "timestamp": _store._now_iso(),
            "present": present_names,
            "absent": absent_names,
            "summary": {
                "total_students": len(students),
                "present_count": len(present_names),
                "absent_count": len(absent_names),
                "present_list": present_names,
                "absent_list": absent_names,
            },
        }

        def _dispatch():
            ok, detail = send_text(formatted_msg, event="attendance_taken",
                                  chat_id=chat_id, extra=extra, timeout=10.0)
            if ok:
                _log(f"[telegram] ✅ Attendance report sent ({detail}).", player)
            else:
                _log(f"[telegram] ❌ Attendance report failed: {detail}", player)

        threading.Thread(target=_dispatch, daemon=True).start()

    except Exception as e:
        _log(f"[telegram] Error preparing Telegram notification: {e}", player)


def tejas_control(parameters: dict | None = None, player=None, dashboard=None) -> str:
    parameters = parameters or {}
    raw_action = str(parameters.get("action", "status") or "status").strip().lower()
    action = raw_action
    # "open attendance" / "show records" → the Python action behind that page.
    for verb in ("open ", "go to ", "show ", "start "):
        if action.startswith(verb):
            action = _PAGE_TO_ACTION[_normalize_page(action[len(verb):])]
            break
    if action in ("open", "page", "navigate", "goto"):
        action = "status"
    if action in ("quit", "exit", "kill", "stop", "close"):
        msg = ("There is no separate TEJAS app to close — TEJAS runs inside Veridic 1.0. "
               "Scans and monitor watches stop on their own when their time is up.")
        _log(msg, player)
        return msg
    # Bare phrases the model (or a typed command) may send as the action.
    if action not in _CANONICAL:
        low = action
        if any(k in low for k in ("attend", "hazri", "roll call", "mark present")):
            action = "start"
        elif any(k in low for k in ("behav", "monitor", "watch ", "watching",
                                    "attentive", "sleeping", "drowsy")):
            action = "behavior"
        elif any(k in low for k in ("telegram", "whatsapp", "notify", "message", "drop", "alert")):
            action = "notify"
        elif (low.startswith(("enroll", "enrol", "register", "add student", "new student"))
                or "register face" in low):
            action = "enroll"
            parameters = {**parameters, "name": parameters.get("name") or _strip_enroll_name(low)}
        elif any(k in low for k in ("unenroll", "un-enroll", "remove student", "delete student", "hata do", "hatao")):
            action = "unenroll"
            extracted = _strip_unenroll_name(low)
            if extracted:
                parameters = {**parameters, "name": parameters.get("name") or extracted}
        elif low in ("tejas", "tejas status", "launch"):
            action = "status"
        else:
            msg = (f"Unknown TEJAS action '{raw_action}'. I can: enroll, unenroll, start, "
                   f"behavior, list, status, export, notify.")
            _log(msg, player)
            return msg

    if action == "status":
        try:
            from actions import tejas_store as _store
            _students = _store.load_students()
            _recs = [r for r in _store.load_records() if r.get("date") == _store._today()]
            _pres = [r["name"] for r in _recs if r.get("status") == "present"]
            _abs = [r["name"] for r in _recs if r.get("status") == "absent"]
            msg = (f"TEJAS: {len(_students)} enrolled. "
                   f"Today: {len(_pres)} present, {len(_abs)} absent.")
            if _pres:
                msg += f" Present: {', '.join(_pres[:10])}."
            if _abs:
                msg += f" Absent: {', '.join(_abs[:10])}."
        except Exception as e:
            msg = f"TEJAS store unreadable: {e}"
        _log(msg, player)
        return msg

    if action == "notify":
        try:
            from actions import tejas_store as _store
            students = _store.load_students()
            recs = [r for r in _store.load_records() if r.get("date") == _store._today()]
            pres = [r["name"] for r in recs if r.get("status") == "present"]
            marked_present_ids = {r["id"] for r in recs if r.get("status") == "present"}
            ab_names = [s["name"] for s in students if s["id"] not in marked_present_ids]
            res_dict = {
                "present": pres,
                "absent": ab_names,
                "seconds": 0,
            }
            _send_n8n_webhook(res_dict, player)
            p_s = ", ".join(pres) if pres else "None"
            a_s = ", ".join(ab_names) if ab_names else "None"
            msg = f"Attendance report sent to Telegram: {p_s} present, {a_s} absent."
            _log(msg, player)
            return msg
        except Exception as e:
            msg = f"Failed to send Telegram attendance message: {e}"
            _log(msg, player)
            return msg

    if action == "list":
        try:
            from actions import tejas_store as _store
            _students = _store.load_students()
        except Exception as e:
            msg = f"Could not read enrollments: {e}"
            _log(msg, player)
            return msg
        if not _students:
            msg = "No students enrolled yet. Say 'enroll Aarav' to register the first face."
            _log(msg, player)
            return msg
        names = [f"{s['name']} ({s['className']}-{s['division']})"
                 if s.get("className") else s["name"] for s in _students]
        msg = f"Enrolled ({len(names)}): " + ", ".join(names[:30])
        if len(names) > 30:
            msg += f" …and {len(names) - 30} more."
        _log(msg, player)
        return msg

    if action == "enroll":
        name = str(parameters.get("name", "") or "").strip()
        if not name:
            msg = "Give a name: enroll Aarav. / नाम बताइए।"
            _log(msg, player)
            return msg
        raw_angles = str(parameters.get("angles", "front") or "front").lower()
        angles = tuple(a.strip() for a in raw_angles.replace("+", ",").split(",") if a.strip()) or ("front",)
        identity = {
            "name": name,
            "rollNo": str(parameters.get("rollNo", "") or "").strip(),
            "grNumber": str(parameters.get("grNumber", "") or "").strip(),
            "className": str(parameters.get("className", "") or "").strip(),
            "division": str(parameters.get("division", "") or "").strip().upper(),
            "mobile": "".join(c for c in str(parameters.get("mobile", "") or "") if c.isdigit())[:10],
            "telegram_chat_id": str(parameters.get("telegram_chat_id", "") or "").strip(),
            "parent_name": str(parameters.get("parent_name", "") or "").strip(),
        }
        try:
            from actions import tejas_engine as _engine
            ok, detail = _engine.engine_available()
            if not ok:
                msg = f"Face engine unavailable ({detail})."
                _log(msg, player)
                return msg
            if player is not None:
                try:
                    player.write_log(f"ENROLL: Look at the camera and hold still for {name}.")
                except Exception:
                    pass
            student = _engine.enroll_student(
                identity, angles=angles, log=lambda m: print(f"[tejas_enroll] {m}"))
        except (ValueError, RuntimeError) as e:
            msg = str(e)
            _log(msg, player)
            return msg
        msg = f"Enrolled {student['name']} ({len(student.get('descriptors', []))} angles)."
        _log(msg, player)
        if player is not None:
            try:
                player.write_log(f"ENROLL: {student['name']} enrolled from the webcam.")
            except Exception:
                pass
        return msg

    if action == "unenroll":
        target = str(parameters.get("name", "") or parameters.get("student_id", "") or "").strip()
        if not target:
            msg = "Kise unenroll karna hai? Student ka naam batayein (e.g. 'unenroll Maulik')."
            _log(msg, player)
            return msg
        try:
            from actions import tejas_store as _store
            students = _store.load_students()
            matched = [s for s in students if target.lower() in (s["name"].lower(), s["id"].lower(), s.get("rollNo", "").lower())]
            if not matched:
                msg = f"TEJAS database me '{target}' naam ka koi student nahi mila."
                _log(msg, player)
                return msg
            deleted_names = []
            for s in matched:
                if _store.delete_student(s["id"]):
                    deleted_names.append(s["name"])
            msg = f"TEJAS se {', '.join(deleted_names)} ko successfully un-enroll kar diya gaya hai."
            _log(msg, player)
            return msg
        except Exception as e:
            msg = f"Failed to un-enroll student: {e}"
            _log(msg, player)
            return msg

    if action == "start":
        try:
            duration_s = float(parameters.get("duration_s", 12) or 12)
        except (TypeError, ValueError):
            duration_s = 12.0
        try:
            from actions import tejas_engine as _engine
            ok, detail = _engine.engine_available()
            if not ok:
                msg = f"Face engine unavailable ({detail})."
                _log(msg, player)
                return msg
            _engine.hud_stream(player, True)
            try:
                res = _engine.run_scan(
                    duration_s=duration_s, frame_cb=_make_feeder(dashboard, player),
                    log=lambda m: print(f"[tejas_scan] {m}"))
            finally:
                _engine.hud_stream(player, False)
                if dashboard is not None:
                    try:
                        dashboard.set_camera_frame(None)
                    except Exception:
                        pass
        except RuntimeError as e:
            msg = str(e)
            _log(msg, player)
            return msg
        if "error" in res:
            _log(res["error"], player)
            return res["error"]
        _send_n8n_webhook(res, player)

        def _absent_notices():
            try:
                from core.attendance_notices import send_absent_notices
                send_absent_notices(res.get("absent") or [], player=player)
            except Exception as exc:
                _log(f"[telegram] Absent notices skipped: {exc}", player)
        threading.Thread(target=_absent_notices, daemon=True).start()

        msg = f"Attendance completed in {res['seconds']}s: {len(res['present'])} present, {len(res['absent'])} absent."
        if res["present"]:
            msg += f" Present: {', '.join(res['present'][:20])}."
        if res["absent"]:
            msg += f" Absent: {', '.join(res['absent'][:20])}."
        _log(msg, player)
        return msg

    if action == "behavior":
        try:
            duration_s = float(parameters.get("duration_s", 60) or 60)
        except (TypeError, ValueError):
            duration_s = 60.0
        try:
            from actions import tejas_behavior as _beh
            from actions import tejas_engine as _engine
            _engine.hud_stream(player, True)
            try:
                res = _beh.run_monitor(
                    duration_s=duration_s, frame_cb=_make_feeder(dashboard, player),
                    log=lambda m: print(f"[tejas_behavior] {m}"))
            finally:
                _engine.hud_stream(player, False)
                if dashboard is not None:
                    try:
                        dashboard.set_camera_frame(None)
                    except Exception:
                        pass
        except RuntimeError as e:
            msg = str(e)
            _log(msg, player)
            return msg
        if "error" in res:
            _log(res["error"], player)
            return res["error"]
        live = res.get("live", [])
        att = sum(1 for l in live if l.get("status") == "ATTENTIVE")
        lines = [f"Behaviour watch done in {res['seconds']}s: {len(live)} tracked, "
                 f"{att} attentive, {res['events']} transitions logged."]
        for l in live[:20]:
            lines.append(f"- {l['name']}: {l['status']} ({l['reason']})")
        for s in (res.get("summary") or [])[:10]:
            lines.append(f"- {s['name']}: {s['attentivePct']}% attentive")
        msg = "\n".join(lines)
        _log(msg, player)
        return msg

    if action == "webhook":
        new_url = str(parameters.get("webhook_url") or parameters.get("url") or "").strip()
        new_chat = str(parameters.get("chat_id") or parameters.get("telegram_chat_id") or "").strip()
        new_token = str(parameters.get("bot_token") or parameters.get("telegram_bot_token") or "").strip()
        cfg_file = _base_dir() / "config" / "api_keys.json"
        cfg = {}
        if cfg_file.exists():
            try:
                cfg = json.loads(cfg_file.read_text(encoding="utf-8"))
            except Exception:
                cfg = {}
        updated_items = []
        if new_token:
            cfg["telegram_bot_token"] = new_token
            updated_items.append("Telegram Bot Token configured")
        if new_url:
            cfg["n8n_webhook_url"] = new_url
            updated_items.append(f"Webhook URL: {new_url}")
        if new_chat:
            cfg["telegram_chat_id"] = new_chat
            updated_items.append(f"Telegram Chat ID: {new_chat}")

        if updated_items:
            cfg_file.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
            _log(f"[telegram] Updated: {'; '.join(updated_items)}", player)
            if new_token or new_url or new_chat:
                def _ping():
                    from core.telegram_n8n import send_text
                    ok, detail = send_text(
                        "Veridic 1.0 Telegram connected!",
                        event="test_ping",
                        chat_id=new_chat or str(cfg.get("telegram_chat_id") or ""),
                        timeout=5,
                    )
                    _log(f"[telegram] Test message {'sent' if ok else 'failed'}: {detail}", player)
                threading.Thread(target=_ping, daemon=True).start()
            return f"Updated settings: {'; '.join(updated_items)}."
        else:
            current_url = cfg.get("n8n_webhook_url", "")
            current_chat = cfg.get("telegram_chat_id", "")
            token_state = "Configured" if str(cfg.get("telegram_bot_token") or "").strip() else "None"
            return (f"Telegram Bot Token: {token_state}\n"
                    f"n8n webhook URL: {current_url or 'None'}\n"
                    f"Telegram Chat ID: {current_chat or 'None'}")

    # action == export
    kind = str(parameters.get("kind", "attendance") or "attendance").strip().lower()
    if kind not in ("attendance", "behavior", "both"):
        kind = "attendance"
    try:
        from actions import tejas_store as _store
        out_dir = _base_dir() / "memory" / "tejas_exports"
        out_dir.mkdir(parents=True, exist_ok=True)
        date = str(parameters.get("date", "") or "").strip() or _store._today()
        made = []
        if kind in ("attendance", "both"):
            recs = [r for r in _store.load_records() if r["date"] == date]
            total = len(_store.load_students())
            p = _store.export_attendance_csv(recs, total, out_dir / f"attendance_{date}.csv", date)
            made.append(str(p))
        if kind in ("behavior", "both"):
            evs = [e for e in _store.load_events() if e["date"] == date]
            summ = _store.summarize_behavior(evs)
            p = _store.export_behavior_csv(summ, evs, out_dir / f"behavior_{date}.csv", date)
            made.append(str(p))
    except Exception as e:
        msg = f"Export failed: {e}"
        _log(msg, player)
        return msg
    msg = "Exported: " + "; ".join(made)
    _log(msg, player)
    return msg


TOOL = {
    "name": "tejas_control",
    "description": (
        "Python-native TEJAS face system (enrollment, unenrollment, attendance, behaviour, Telegram notifications). "
        "Use when the user says take or mark attendance, hazri lo, enroll or "
        "register a face, add or enroll a new student, unenroll or delete student, check behaviour, watch the class, show records, "
        "export attendance, or connect n8n webhook. 'enroll' registers a face from the webcam (needs "
        "name), 'unenroll' removes a student from face database (needs name), 'start' runs a group attendance scan and sends Telegram alerts via n8n webhook, "
        "'behavior' watches attentiveness, 'list' shows enrolled students, 'status' reports "
        "enrollments + today's present/absent, 'export' writes attendance/behavior CSVs, "
        "'webhook' configures or tests the Telegram bot token, optional n8n webhook URL and chat id, 'notify' sends attendance report to Telegram."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "'enroll' register a face, 'unenroll' delete student from database, 'start' attendance scan, 'behavior' attentiveness watch, 'list' roster, 'status' state + today, 'export' CSVs, 'webhook' configure n8n Telegram webhook, 'notify' send attendance Telegram report.",
                "enum": ["enroll", "unenroll", "start", "behavior", "list", "status", "export", "webhook", "notify"],
            },
            "name": {"type": "STRING", "description": "Student name for action='enroll' or 'unenroll'"},
            "rollNo": {"type": "STRING", "description": "Roll number for enroll"},
            "grNumber": {"type": "STRING", "description": "GR number for enroll"},
            "className": {"type": "STRING", "description": "Class for enroll (e.g. 10)"},
            "division": {"type": "STRING", "description": "Division for enroll (e.g. A)"},
            "mobile": {"type": "STRING", "description": "10-digit mobile for enroll"},
            "telegram_chat_id": {"type": "STRING", "description": "Optional parent Telegram chat ID for absent notices"},
            "angles": {"type": "STRING", "description": "Enroll angles: 'front' (default, ~15s) or 'front,left,right' (~40s)"},
            "duration_s": {"type": "STRING", "description": "Scan/watch length in seconds (default 12 for 'start', 60 for 'behavior'; 10-300)"},
            "kind": {
                "type": "STRING",
                "description": "Export kind for action='export'.",
                "enum": ["attendance", "behavior", "both"],
            },
            "date": {"type": "STRING", "description": "Date YYYY-MM-DD for export (default today)"},
            "bot_token": {"type": "STRING", "description": "Telegram BotFather token for direct Telegram notifications (action='webhook')"},
            "webhook_url": {"type": "STRING", "description": "n8n Webhook URL for Telegram notifications (action='webhook')"},
            "chat_id": {"type": "STRING", "description": "Telegram chat ID for notifications (action='webhook')"},
        },
        "required": [],
    },
    "handler": tejas_control,
}
