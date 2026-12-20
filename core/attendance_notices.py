"""Send Telegram notices to parents when a student is marked absent."""
from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path

from memory.config_manager import load_api_keys, save_setting

_LOCK = threading.Lock()


def _state_path() -> Path:
    from pathlib import Path as _P
    base = _P(__file__).resolve().parent.parent
    mem = base / "memory"
    mem.mkdir(parents=True, exist_ok=True)
    return mem / "notices_state.json"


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


def _parent_map() -> dict:
    cfg = load_api_keys()
    raw = cfg.get("parent_chat_ids")
    if isinstance(raw, dict):
        return {str(k).strip().lower(): str(v).strip()
                for k, v in raw.items() if str(k).strip() and str(v).strip()}
    return {}


def set_parent_chat(student_key: str, chat_id: str) -> dict:
    key = str(student_key or "").strip()
    chat = str(chat_id or "").strip()
    if not key or not chat:
        raise ValueError("student and chat_id are required")
    cfg = load_api_keys()
    mapping = cfg.get("parent_chat_ids")
    mapping = dict(mapping) if isinstance(mapping, dict) else {}
    mapping[key] = chat
    save_setting("parent_chat_ids", mapping)
    return mapping


def _chat_for_student(student: dict, mapping: dict) -> str:
    for key in ("telegram_chat_id", "telegramChatId"):
        val = str(student.get(key) or "").strip()
        if val:
            return val
    for key in ("id", "rollNo", "grNumber", "name"):
        val = str(student.get(key) or "").strip().lower()
        if val and val in mapping:
            return mapping[val]
    return ""


def send_absent_notices(absent_names: list[str] | None = None, player=None) -> dict:
    cfg = load_api_keys()
    if not cfg.get("absent_notices_enabled", True):
        return {"sent": 0, "skipped": "disabled"}
    from actions import tejas_store as store
    from core.telegram_n8n import get_chat_id, send_text

    today = store._today()
    records = [r for r in store.load_records() if r.get("date") == today and r.get("status") == "absent"]
    names = {str(n).strip().lower() for n in (absent_names or []) if str(n).strip()}
    if names:
        records = [r for r in records if str(r.get("name", "")).strip().lower() in names]
    if not records:
        return {"sent": 0, "absent": 0}
    students = store.load_students()
    by_id = {s.get("id"): s for s in students}
    mapping = _parent_map()
    main_chat = get_chat_id(cfg)
    with _LOCK:
        state = _load_state()
    sent = 0
    unmapped: list[tuple[str, str]] = []
    for rec in records:
        sid = rec.get("id") or ""
        name = rec.get("name") or sid
        stu = by_id.get(sid, rec)
        key = f"absent:{today}:{sid}"
        if state.get(key):
            continue
        chat = _chat_for_student(stu, mapping)
        roll = rec.get("rollNo") or stu.get("rollNo") or ""
        roll_bit = f" (Roll {roll})" if roll else ""
        if chat:
            msg = (f"📌 Veridic 1.0 absent notice\n"
                   f"{name}{roll_bit} was marked absent on {today}.")
            ok, _detail = send_text(msg, event="absent_notice", chat_id=chat, timeout=10)
            if ok:
                sent += 1
                state[key] = datetime.now().isoformat(timespec="seconds")
        else:
            unmapped.append((f"{name}{roll_bit}", key))
    if unmapped and main_chat:
        names = ", ".join(x[0] for x in unmapped)
        msg = (f"📌 Veridic 1.0 absent notice — {today}\n"
               f"Absent: {names}")
        ok, _detail = send_text(msg, event="absent_notice", chat_id=main_chat, timeout=10)
        if ok:
            sent += 1
            now_iso = datetime.now().isoformat(timespec="seconds")
            for _text, key in unmapped:
                state[key] = now_iso
    with _LOCK:
        _save_state(state)
    if player is not None and sent:
        try:
            player.write_log(f"[telegram] Sent {sent} absent notice(s).")
        except Exception:
            pass
    return {"sent": sent, "absent": len(records)}
