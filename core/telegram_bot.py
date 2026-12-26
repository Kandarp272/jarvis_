"""Small Telegram Bot command listener for Veridic 1.0.

It long-polls the configured bot, accepts commands only from the configured
telegram_chat_id, and replies in the same chat.
"""
from __future__ import annotations

import json
import threading
import time
import urllib.request
from datetime import date
from pathlib import Path

from core.telegram_n8n import (
    TELEGRAM_API,
    answer_callback_query,
    get_bot_token,
    get_chat_id,
    load_config,
    send_document,
    send_text,
)
from memory.config_manager import save_setting

_lock = threading.Lock()
_thread: threading.Thread | None = None
_stop = threading.Event()
_board_prep_cb = None


def set_board_prep_callback(cb) -> None:
    """Register a desktop slot/callable invoked by Telegram `[Open Board Ready]` buttons."""
    global _board_prep_cb
    _board_prep_cb = cb


def _state_path() -> Path:
    mem = Path(__file__).resolve().parent.parent / "memory"
    mem.mkdir(parents=True, exist_ok=True)
    return mem / "telegram_bot_state.json"


def _load_state() -> dict:
    try:
        data = json.loads(_state_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_state(data: dict) -> None:
    p = _state_path()
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)


def _get_updates(token: str, offset: int, timeout: int = 25) -> list[dict]:
    url = f"{TELEGRAM_API}/bot{token}/getUpdates?timeout={timeout}&offset={offset}"
    with urllib.request.urlopen(url, timeout=timeout + 10) as resp:
        data = json.loads(resp.read().decode("utf-8", "replace"))
    if not data.get("ok"):
        raise RuntimeError(data.get("description") or "getUpdates failed")
    return data.get("result") or []


def _attendance_status() -> str:
    from actions import tejas_store as store
    from actions.tejas_control import format_attendance_telegram_message
    students = store.load_students()
    today = store._today()
    recs = [r for r in store.load_records() if r.get("date") == today]
    present = [r["name"] for r in recs if r.get("status") == "present"]
    absent = [r["name"] for r in recs if r.get("status") == "absent"]
    if not recs:
        return f"No attendance recorded today ({today}). Enrolled students: {len(students)}."
    return (f"Attendance for {today}\n"
            f"Enrolled: {len(students)}\n"
            f"Present ({len(present)}): {', '.join(present[:30]) or 'None'}\n"
            f"Absent ({len(absent)}): {', '.join(absent[:30]) or 'None'}")


def _study_report() -> str:
    from core.study_tracker import (
        format_telegram_report_message,
        generate_daily_report_card,
    )
    return format_telegram_report_message(generate_daily_report_card())


def _help_text() -> str:
    return ("Veridic 1.0 commands:\n"
            "/status - today's attendance\n"
            "/report - attendance + study report\n"
            "/study - today's study report\n"
            "/scan [seconds] - run face attendance scan\n"
            "/notes <topic> - make and send notes PDF\n"
            "/timetable - today's classes\n"
            "/timetable add HH:MM Subject [class] - add daily class\n"
            "/weekly - send weekly report\n"
            "/backup - create backup and send zip\n"
            "/parent <student> <chat_id> - set parent chat\n"
            "/parents - list parent chat mappings\n"
            "/myday - today's allotted lectures + next topic\n"
            "/last <10-A> <Subject> | <topic> - update last taught topic\n"
            "/help - show this help")


