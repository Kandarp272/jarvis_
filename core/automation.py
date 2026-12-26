"""Background timetable reminders and weekly reports for Veridic 1.0."""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime
from pathlib import Path

_lock = threading.Lock()
_thread: threading.Thread | None = None
_stop = threading.Event()
_state_lock = threading.Lock()


def _base_dir() -> Path:
    return Path(__file__).resolve().parent.parent


def _state_path() -> Path:
    mem = _base_dir() / "memory"
    mem.mkdir(parents=True, exist_ok=True)
    return mem / "automation_state.json"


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


def _check_school_hub(log, now: datetime) -> None:
    from core import school_hub
    from core.timetable_excel import sync_timetable_folder
    from core.telegram_n8n import get_chat_id, load_config, send_text
    try:
        sync_res = sync_timetable_folder()
        for fs in sync_res.get("files_synced") or []:
            log(f"timetable excel synced: {fs.get('file')} ({fs.get('slots_added', 0)} slots)")
        for err in sync_res.get("errors") or []:
            log(f"timetable excel error: {err}")
    except Exception as exc:
        log(f"timetable excel sync skipped: {exc}")
    cfg = load_config()
    if not cfg.get("timetable_reminders_enabled", True):
        return
    fallback_chat = get_chat_id(cfg)
    for brief in school_hub.due_pre_lecture_alerts(now):
        # Strictly route to the teacher's private DM (or owner fallback) — never a student group!
        target_chat = str(brief.get("teacher_chat_id") or fallback_chat or "").strip()
        if not target_chat:
            continue
        ok, detail = send_text(
            brief["text"],
            event="school_hub_brief",
            chat_id=target_chat,
            reply_markup=brief.get("reply_markup"),
            timeout=10,
        )
        if ok:
            school_hub.mark_alert_sent(brief["alert_key"], "pre_lecture")
            log(f"lecture brief sent: {brief['section_name']} {brief['subject']} -> {brief.get('teacher_name') or target_chat}")
        else:
            log(f"lecture brief failed: {detail}")
    for chk in school_hub.due_post_lecture_checkins(now):
        target_chat = str(chk.get("teacher_chat_id") or fallback_chat or "").strip()
        if not target_chat:
            continue
        ok, detail = send_text(
            chk["text"],
            event="school_hub_checkin",
            chat_id=target_chat,
            reply_markup=chk.get("reply_markup"),
            timeout=10,
        )
        if ok:
            school_hub.mark_alert_sent(chk["alert_key"], "post_checkin")
            log(f"post-lecture check-in sent: {chk['section_name']} {chk['subject']}")
        else:
            log(f"post-lecture check-in failed: {detail}")


def _check_timetable(log, now: datetime) -> None:
    from core.timetable import due_reminders
    from core import school_hub
    from core.telegram_n8n import get_chat_id, load_config, send_text
    cfg = load_config()
    if not cfg.get("timetable_reminders_enabled", True):
        return
    chat = get_chat_id(cfg)
    if not chat:
        return
    managed = school_hub.managed_legacy_ids()
    with _state_lock:
        state = _load_state()
    for item in due_reminders(now):
        if str(item.get("id") or "") in managed:
            continue
        key = item["remind_key"]
        if state.get(key):
            continue
        mins = item.get("minutes_left", 0)
        when = "now" if mins <= 0 else f"in {mins} min"
        extra = " ".join(x for x in (item.get("className", ""), item.get("room", "")) if x)
        msg = f"⏰ Class reminder: {item.get('subject', 'Class')} starts at {item.get('time', '')} ({when})."
        if extra:
            msg += f"\n{extra}"
        ok, detail = send_text(msg, event="timetable_reminder", chat_id=chat, timeout=10)
        if ok:
            state[key] = now.isoformat(timespec="seconds")
            log(f"timetable reminder sent: {item.get('subject')} {item.get('time')}")
        else:
            log(f"timetable reminder failed: {detail}")
    with _state_lock:
        _save_state(state)


def _check_weekly(log, now: datetime) -> None:
    from core.reporting import send_weekly_report
    from core.telegram_n8n import load_config
    cfg = load_config()
    if not cfg.get("weekly_report_enabled", True):
        return
    try:
        day = int(cfg.get("weekly_report_day", 6))
    except (TypeError, ValueError):
        day = 6
    raw_time = str(cfg.get("weekly_report_time", "18:00") or "18:00").strip()
    try:
        hh, mm = [int(x) for x in raw_time.split(":")[:2]]
    except Exception:
        hh, mm = 18, 0
    if now.weekday() != day or (now.hour, now.minute) < (hh, mm):
        return
    iso = now.isocalendar()
    week_key = f"weekly:{iso[0]}-W{iso[1]:02d}"
    with _state_lock:
        state = _load_state()
    if state.get(week_key):
        return
    ok, detail = send_weekly_report()
    if ok:
        state[week_key] = now.isoformat(timespec="seconds")
        log("weekly report sent")
    else:
        log(f"weekly report failed: {detail}")
    with _state_lock:
        _save_state(state)


def _loop(log) -> None:
    while not _stop.is_set():
        try:
            now = datetime.now()
            _check_school_hub(log, now)
            _check_timetable(log, now)
            _check_weekly(log, now)
        except Exception as exc:
            try:
                log(f"error: {type(exc).__name__}: {exc}")
            except Exception:
                pass
        _stop.wait(20.0)


def start_scheduler(log=print) -> bool:
    global _thread
    with _lock:
        if _thread is not None and _thread.is_alive():
            return True
        _stop.clear()
        _thread = threading.Thread(target=_loop, args=(log,), daemon=True,
                                   name="VeridicAutomation")
        _thread.start()
        return True


def stop_scheduler() -> None:
    _stop.set()
