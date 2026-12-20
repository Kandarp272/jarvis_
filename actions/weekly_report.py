"""Show or send the weekly attendance and study report."""
from __future__ import annotations


def _log(msg: str, player=None) -> None:
    try:
        print(f"[weekly_report] {msg}")
    except Exception:
        pass
    if player is not None:
        try:
            player.write_log(f"Veridic 1.0: {msg}")
        except Exception:
            pass


def weekly_report_tool(parameters: dict | None = None, player=None, **_kwargs) -> str:
    from core.reporting import format_weekly_report, send_weekly_report

    p = dict(parameters or {})
    action = str(p.get("action") or "show").strip().lower()
    try:
        if action in ("send", "telegram", "email"):
            ok, result = send_weekly_report(
                chat_id=str(p.get("chat_id") or "").strip()
            )
            if ok:
                return "Weekly report sent to Telegram."
            return f"Could not send weekly report: {result}"
        return format_weekly_report()
    except Exception as exc:
        msg = f"Weekly report error: {exc}"
        _log(msg, player)
        return msg


TOOL = {
    "name": "weekly_report",
    "description": (
        "Build or send the weekly attendance and study report. Use when the user "
        "asks 'weekly report', 'send weekly report to parents', or 'how was this week'. "
        "action 'show' returns the report; 'send' sends it to Telegram."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["show", "send"],
                       "description": "show or send to Telegram"},
            "chat_id": {"type": "STRING", "description": "Optional Telegram chat ID"},
        },
        "required": [],
    },
    "handler": weekly_report_tool,
}
