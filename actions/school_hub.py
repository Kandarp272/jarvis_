"""actions/school_hub.py — Voice & AI tool for School Timetable, Progress & Proxy Handoffs."""
from __future__ import annotations

from datetime import date
from typing import Any


def _log(msg: str, player=None) -> None:
    if player is not None:
        try:
            player.write_log(f"Veridic 1.0: {msg}")
        except Exception:
            pass


def school_hub_tool(parameters: dict[str, Any] | None = None, player=None, **_kwargs) -> str:
    from core import school_hub
    from core.telegram_n8n import send_text

    p = dict(parameters or {})
    act = str(p.get("action") or "today").strip().lower()
    try:
        if act in ("today", "schedule", "list", "brief"):
            snap = school_hub.get_hub_snapshot(target_date=p.get("date"))
            sched = snap.get("today_schedule") or []
            if not sched:
                msg = f"No lectures scheduled for {snap['day_name']} ({snap['date']})."
            else:
                msg = "\n\n".join(item["text"] for item in sched)
        elif act == "add_teacher":
            rec = school_hub.upsert_teacher(
                name=str(p.get("teacher") or p.get("name") or ""),
                telegram_chat_id=str(p.get("chat_id") or p.get("telegram_chat_id") or ""),
                subjects=p.get("subjects") or p.get("subject") or [],
            )
            msg = f"Saved teacher: {rec['name']} (id: {rec['teacher_id']})."
        elif act == "add_slot":
            days = school_hub.parse_days(p.get("days") or p.get("day") or "mon-fri")
            created = []
            for d in days:
                sl = school_hub.add_slot(
                    day=d,
                    start_time=str(p.get("start_time") or p.get("time") or ""),
                    end_time=str(p.get("end_time") or ""),
                    duration_min=int(p.get("duration_min") or 45),
                    section=str(p.get("section") or p.get("class_name") or ""),
                    grade=str(p.get("grade") or ""),
                    subject=str(p.get("subject") or ""),
                    teacher=str(p.get("teacher") or ""),
                    teacher_chat_id=str(p.get("chat_id") or ""),
                    room=str(p.get("room") or ""),
                    minutes_before=int(p.get("minutes_before") or 5),
                )
                created.append(sl)
            msg = (f"Added {len(created)} lecture slot(s) for {created[0]['section_name']} · "
                   f"{created[0]['subject']} at {created[0]['start_time']}.")
        elif act in ("log", "update_topic", "last_topic"):
            rec = school_hub.record_lecture_progress(
                section=str(p.get("section") or p.get("class_name") or ""),
                subject=str(p.get("subject") or ""),
                last_topic=str(p.get("topic") or p.get("last_topic") or ""),
                status=str(p.get("status") or "done"),
                hw_summary=str(p.get("homework") or p.get("hw_summary") or ""),
                weak_point=str(p.get("weak_point") or ""),
                source="voice_action",
            )
            nxt = f" Next recommended: {rec['next_topic']}." if rec.get("next_topic") else ""
            msg = f"Logged {rec['section_name']} · {rec['subject']} — {rec['last_topic']} ({rec['status']}).{nxt}"
        elif act in ("next_topic", "where_stopped"):
            sec = str(p.get("section") or p.get("class_name") or "")
            subj = str(p.get("subject") or "")
            latest = school_hub.get_latest_progress(sec, subj)
            nxt = (latest["next_topic"] if (latest and latest.get("next_topic"))
                   else school_hub.suggest_next_topic(sec, subj, current_topic=latest["last_topic"] if latest else ""))
            if latest:
                hw = f" Homework: {latest['hw_summary']}." if latest.get("hw_summary") else ""
                msg = (f"{latest['section_name']} · {latest['subject']}: "
                       f"last stopped at '{latest['last_topic']}' ({latest['status']} on {latest['taught_date']}).{hw}"
                       + (f" Continue with: {nxt}." if nxt else ""))
            else:
                msg = f"No prior lecture logged yet for {sec} · {subj}." + (f" Start with: {nxt}." if nxt else "")
        elif act == "pacing":
            groups = school_hub.get_pacing_overview(
                grade=str(p.get("grade") or ""),
                subject=str(p.get("subject") or ""),
            )
            if not groups:
                msg = "No pacing data yet. Add sections, timetable slots, and syllabus topics first."
            else:
                lines = []
                for g in groups:
                    lines.append(f"{g['grade']} {g['subject']}:")
                    for s in g["sections"]:
                        behind = f" ({s['periods_behind']} behind)" if s["periods_behind"] > 0 else " (on pace)"
                        lines.append(f"  - {s['section_name']}: {s['last_topic'] or 'Not started'}{behind}")
                msg = "\n".join(lines)
        elif act == "find_substitutes":
            slot_id = str(p.get("slot_id") or "")
            sec_q = str(p.get("section") or p.get("class_name") or "")
            subj_q = str(p.get("subject") or "")
            d_str = str(p.get("date") or date.today().isoformat())
            if not slot_id:
                d_obj = date.fromisoformat(d_str)
                for sl in school_hub.list_slots(day=d_obj.weekday(), target_date=d_str):
                    if (not sec_q or sl["section_name"].lower() == school_hub._normalize_section_name(sec_q).lower()) \
                       and (not subj_q or sl["subject"].lower() == subj_q.lower()):
                        slot_id = sl["slot_id"]
                        break
            if not slot_id:
                return "Could not find a matching timetable slot to check substitutes."
            res = school_hub.find_available_substitutes(slot_id, target_date=d_str)
            avail = res["available"]
            if not avail:
                msg = f"No free teachers available for {res['slot']['section_name']} · {res['slot']['subject']} ({res['slot']['start_time']}–{res['slot']['end_time']})."
            else:
                lines = [f"Free substitutes for {res['slot']['section_name']} · {res['slot']['subject']} ({res['slot']['start_time']}–{res['slot']['end_time']}):"]
                for idx, c in enumerate(avail[:4], start=1):
                    lines.append(f"{idx}. {c['name']} — {', '.join(c['reasons'])}")
                msg = "\n".join(lines)
        elif act == "absence_plan":
            d_str = str(p.get("date") or date.today().isoformat())
            plan = school_hub.build_absence_cover_plan(str(p.get("teacher") or ""), target_date=d_str)
            periods = plan["periods"]
            if not periods:
                msg = f"{plan['absent_teacher']['name']} has no lectures scheduled on {d_str}."
            else:
                lines = [f"Cover plan for {plan['absent_teacher']['name']} ({d_str}):"]
                for item in periods:
                    sl = item["slot"]
                    rec = item["recommended"]
                    who = f"{rec['name']} ({', '.join(rec['reasons'][:2])})" if rec else "NO FREE TEACHER"
                    lines.append(f"- {sl['start_time']}–{sl['end_time']} {sl['section_name']} {sl['subject']} -> {who}")
                msg = "\n".join(lines)
        elif act == "assign_proxy":
            slot_id = str(p.get("slot_id") or "")
            sec_q = str(p.get("section") or p.get("class_name") or "")
            subj_q = str(p.get("subject") or "")
            d_str = str(p.get("date") or date.today().isoformat())
            if not slot_id:
                d_obj = date.fromisoformat(d_str)
                for sl in school_hub.list_slots(day=d_obj.weekday(), target_date=d_str):
                    if (not sec_q or sl["section_name"].lower() == school_hub._normalize_section_name(sec_q).lower()) \
                       and (not subj_q or sl["subject"].lower() == subj_q.lower()):
                        slot_id = sl["slot_id"]
                        break
            if not slot_id:
                return "Could not find a matching timetable slot for proxy assignment."
            px = school_hub.assign_proxy(
                slot_id,
                substitute_teacher=str(p.get("teacher") or p.get("substitute") or ""),
                proxy_date=d_str,
                reason=str(p.get("reason") or ""),
            )
            brief = school_hub.build_walk_in_brief(slot_id, target_date=d_str)
            sent_note = ""
            if px.get("substitute_chat_id"):
                ok, detail = send_text(
                    brief["text"], event="school_hub_proxy",
                    chat_id=px["substitute_chat_id"], reply_markup=brief["reply_markup"], timeout=10,
                )
                if ok:
                    school_hub.mark_proxy_notified(px["proxy_id"])
                    sent_note = " Telegram brief sent to substitute."
                else:
                    sent_note = f" (Telegram failed: {detail})"
            msg = f"Proxy assigned: {px['substitute_teacher_name']} covers {brief['section_name']} · {brief['subject']} on {d_str}.{sent_note}"
        elif act == "search_library":
            from core import textbook_library
            q = str(p.get("topic") or p.get("query") or "")
            hits = textbook_library.search_library(
                q,
                grade=str(p.get("grade") or ""),
                subject=str(p.get("subject") or ""),
                limit=3,
            )
            if not hits:
                msg = f"No matching textbook sections found for '{q}'."
            else:
                msg = "\n\n".join(
                    f"[{h['board']} {h['grade']} {h['subject']} — {h['chapter']} / {h['heading']}]\n{h['snippet']}"
                    for h in hits
                )
        elif act == "sync_excel":
            from core.timetable_excel import sync_timetable_folder
            res = sync_timetable_folder()
            n_files = len(res.get("files_synced") or [])
            errs = res.get("errors") or []
            msg = f"Synced {n_files} Excel timetable file(s) from {res['folder']}."
            if errs:
                msg += " Errors: " + "; ".join(errs[:3])
        elif act == "create_template":
            from core.timetable_excel import ensure_import_folder_assets
            assets = ensure_import_folder_assets()
            msg = f"Official timetable template ready at {assets['template']}."
        elif act == "prepare_board":
            sec_q = str(p.get("section") or p.get("class_name") or "")
            subj_q = str(p.get("subject") or "")
            slot_id = str(p.get("slot_id") or "")
            if not slot_id:
                for sl in school_hub.list_slots(day=date.today().weekday()):
                    if (not sec_q or sl["section_name"].lower() == school_hub._normalize_section_name(sec_q).lower()) \
                       and (not subj_q or sl["subject"].lower() == subj_q.lower()):
                        slot_id = sl["slot_id"]
                        break
            if slot_id:
                brief = school_hub.build_walk_in_brief(slot_id)
            else:
                latest = school_hub.get_latest_progress(sec_q, subj_q)
                nxt = (latest["next_topic"] if latest and latest.get("next_topic")
                       else school_hub.suggest_next_topic(sec_q, subj_q, current_topic=latest["last_topic"] if latest else ""))
                brief = {
                    "section_name": sec_q,
                    "subject": subj_q,
                    "grade": school_hub._extract_grade(sec_q),
                    "next_topic": nxt or subj_q,
                    "last_topic": latest["last_topic"] if latest else "",
                    "hw_summary": latest["hw_summary"] if latest else "",
                    "weak_point": latest["weak_point"] if latest else "",
                }
            if player is not None and hasattr(player, "board_command"):
                player.board_command("prepare_lecture", brief)
            msg = f"Smart Blackboard ready for {brief['section_name']} · {brief['subject']} — {brief.get('next_topic') or 'New Lesson'}."
        else:
            msg = f"Unknown school_hub action '{act}'."
    except Exception as exc:
        msg = f"School Hub error: {exc}"
    _log(msg, player)
    return msg