def _handle_command(text: str, chat_id: str, log=print) -> str:
    raw = str(text or "").strip()
    if not raw:
        return ""
    low = raw.lower()
    parts = low.split()
    cmd = parts[0].split("@")[0] if parts else ""

    # Allow simple words without a slash from a phone keyboard.
    if not cmd.startswith("/"):
        mapping = {
            "status": "/status", "attendance": "/status",
            "report": "/report", "study": "/study",
            "timetable": "/timetable", "weekly": "/weekly",
            "backup": "/backup", "help": "/help",
        }
        if low in mapping:
            cmd = mapping[low]
            parts = [cmd]
        else:
            return _help_text()

    if cmd in ("/start", "/help"):
        return _help_text()

    if cmd == "/status":
        return _attendance_status()

    if cmd == "/report":
        return _attendance_status() + "\n\n" + _study_report()

    if cmd == "/study":
        return _study_report()

    if cmd == "/scan":
        seconds = 10
        if len(parts) > 1:
            try:
                seconds = max(3, min(120, int(parts[1])))
            except ValueError:
                seconds = 10
        from actions.tejas_control import tejas_control
        log(f"running attendance scan for {seconds}s")
        return tejas_control({"action": "start", "duration_s": seconds})

    if cmd == "/notes":
        topic = raw[len(parts[0]):].strip() or "Quadratic Equations"
        try:
            import plugins.notes_generator as ng
            ok, title, pdf_path, _ = ng.generate_notes_pdf(
                topic=topic, share_telegram=False, chat_id=chat_id
            )
            if not pdf_path or not Path(pdf_path).is_file():
                return "Could not create the notes PDF."
            caption = f"📚 Veridic Study Notes: {title}"
            sent, detail = send_document(pdf_path, caption=caption,
                                         event="study_notes", chat_id=chat_id, timeout=30)
            return (f"Notes PDF sent: {title}" if sent
                    else f"Notes created, but Telegram send failed: {detail}")
        except Exception as exc:
            return f"Notes generation failed: {exc}"

    if cmd == "/timetable":
        from core import timetable
        if len(parts) >= 2 and parts[1] == "add":
            # /timetable add 08:00 Maths [class] [room]
            tokens = raw.split()
            if len(tokens) < 4:
                return "Usage: /timetable add HH:MM Subject [class] [room]"
            when = tokens[2]
            rest = tokens[3:]
            subject = rest[0]
            class_name = rest[1] if len(rest) > 1 else ""
            room = " ".join(rest[2:]) if len(rest) > 2 else ""
            try:
                row = timetable.add_class(subject, when, days="daily",
                                          class_name=class_name, room=room)
                return f"Class added: {row['subject']} at {row['time']} daily."
            except Exception as exc:
                return f"Could not add class: {exc}"
        return timetable.format_classes(date.today().weekday())

    if cmd == "/weekly":
        from core.reporting import send_weekly_report
        ok, detail = send_weekly_report(chat_id=chat_id)
        return "Weekly report sent." if ok else f"Weekly report failed: {detail}"

    if cmd == "/backup":
        from core.backup import create_backup
        try:
            path = create_backup()
            caption = "Veridic 1.0 backup"
            ok, detail = send_document(path, caption=caption, event="backup",
                                       chat_id=chat_id, timeout=60)
            return ("Backup created and sent." if ok
                    else f"Backup created at {path.name}, but Telegram send failed: {detail}")
        except Exception as exc:
            return f"Backup failed: {exc}"

    if cmd == "/parent":
        if len(parts) < 3:
            return "Usage: /parent <student name or roll> <chat_id>"
        from core.attendance_notices import set_parent_chat
        # Use last token as chat_id, everything between command and chat_id as student.
        tokens = raw.split()
        if len(tokens) < 3:
            return "Usage: /parent <student name or roll> <chat_id>"
        chat_value = tokens[-1]
        student_key = " ".join(tokens[1:-1])
        try:
            set_parent_chat(student_key, chat_value)
            return f"Parent chat saved for {student_key}."
        except Exception as exc:
            return f"Could not save parent chat: {exc}"

    if cmd == "/parents":
        cfg = load_config()
        mapping = cfg.get("parent_chat_ids")
        if not isinstance(mapping, dict) or not mapping:
            return "No parent chats set. Use /parent <student> <chat_id>."
        return "\n".join(f"{k}: {v}" for k, v in sorted(mapping.items()))

    if cmd in ("/myday", "/next", "/last"):
        from core import school_hub
        handled, reply = school_hub.handle_teacher_dm(raw, chat_id)
        if handled:
            return reply
        if cmd in ("/myday", "/next"):
            snap = school_hub.get_hub_snapshot()
            sched = snap.get("today_schedule") or []
            if not sched:
                return "No School Hub lectures scheduled for today."
            return "\n\n---\n\n".join(item["text"] for item in sched)
        return "Usage: /last 10-A Maths | Quadratic Formula"

    return "Unknown command.\n\n" + _help_text()


