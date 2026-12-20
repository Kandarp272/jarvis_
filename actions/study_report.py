"""Veridic 1.0 Action: Telegram Daily Parent Study Report Card & Smart Tomorrow Planner.

Generates a comprehensive daily academic report card summarizing topics studied,
NCERT Class 10 theorem proofs mastered, doubts cleared, and mock tests taken.
Formulates a customized tomorrow study plan and dispatches it to parents/teachers
on Telegram through an n8n webhook. Also projects the report card onto the Smart
Board HUD.

Triggered on:
- "study report Telegram par bhej do"
- "aaj ka report card parents ko bhejo"
- "send daily study report to parents"
- "study plan dikhao"
- "aaj maine kitna padha"
- "show today's study progress"
"""
from __future__ import annotations

from core.study_tracker import (
    generate_daily_report_card,
    format_telegram_report_message,
    send_telegram_study_report,
)


def _log(msg: str, player=None) -> None:
    try:
        print(f"[StudyReport] {msg}")
    except UnicodeEncodeError:
        print(("[StudyReport] " + msg).encode("ascii", "replace").decode("ascii"))
    if player:
        try:
            player.write_log(f"VERIDIC: {msg}")
        except Exception:
            pass


def study_report(parameters: dict, player=None) -> str:
    """Generates and dispatches daily study report card & tomorrow's planner."""
    raw_action = str(parameters.get("action", "send") or "send").strip().lower()
    target_chat = str(
        parameters.get("chat_id")
        or parameters.get("telegram_chat_id")
        or parameters.get("target_chat_id")
        or ""
    ).strip()
    custom_notes = str(parameters.get("notes", "") or "").strip()

    # 1. Action: Show Tomorrow's Study Plan Only
    if raw_action in ("plan", "tomorrow", "planner"):
        report = generate_daily_report_card()
        plan_items = report.get("tomorrow_plan", [])
        plan_text = "\n".join([f"• {p}" for p in plan_items])

        hud_content = (
            f"# 🗓️ NCERT CLASS 10 | TOMORROW'S SMART STUDY PLAN\n\n"
            f"**Student:** {report['student_name']} | **Date:** {report['date']}\n\n"
            f"### 🎯 High-Yield NCERT Goals for Tomorrow:\n{plan_text}\n\n"
            f"**💡 Teacher's Guidance:** Follow this focused sequence to master upcoming board exam questions."
        )

        if player and hasattr(player, "show_content"):
            player.show_content("TOMORROW'S STUDY PLAN", hud_content)

        return (
            f"Sir, kal ka study plan Smart Board par display kar diya hai. "
            f"Tomorrow's focus: {plan_items[0] if plan_items else 'NCERT Maths practice'}, "
            f"total 45 minutes focused session."
        )

    # 2. Action: Show Today's Progress on Screen Only
    if raw_action in ("show", "view", "display"):
        report = generate_daily_report_card()
        card_text = format_telegram_report_message(report)

        if player and hasattr(player, "show_content"):
            player.show_content(f"STUDY REPORT CARD — {report['date']}", card_text)

        return (
            f"Sir, aaj ka study report card screen par display kar diya hai. "
            f"Aapne total {report['total_duration_str']} padhai ki hai aur Grade {report['grade']} achieve kiya hai."
        )

    # 3. Action: Send to Telegram & Display on HUD (Default)
    success, msg_card = send_telegram_study_report(
        target_chat_id=target_chat,
        custom_notes=custom_notes,
    )

    report = generate_daily_report_card()

    # Display on HUD Smart Board
    if player and hasattr(player, "show_content"):
        disp_title = f"DAILY STUDY REPORT CARD — {report['date']}"
        player.show_content(disp_title, msg_card)

    _log(f"Study report dispatched to Telegram (Status: {success}).", player)

    # Voice response
    if success:
        return (
            f"Sir, aaj ka comprehensive Study Report Card aur kal ka study plan Telegram par "
            f"bhej diya hai! Total study time: {report['total_duration_str']}, Grade: {report['grade']}. "
            f"Smart Board par bhi full report card display kar diya hai."
        )
    return (
        f"Sir, aaj ka Daily Study Report Card compile ho gaya hai aur Smart Board par display kar diya hai! "
        f"Aapne {report['total_duration_str']} focus kiya aur Grade {report['grade']} secure kiya hai. "
        f"Telegram delivery nahi hui — n8n webhook URL aur Telegram chat ID configure karein."
    )


TOOL = {
    "name": "study_report",
    "description": (
        "Generate and send today's daily academic study report card and tomorrow's personalized "
        "study plan to parents/teachers on Telegram through n8n, and display it on the Smart Board HUD. "
        "Summarizes CBSE Class 10 topics studied, NCERT theorem proofs mastered, doubts cleared, and test scores. "
        "Triggered when the user says 'study report Telegram par bhej do', 'aaj ka report card parents ko bhejo', "
        "'send daily study report to parents', 'study plan dikhao', 'aaj maine kitna padha', "
        "'show today's study progress', 'kal ka study plan kya hai'."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "Action: 'send' (compile and send to Telegram + HUD), 'show' (display on HUD only), 'plan' (show tomorrow's study plan only).",
                "enum": ["send", "show", "plan"],
            },
            "chat_id": {
                "type": "STRING",
                "description": "Optional Telegram chat ID of parent/teacher group (defaults to configured Telegram chat ID).",
            },
            "notes": {
                "type": "STRING",
                "description": "Optional custom note or message to include for the parent in the report card.",
            },
        },
    },
    "handler": study_report,
}