TOOL = {
    "name": "school_hub",
    "description": (
        "Multi-teacher School Timetable, Syllabus & Lecture Continuity Hub. "
        "Use when the teacher asks what lecture is next, where a class stopped, "
        "to log the last topic taught (e.g. '10-A Maths stopped at Nature of Roots, HW Q1-Q3'), "
        "to check pacing across sections (10-A vs 10-B), assign a proxy/substitute teacher "
        "with automatic Telegram brief handoff, register teachers, or prepare the Smart Blackboard "
        "for the upcoming lecture."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "enum": [
                    "today",
                    "add_teacher",
                    "add_slot",
                    "log",
                    "next_topic",
                    "pacing",
                    "assign_proxy",
                    "find_substitutes",
                    "absence_plan",
                    "prepare_board",
                    "search_library",
                    "sync_excel",
                    "create_template",
                ],
                "description": "School Hub action.",
            },
            "section": {"type": "STRING", "description": "Class/section name, e.g. '10-A'"},
            "grade": {"type": "STRING", "description": "Grade level, e.g. 'Grade 10'"},
            "subject": {"type": "STRING", "description": "Subject name, e.g. 'Maths'"},
            "teacher": {"type": "STRING", "description": "Teacher or substitute name"},
            "chat_id": {"type": "STRING", "description": "Private Telegram chat ID for teacher DM alerts"},
            "days": {"type": "STRING", "description": "Days e.g. 'Mon,Wed,Fri' or 'mon-fri'"},
            "start_time": {"type": "STRING", "description": "HH:MM 24h start time"},
            "end_time": {"type": "STRING", "description": "Optional HH:MM 24h end time"},
            "room": {"type": "STRING", "description": "Room number"},
            "topic": {"type": "STRING", "description": "Last taught topic"},
            "status": {"type": "STRING", "enum": ["done", "partial", "skipped"], "description": "Topic status"},
            "homework": {"type": "STRING", "description": "Homework summary"},
            "reason": {"type": "STRING", "description": "Proxy reason"},
            "date": {"type": "STRING", "description": "Optional YYYY-MM-DD date"},
            "slot_id": {"type": "STRING", "description": "Optional explicit slot_id"},
        },
        "required": [],
    },
    "handler": school_hub_tool,
}
