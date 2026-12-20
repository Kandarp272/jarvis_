"""Teacher bridge for Veridic 1.0 — Smartboard <-> Teacher PWA.

Noticeboard + assignment inbox + doubt topics + grading queue, all as local
JSON the Student/Teacher apps sync over LAN (dashboard /api/files).
File-first, offline-safe: no model call on the hot path except optional
doubt clustering (skipped offline — list is returned instead).

Files:
  memory/classroom_announce.json — [{at, class, text}]
  memory/assignments.json — [{id, at, class, topic, details, due, status}]
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


_BASE = _base_dir()
_ANNOUNCE = _BASE / "memory" / "classroom_announce.json"
_ASSIGN = _BASE / "memory" / "assignments.json"
_CACHE = _BASE / "memory" / "study_cache.json"


def _log(msg: str, player=None) -> None:
    try:
        print(f"[Teacher] {msg}")
    except UnicodeEncodeError:
        print(("[Teacher] " + msg).encode("ascii", "replace").decode("ascii"))
    if player:
        try:
            player.write_log(f"VERIDIC: {msg}")
        except Exception:
            pass


def _load_list(path: Path) -> list:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            for k in ("items", "announcements", "assignments"):
                if isinstance(data.get(k), list):
                    return data[k]
    except Exception:
        pass
    return []


def _save_list(path: Path, items: list, cap: int = 50) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(items[-cap:], indent=2, ensure_ascii=False),
                        encoding="utf-8")
    except Exception as e:
        print(f"[Teacher] save failed: {e}")


def _clean_speech(text: str) -> str:
    t = re.sub(r"\*\*(.+?)\*\*", r"\1", text or "")
    return "\n".join(
        ("• " + s[2:].strip()) if s.strip().startswith(("* ", "- ")) else ln
        for ln, s in ((ln, ln.strip()) for ln in t.split("\n")))


def _do_announce(text: str, class_name: str, player=None) -> str:
    items = _load_list(_ANNOUNCE)
    items.append({"at": time.strftime("%Y-%m-%d %H:%M"),
                  "class": class_name or "all", "text": text[:500]})
    _save_list(_ANNOUNCE, items)
    msg = f"Notice board par lagaya ({class_name or 'all'}): {text[:120]} / सूचना posted."
    _log(msg, player)
    return msg


def _do_assign(topic: str, details: str, due: str, class_name: str, player=None) -> str:
    items = _load_list(_ASSIGN)
    aid = f"a{int(time.time()) % 100000:05d}"
    items.append({"id": aid, "at": time.strftime("%Y-%m-%d %H:%M"),
                  "class": class_name or "all", "topic": topic[:200],
                  "details": details[:1000], "due": due[:40], "status": "pending"})
    _save_list(_ASSIGN, items, cap=100)
    msg = (f"Assignment diya ({aid}, {class_name or 'all'}): {topic[:100]}"
           + (f", due {due}" if due else "") + ". / गृहकार्य दिया गया।")
    _log(msg, player)
    return msg


def _do_list(class_name: str, player=None) -> str:
    ann = _load_list(_ANNOUNCE)[-5:]
    asg = [a for a in _load_list(_ASSIGN) if a.get("status") == "pending"][-8:]
    if class_name and class_name.lower() != "all":
        ann = [a for a in ann if a.get("class") in ("all", class_name)]
        asg = [a for a in asg if a.get("class") in ("all", class_name)]
    lines = [f"Noticeboard + pending ({class_name or 'all'}):"]
    for a in ann:
        lines.append(f"• [{a.get('at','')}] {a.get('text','')[:120]}")
    for a in asg:
        lines.append(f"• {a.get('id','')}: {a.get('topic','')[:100]}"
                     + (f" (due {a.get('due','')})" if a.get("due") else ""))
    if len(lines) == 1:
        return "Kuch nahi hai — no notices or pending work. / कोई सूचना नहीं।"
    out = "\n".join(lines)[:3000]
    if player:
        try:
            if hasattr(player, "show_content"):
                player.show_content("TEACHER — Noticeboard", out[:4000])
        except Exception:
            pass
    return out


def _do_doubts(player=None) -> str:
    try:
        data = json.loads(_CACHE.read_text(encoding="utf-8"))
    except Exception:
        data = {}
    topics: dict[str, int] = {}
    for k in data:
        if k.startswith("guru|"):
            q = k.split("|", 1)[1][:60] if "|" in k else k[:60]
            topics[q] = topics.get(q, 0) + 1
    if not topics:
        return "Abhi koi doubts nahi — Guru cache empty. / No doubts yet."
    top = sorted(topics.items(), key=lambda kv: -kv[1])[:5]
    lines = ["Common doubts (Guru cache):"]
    lines += [f"• {q} (x{n})" for q, n in top]
    out = "\n".join(lines)
    _log(out, player)
    return out + "\n/ इन्हें कल revision me lo."


def _do_grading(player=None) -> str:
    pend = [a for a in _load_list(_ASSIGN) if a.get("status") == "pending"]
    if not pend:
        return "Grading queue empty — sab checked. / जांचने को कुछ नहीं।"
    lines = [f"Grading queue ({len(pend)} pending):"]
    for a in pend[-10:]:
        lines.append(f"• {a.get('id','')}: {a.get('topic','')[:80]} [{a.get('class','')}]")
    out = "\n".join(lines)
    _log(out, player)
    return out + "\nSay 'teacher done <id>' to mark checked. / जांचकर done bolo."


def _do_done(aid: str, player=None) -> str:
    items = _load_list(_ASSIGN)
    for a in items:
        if str(a.get("id", "")).lower() == aid.lower():
            a["status"] = "done"
            _save_list(_ASSIGN, items, cap=100)
            msg = f"{aid} checked — shabash. / {aid} जांचा गया।"
            _log(msg, player)
            return msg
    return f"{aid} nahi mila. / ID not found."


def teacher_bridge(parameters: dict, player=None) -> str:
    action = str(parameters.get("action", "list") or "list").strip().lower()
    text = str(parameters.get("text", "") or "").strip()
    topic = str(parameters.get("topic", "") or "").strip()
    details = str(parameters.get("details", "") or "").strip()
    due = str(parameters.get("due", "") or "").strip()
    class_name = str(parameters.get("class_name", "") or "").strip()
    aid = str(parameters.get("id", "") or "").strip()

    if action == "announce":
        if not text:
            return "Notice text batao, e.g. kal test hai. / Give notice text."
        return _clean_speech(_do_announce(text, class_name, player))[:2000]
    if action == "assign":
        if not topic:
            return "Topic batao, e.g. fractions ex 3. / Give assignment topic."
        return _clean_speech(_do_assign(topic, details, due, class_name, player))[:2000]
    if action == "doubts":
        return _clean_speech(_do_doubts(player))[:2000]
    if action == "grading":
        return _clean_speech(_do_grading(player))[:2000]
    if action == "done":
        if not aid:
            return "ID batao, e.g. teacher done a12345. / Give assignment ID."
        return _clean_speech(_do_done(aid, player))[:2000]
    return _clean_speech(_do_list(class_name, player))[:2000]


TOOL = {
    "name": "teacher_bridge",
    "description": (
        "Teacher noticeboard + assignments + grading queue (Smartboard <-> Teacher PWA). "
        "Use when the user says notice lagao, announcement karo, homework do, assignment do, "
        "doubts dekho, grading queue, copy check karo. 'announce' posts notice, 'assign' gives "
        "homework, 'list' shows board, 'doubts' shows common Guru topics, 'grading' lists "
        "pending checks, 'done' marks one checked. All saved locally for phone sync."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "'list' (default), 'announce', 'assign', 'doubts', 'grading', 'done'"},
            "text": {"type": "STRING", "description": "Notice text for announce"},
            "topic": {"type": "STRING", "description": "Assignment topic for assign"},
            "details": {"type": "STRING", "description": "Assignment details/questions"},
            "due": {"type": "STRING", "description": "Due date, e.g. 2026-10-10"},
            "class_name": {"type": "STRING", "description": "e.g. VII-B or all"},
            "id": {"type": "STRING", "description": "Assignment ID for done"},
        },
        "required": [],
    },
    "handler": teacher_bridge,
}