def _loop(log=print) -> None:
    state = _load_state()
    offset = int(state.get("offset", 0) or 0)
    first = True
    while not _stop.is_set():
        cfg = load_config()
        token = get_bot_token(cfg)
        owner_chat = get_chat_id(cfg)
        if not token or not owner_chat:
            _stop.wait(5.0)
            continue
        try:
            # On first run, mark existing updates as read instead of replaying old messages.
            if first and "offset" not in state:
                try:
                    existing = _get_updates(token, 0, timeout=0)
                    if existing:
                        offset = max(int(u.get("update_id", 0)) for u in existing) + 1
                        p = _state_path()
                        tmp = p.with_suffix(".json.tmp")
                        tmp.write_text(json.dumps({"offset": offset}), encoding="utf-8")
                        tmp.replace(p)
                except Exception:
                    pass
                first = False
                state = _load_state()
            updates = _get_updates(token, offset, timeout=25)
            for update in updates:
                uid = int(update.get("update_id", 0))
                offset = max(offset, uid + 1)
                state["offset"] = offset
                try:
                    _save_state(state)
                except Exception:
                    pass
                cb = update.get("callback_query")
                if isinstance(cb, dict):
                    cb_id = str(cb.get("id") or "")
                    cb_data = str(cb.get("data") or "")
                    cb_msg = cb.get("message") or {}
                    cb_chat = str((cb_msg.get("chat") or {}).get("id") or "")
                    from core import school_hub
                    is_teacher = bool(cb_chat and school_hub.find_teacher_by_chat_id(cb_chat))
                    if cb_chat and (cb_chat == str(owner_chat) or is_teacher):
                        handled, toast, reply = school_hub.handle_telegram_callback(
                            cb_data, chat_id=cb_chat, board_prep_cb=_board_prep_cb,
                        )
                        if handled:
                            answer_callback_query(cb_id, text=toast, timeout=10)
                            if reply:
                                send_text(reply, event="school_hub_reply", chat_id=cb_chat, timeout=15)
                            continue
                    if cb_id:
                        answer_callback_query(cb_id, text="Not authorized", timeout=10)
                    continue

                msg = update.get("message") or update.get("edited_message") or {}
                chat = msg.get("chat") or {}
                chat_id = str(chat.get("id") or "")
                text = str(msg.get("text") or "").strip()
                if not chat_id or not text:
                    continue
                from core import school_hub
                is_owner = (chat_id == str(owner_chat))
                is_teacher = bool(school_hub.find_teacher_by_chat_id(chat_id))
                if not is_owner and not is_teacher:
                    try:
                        send_text("Not authorized.", event="bot_reply", chat_id=chat_id, timeout=10)
                    except Exception:
                        pass
                    continue
                if not is_owner and is_teacher:
                    handled, reply = school_hub.handle_teacher_dm(text, chat_id)
                    if not handled:
                        reply = (
                            "Teacher commands:\n"
                            "/myday — today's lectures & next topics\n"
                            "10-B Maths stopped at <topic> — update progress"
                        )
                    send_text(reply, event="school_hub_reply", chat_id=chat_id, timeout=15)
                    continue
                # Owner chat also accepts natural "10-B Maths stopped at ..." replies
                handled, dm_reply = school_hub.handle_teacher_dm(text, chat_id)
                if handled and not text.startswith("/"):
                    send_text(dm_reply, event="school_hub_reply", chat_id=chat_id, timeout=15)
                    continue
                try:
                    reply = _handle_command(text, chat_id, log=log)
                except Exception as exc:
                    reply = f"Command failed: {exc}"
                if reply:
                    send_text(reply, event="bot_reply", chat_id=chat_id, timeout=15)
        except Exception as exc:
            # Network hiccups should not kill the listener.
            log(f"poll error: {type(exc).__name__}: {exc}")
            _stop.wait(3.0)


def start_bot_listener(log=print) -> bool:
    global _thread
    with _lock:
        if _thread is not None and _thread.is_alive():
            return True
        _stop.clear()
        _thread = threading.Thread(target=_loop, args=(log,), daemon=True,
                                   name="VeridicTelegramBot")
        _thread.start()
        return True


def stop_bot_listener() -> None:
    _stop.set()
