"""actions/live_teacher.py — Day-1 SI Co-Teacher Live Interactive Teaching tool.

Executes the flagship Veridic 1.0 classroom workflow end-to-end:
  - introduce          : Introduce Veridic 1.0 (SI co-teacher) to students and
                         ask the teacher what they were teaching (referencing the
                         last saved blackboard lesson when available).
  - start_lesson       : Plan a grade-adaptive multi-page interactive lesson,
                         write Section 1 step-by-step on the Smart Blackboard
                         FIRST, then fire synchronized laser-pointer cues while
                         returning the explanation + checkpoint question.
  - next_section       : Flip to a fresh blank page (preserving all prior pages),
                         write the next section, then cue the laser pointer.
  - prev_section       : Revisit the previous lesson page with laser cues ready.
  - point              : Glide the virtual glowing laser pointer directly onto
                         an exact word, equation, symbol, or coefficient on the
                         active board ('point' | 'circle' | 'underline' | 'box').
  - pause / resume     : Instant teacher authority override over laser/lesson.
  - detour             : Open a temporary Detour Canvas page for a spontaneous
                         student doubt (excluded from main PDF unless promoted).
  - promote_detour     : Keep the current Detour page inside the official PDF.
  - dismiss_detour     : Discard the Detour page and jump back to the main note.
  - spot_the_bug       : Put a worked problem with ONE deliberate mistake on a
                         fresh page for students to catch (without spoiling it).
  - send_exit_quiz     : Build a short MCQ quiz strictly from the taught board
                         pages and deliver native Telegram quiz polls.
  - finish_and_send_pdf: Compile the exact written Smart Blackboard pages into a
                         PDF synchronously (zero race condition) and send it to
                         the configured Telegram classroom group.
  - stop / status      : End or inspect the active live lesson.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from core.ambient_stage import get_ambient
from core.board_store import list_lessons
from core.exit_quiz import (
    build_spot_the_bug,
    generate_exit_quiz,
    record_quiz_sent,
    send_telegram_quiz_polls,
)
from core.live_teacher import (
    build_intro_script,
    get_controller,
    get_laser_matcher,
    plan_lesson,
)

TOOL = {
    "name": "live_teacher",
    "description": (
        "Interactive SI Co-Teacher live classroom mode on the built-in Smart Blackboard. "
        "Use action='introduce' on Day 1 or start of class to introduce Veridic 1.0 to students "
        "and ask the teacher what they were teaching. "
        "Use action='start_lesson' when the teacher names a topic (e.g. 'Quadratic Equations', "
        "grade='Grade 10') to break it into simple progressive pages, write Page 1 step by step FIRST, "
        "then point a glowing virtual laser pointer at the exact words/equations while explaining! "
        "Use action='next_section' after explaining a page to move to a FRESH page (keeping previous pages), "
        "action='point' to glide the laser pointer onto a specific symbol/term/equation right now "
        "(e.g. target='ax^2', mode='circle'), action='detour' for an off-topic student doubt, "
        "action='pause'/'resume'/'stop' for instant teacher control, "
        "action='spot_the_bug' to put a deliberate-error detective challenge on a fresh page, "
        "action='send_exit_quiz' to send native Telegram quiz polls built from the taught pages, "
        "and action='finish_and_send_pdf' to compile the exact written board pages into a PDF and send it to Telegram."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "enum": [
                    "introduce",
                    "start_lesson",
                    "next_section",
                    "prev_section",
                    "point",
                    "pause",
                    "resume",
                    "detour",
                    "promote_detour",
                    "dismiss_detour",
                    "spot_the_bug",
                    "send_exit_quiz",
                    "finish_and_send_pdf",
                    "open_lab",
                    "close_lab",
                    "ambient_on",
                    "ambient_off",
                    "approve_pending",
                    "dismiss_pending",
                    "stop",
                    "status",
                ],
                "description": "Live co-teacher action to execute.",
            },
            "topic": {
                "type": "STRING",
                "description": "Lesson topic for start_lesson (e.g. 'Quadratic Equations', 'Ohm\\'s Law').",
            },
            "grade": {
                "type": "STRING",
                "description": "Target class/grade level (e.g. 'Grade 10'). Used to adapt complexity.",
            },
            "subject": {
                "type": "STRING",
                "description": "Optional subject label (e.g. Mathematics, Physics).",
            },
            "teacher_name": {
                "type": "STRING",
                "description": "Optional respectful teacher name/title (e.g. 'Mr. Sharma', 'Ma'am').",
            },
            "context": {
                "type": "STRING",
                "description": "Optional syllabus note or student doubt text.",
            },
            "target": {
                "type": "STRING",
                "description": "Exact word, equation, coefficient, or symbol on the board for action='point'.",
            },
            "mode": {
                "type": "STRING",
                "enum": ["point", "circle", "underline", "box"],
                "description": "Laser pointer emphasis style for action='point'.",
            },
            "label": {
                "type": "STRING",
                "description": "Optional short tag shown above the pointed term (e.g. 'Coefficient a').",
            },
            "hold_ms": {
                "type": "INTEGER",
                "description": "How long to hold the laser pointer on the target in milliseconds (default 1800).",
            },
            "chat_target": {
                "type": "STRING",
                "description": "Optional Telegram chat_id override for finish_and_send_pdf.",
            },
            "send_pdf": {
                "type": "BOOLEAN",
                "description": "If false on finish_and_send_pdf, only compile and save the PDF locally.",
            },
            "send_quiz": {
                "type": "BOOLEAN",
                "description": "If true on finish_and_send_pdf, also send a Telegram exit quiz poll grounded in the taught pages.",
            },
            "num_questions": {
                "type": "INTEGER",
                "description": "Number of exit-quiz poll questions to send (default 3, max 5).",
            },
            "pending_id": {
                "type": "STRING",
                "description": "Held-back Ambient Queue item ID for approve_pending/dismiss_pending.",
            },
            "params": {
                "type": "OBJECT",
                "description": "Optional lab slider values (e.g. a, b, c for parabola or u, f for concave_mirror).",
            },
        },
        "required": ["action"],
    },
}


def _emit_status(player: Any, ctrl=None) -> None:
    if not player or not hasattr(player, "board_command"):
        return
    c = ctrl or get_controller()
    try:
        player.board_command("lesson_status", {"snapshot": c.snapshot()})
    except Exception:
        pass


def _emit_ambient(player: Any) -> None:
    if not player or not hasattr(player, "board_command"):
        return
    try:
        player.board_command("ambient_status", {"ambient": get_ambient().snapshot()})
    except Exception:
        pass


def _write_section(player: Any, topic: str, grade: str, subject: str,
                   section: dict[str, Any], *, new_page: bool, animate: bool = True,
                   speech_locked: bool = True) -> None:
    cues = list(section.get("laser_cues") or [])
    get_laser_matcher().arm(cues)
    if not player or not hasattr(player, "board_command"):
        return
    player.board_command("write", {
        "title": topic,
        "content": section.get("notes", ""),
        "subject": subject,
        "grade": grade,
        "new_page": bool(new_page),
        "show_title": False,
        "set_lesson_title": True,
        "animate": bool(animate),
        "auto_save": False,
        "laser_cues": cues,
        "speech_locked": bool(speech_locked),
    })


def _export_and_send(player: Any, topic: str, chat_target: str = "",
                     send_pdf: bool = True) -> tuple[bool, bool, str, str]:
    """Return (pdf_ok, telegram_ok, pdf_path, detail_message)."""
    if not player or not (hasattr(player, "board_command_sync") or hasattr(player, "board_command")):
        return False, False, "", "Smart Blackboard UI is not attached in this session."

    payload = {"title": topic or "Classroom Lesson", "run_ai": False}
    pdf_path = ""
    if hasattr(player, "board_command_sync"):
        res = player.board_command_sync("save", payload, timeout=20.0) or {}
        pdf_path = str(res.get("pdf_path") or "")
        if not pdf_path:
            return False, False, "", str(res.get("error") or "PDF export did not produce a file.")
    else:
        player.board_command("save", payload)
        return False, False, "", "Synchronous PDF export is unavailable on this UI shim."

    if not Path(pdf_path).is_file():
        return False, False, "", f"Exported PDF was not found at {pdf_path}."

    if not send_pdf:
        return True, False, pdf_path, f"Saved exact board PDF at {pdf_path}."

    try:
        from core.telegram_n8n import send_document
        caption = f"Veridic 1.0 — Class Board Notes PDF: {topic or Path(pdf_path).stem}"
        sent, detail = send_document(
            pdf_path,
            caption=caption,
            event="board_lesson_pdf",
            chat_id=chat_target,
            timeout=30.0,
        )
        return True, bool(sent), pdf_path, str(detail or "")
    except Exception as exc:
        return True, False, pdf_path, f"Telegram send failed: {exc}"


def execute(parameters: dict[str, Any] | None = None, player=None, **_kw) -> str:
    params = parameters or {}
    action = str(params.get("action") or "status").strip().lower()
    ctrl = get_controller()

    if action == "introduce":
        teacher_name = str(params.get("teacher_name") or "").strip()
        grade = str(params.get("grade") or "").strip()
        if not teacher_name:
            try:
                from memory.config_manager import load_config
                cfg = load_config() if callable(load_config) else {}
                teacher_name = str(cfg.get("user_name") or "").strip()
            except Exception:
                teacher_name = ""
        last_list = list_lessons(limit=1)
        last_lesson = last_list[0] if last_list else None
        script = build_intro_script(teacher_name=teacher_name, last_lesson=last_lesson, grade=grade)
        ctrl.start_intro(teacher_name=teacher_name, grade=grade)
        if player and hasattr(player, "board_command"):
            player.board_command("open", {})
            _emit_status(player, ctrl)
        return script

    if action == "start_lesson":
        topic = str(params.get("topic") or "").strip()
        grade = str(params.get("grade") or "Grade 10").strip() or "Grade 10"
        subject = str(params.get("subject") or "").strip()
        teacher_name = str(params.get("teacher_name") or "").strip()
        context = str(params.get("context") or "").strip()
        if not topic:
            return "Please tell me what topic we are teaching today."
        plan = plan_lesson(topic, grade=grade, subject=subject, context=context)
        if not plan.get("ok"):
            return str(plan.get("error") or f"Could not plan lesson for '{topic}'.")
        snap = ctrl.start_lesson(plan, teacher_name=teacher_name, auto_send_pdf=True)
        sec = ctrl.current_section() or {}
        _write_section(
            player,
            snap["topic"],
            snap["grade"],
            snap["subject"],
            sec,
            new_page=False,
            animate=True,
        )
        ctrl.mark_explaining()
        _emit_status(player, ctrl)
        return (
            f"Lesson started: {snap['topic']} ({snap['grade']}, {snap['total_sections']} pages). "
            f"Now writing Page 1 — '{sec.get('title', '')}' — on the Smart Blackboard first, "
            "then the glowing laser pointer will track each key term while you explain.\n"
            f"Explanation to speak: {sec.get('speak', '')}\n"
            f"Checkpoint question: {sec.get('checkpoint', '')}"
        )

    if action == "next_section":
        if not ctrl.has_next():
            snap = ctrl.snapshot()
            if snap.get("total_sections", 0) == 0:
                return "No live lesson is active yet. Tell me what topic we are teaching to start."
            return (
                f"We have completed all {snap['total_sections']} pages of '{snap['topic']}'. "
                "Say 'finish and send PDF' (or click Send PDF) to compile the exact board pages and send them to Telegram."
            )
        sec = ctrl.next_section()
        if not sec:
            return "Could not advance to the next section."
        snap = ctrl.snapshot()
        _write_section(
            player,
            snap["topic"],
            snap["grade"],
            snap["subject"],
            sec,
            new_page=True,
            animate=True,
        )
        ctrl.mark_explaining()
        _emit_status(player, ctrl)
        return (
            f"Opened fresh Page {snap['section_num']} of {snap['total_sections']} — '{sec.get('title', '')}' "
            "(previous pages preserved). Writing notes first, then laser cues will guide the explanation.\n"
            f"Explanation to speak: {sec.get('speak', '')}\n"
            f"Checkpoint question: {sec.get('checkpoint', '')}"
        )

    if action == "prev_section":
        sec = ctrl.prev_section()
        if not sec:
            return "Already on the first page of the lesson."
        snap = ctrl.snapshot()
        cues = list(sec.get("laser_cues") or [])
        get_laser_matcher().arm(cues)
        if player and hasattr(player, "board_command"):
            player.board_command("prev_page", {})
            if cues:
                player.board_command("laser_point", {"cues": cues, "wait_for_writing": False, "speech_locked": True})
        _emit_status(player, ctrl)
        return (
            f"Returned to Page {snap['section_num']} of {snap['total_sections']}: '{sec.get('title', '')}'.\n"
            f"Explanation to speak: {sec.get('speak', '')}"
        )

    if action == "point":
        target = str(params.get("target") or "").strip()
        if not target:
            return "Tell me which word, equation, or symbol to point at."
        mode = str(params.get("mode") or "point").strip().lower()
        label = str(params.get("label") or "").strip()
        hold_ms = int(params.get("hold_ms", 1800) or 1800)
        if player and hasattr(player, "board_command_sync"):
            res = player.board_command_sync("laser_point", {
                "target": target,
                "mode": mode,
                "label": label,
                "hold_ms": hold_ms,
            }, timeout=5.0)
            if not (res or {}).get("ok"):
                return f"I could not find '{target}' on the current board page."
        elif player and hasattr(player, "board_command"):
            player.board_command("laser_point", {
                "target": target, "mode": mode, "label": label, "hold_ms": hold_ms,
            })
        return f"Pointing the laser ({mode}) at '{target}' on the board."

    if action == "pause":
        ctrl.pause()
        if player and hasattr(player, "board_command"):
            player.board_command("laser_pause", {"paused": True})
        _emit_status(player, ctrl)
        return "Lesson and laser pointer paused. Standing by for the teacher."

    if action == "resume":
        ctrl.resume()
        if player and hasattr(player, "board_command"):
            player.board_command("laser_pause", {"paused": False})
        _emit_status(player, ctrl)
        return "Resumed the live lesson and laser pointer."

    if action == "detour":
        q = str(params.get("context") or params.get("topic") or "Student doubt").strip()
        ctrl.enter_detour(q)
        if player and hasattr(player, "board_command"):
            player.board_command("detour", {"question": q})
        _emit_status(player, ctrl)
        return (
            f"Opened a temporary Detour Canvas for: '{q}'. "
            "Main lesson pages are untouched and this page stays out of the Telegram PDF unless kept."
        )

    if action == "promote_detour":
        if player and hasattr(player, "board_command"):
            player.board_command("promote_detour", {})
        ctrl.exit_detour()
        _emit_status(player, ctrl)
        return "Kept this Detour page inside the official lesson PDF."

    if action == "dismiss_detour":
        if player and hasattr(player, "board_command"):
            player.board_command("dismiss_detour", {})
        ctrl.exit_detour()
        _emit_status(player, ctrl)
        return "Dismissed the Detour page and returned to the main lesson page."

    if action == "open_lab":
        kind = str(params.get("topic") or "parabola").strip().lower()
        if "mirror" in kind or "concave" in kind or "optics" in kind:
            kind = "concave_mirror"
        else:
            kind = "parabola"
        lab_params = params.get("params") if isinstance(params.get("params"), dict) else {}
        if player and hasattr(player, "board_command"):
            player.board_command("open_lab", {"kind": kind, "params": lab_params})
        label = "Interactive Parabola Lab (a, b, c sliders)" if kind == "parabola" else "Interactive Concave Mirror Lab (u, f sliders)"
        return f"Opened {label} on the Smart Blackboard. Drag the sliders live or click Pin to page."

    if action == "close_lab":
        if player and hasattr(player, "board_command"):
            player.board_command("close_lab", {})
        return "Closed the Interactive Lab."

    if action == "ambient_on":
        get_ambient().set_enabled(True)
        _emit_ambient(player)
        return (
            "Ambient Visual Stage Partner mode is ON. I will ignore classroom chatter, "
            "hold back possible deliberate mistakes privately on Backstage Glass, and "
            "auto-write only explicit dictated notes."
        )

    if action == "ambient_off":
        get_ambient().set_enabled(False)
        _emit_ambient(player)
        return "Ambient Visual Stage Partner mode is OFF."

    if action == "approve_pending":
        pid = str(params.get("pending_id") or "").strip()
        if not pid:
            return "Provide a pending_id to write to the board."
        item = get_ambient().approve(pid)
        _emit_ambient(player)
        if not item:
            return f"Pending item '{pid}' was not found."
        if player and hasattr(player, "board_command"):
            player.board_command("write", {
                "content": item["text"],
                "title": "",
                "show_title": False,
                "set_lesson_title": False,
                "animate": True,
                "skip_page_guard": False,
            })
        return f"Approved and wrote '{item['text']}' to the Smart Blackboard."

    if action == "dismiss_pending":
        pid = str(params.get("pending_id") or "").strip()
        ok = get_ambient().dismiss(pid) if pid else False
        _emit_ambient(player)
        return "Dismissed held-back item." if ok else "Pending item not found."

    if action == "spot_the_bug":
        snap = ctrl.snapshot()
        topic = str(params.get("topic") or snap.get("topic") or "").strip()
        grade = str(params.get("grade") or snap.get("grade") or "Grade 10").strip() or "Grade 10"
        bug = build_spot_the_bug(topic, grade=grade)
        if not bug.get("ok"):
            return str(bug.get("error") or "Could not create a Spot-the-Bug challenge.")
        cues = list(bug.get("laser_cues") or [])
        get_laser_matcher().arm(cues)
        if player and hasattr(player, "board_command"):
            player.board_command("write", {
                "title": bug["title"],
                "content": bug["notes"],
                "grade": bug["grade"],
                "new_page": True,
                "show_title": False,
                "set_lesson_title": False,
                "animate": True,
                "auto_save": False,
                "laser_cues": cues,
                "speech_locked": True,
            })
        return (
            f"Spot the Bug challenge written on a fresh Smart Blackboard page: '{bug['title']}'.\n"
            f"Explanation to speak (DO NOT reveal the answer yet!): {bug['speak']}\n"
            f"[Teacher key — hold back until students guess]: {bug['bug_description']} "
            f"Fix: {bug['fix_explanation']}"
        )

    if action == "send_exit_quiz":
        snap = ctrl.snapshot()
        topic = str(params.get("topic") or snap.get("topic") or "").strip()
        grade = str(params.get("grade") or snap.get("grade") or "Grade 10").strip() or "Grade 10"
        chat_target = str(params.get("chat_target") or "").strip()
        num_q = int(params.get("num_questions", 3) or 3)
        pages_text = str(params.get("context") or "").strip()
        if not pages_text and player and hasattr(player, "board_command_sync"):
            res = player.board_command_sync("get_text", {"include_detours": False}, timeout=5.0) or {}
            pages_text = str(res.get("text") or "").strip()
            if not topic:
                topic = str(res.get("topic") or "").strip()
            if not params.get("grade") and res.get("grade"):
                grade = str(res.get("grade")).strip()
        quiz = generate_exit_quiz(topic, pages_text=pages_text, grade=grade, num_questions=num_q)
        if not quiz.get("ok"):
            return str(quiz.get("error") or "Could not build the exit quiz.")
        questions = list(quiz.get("questions") or [])
        delivery = send_telegram_quiz_polls(questions, chat_id=chat_target)
        sent_n = int(delivery.get("sent_count") or 0)
        tot_n = int(delivery.get("total") or len(questions))
        if sent_n > 0:
            try:
                record_quiz_sent(quiz["topic"], questions, sent_n, grade=quiz["grade"])
            except Exception:
                pass
        if delivery.get("ok"):
            return f"Sent {sent_n}/{tot_n} exact-lesson exit quiz polls for '{quiz['topic']}' to Telegram."
        first_err = "; ".join((delivery.get("details") or [])[:2])
        if sent_n > 0:
            return f"Partially sent {sent_n}/{tot_n} exit quiz polls for '{quiz['topic']}'. {first_err}"
        return f"Prepared {tot_n} exit quiz questions for '{quiz['topic']}', but Telegram poll delivery failed: {first_err}"

    if action == "finish_and_send_pdf":
        get_laser_matcher().disarm()
        snap = ctrl.snapshot()
        topic = str(params.get("topic") or snap.get("topic") or "Classroom Lesson").strip()
        chat_target = str(params.get("chat_target") or "").strip()
        send_pdf = params.get("send_pdf", True) is not False
        send_quiz = bool(params.get("send_quiz", False))
        if player and hasattr(player, "board_command"):
            player.board_command("laser_stop", {})
        pdf_ok, tg_ok, pdf_path, detail = _export_and_send(player, topic, chat_target, send_pdf=send_pdf)
        if not pdf_ok:
            return f"Could not export the Smart Blackboard PDF: {detail}"
        ctrl.complete(pdf_path=pdf_path, telegram_sent=tg_ok, telegram_detail=detail)
        _emit_status(player, ctrl)
        quiz_note = ""
        if send_quiz:
            quiz_note = " " + execute(
                {
                    "action": "send_exit_quiz",
                    "topic": topic,
                    "grade": snap.get("grade") or "Grade 10",
                    "chat_target": chat_target,
                    "num_questions": params.get("num_questions", 3),
                },
                player=player,
            )
        if not send_pdf:
            return f"Compiled the exact written board pages into PDF and saved it at {pdf_path}.{quiz_note}"
        if tg_ok:
            return f"Compiled the exact written Smart Blackboard pages into '{Path(pdf_path).name}' and sent it to Telegram.{quiz_note}"
        return (
            f"Compiled the exact written Smart Blackboard pages into '{Path(pdf_path).name}' and saved it locally at {pdf_path}, "
            f"but Telegram delivery failed: {detail}{quiz_note}"
        )

    if action == "stop":
        get_laser_matcher().disarm()
        ctrl.stop()
        if player and hasattr(player, "board_command"):
            player.board_command("laser_stop", {})
        _emit_status(player, ctrl)
        return "Ended the live lesson. All written pages remain safely on the Smart Blackboard."

    snap = ctrl.snapshot()
    if snap["state"] == "idle":
        return "No live lesson is currently running."
    return (
        f"Live lesson '{snap['topic']}' ({snap['grade']}) is {snap['state']} on "
        f"Page {snap['section_num']} of {snap['total_sections']} ({snap['section_title']})."
    )


TOOL["handler"] = execute
