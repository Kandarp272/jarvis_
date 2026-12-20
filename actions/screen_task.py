"""screen_task — operate desktop apps step by step on Windows.

Thin auto-discovered action wrapper around ``core.screen_agent``. Heavy modules
stay lazy-imported inside the worker thread so startup discovery stays fast.
"""
from __future__ import annotations

import sys


def screen_task(parameters: dict, player=None, session_memory=None) -> str:
    from core import inputlock, outcome
    from core.screen_agent import runner

    params = dict(parameters or {})
    action = str(params.get("action") or "start").strip().lower()
    mgr = runner.manager()

    if action == "status":
        rec = mgr.get(params.get("task_id"))
        if not rec:
            return outcome.failed("screen_task", "No screen task found.")
        st = rec.get("screen_status") or rec.get("status")
        msg = rec.get("result") or rec.get("error") or (rec.get("events") or [{}])[-1].get("text", "")
        return outcome.done(
            "screen_task",
            task_id=rec["id"],
            task_status=st,
            steps=rec["used"]["steps"],
            detail=msg,
        )

    if action == "stop":
        stopped = mgr.stop(params.get("task_id"))
        if stopped:
            return outcome.done("screen_task", stopped=True)
        return outcome.failed("screen_task", "No active screen task to stop.")

    if action != "start":
        return outcome.failed("screen_task", f"Unknown action {action!r}. Use start, status, or stop.")

    if sys.platform != "win32":
        return outcome.failed(
            "screen_task",
            f"Screen agent requires Windows UI Automation; {sys.platform} does not permit this backend.",
        )

    if inputlock.held():
        return outcome.failed(
            "screen_task",
            "Input lock (Face Lock) is active; screen actions are refused.",
        )

    goal = str(params.get("goal") or "").strip()
    if not goal:
        return outcome.failed("screen_task", "start requires a goal describing what to accomplish on screen.")

    rec = mgr.start(
        goal,
        app_hint=str(params.get("app") or "").strip(),
        max_steps=params.get("max_steps"),
        max_minutes=params.get("max_minutes"),
        player=player,
    )
    return outcome.started(
        "screen_task",
        task_id=rec["id"],
        goal=goal,
        max_steps=rec["budget"]["steps"],
        note="Runs in the background with HUD confirmation for risky steps; press Esc twice or say stop to abort.",
    )


TOOL = {
    "name": "screen_task",
    "description": (
        "Operate a desktop app step by step on Windows using accessibility controls first: "
        "open, inspect, click, type, scroll, fill forms, and report verified facts. "
        "action='start' launches a budgeted background task (goal required; optional app hint, "
        "max_steps, max_minutes) and announces progress or confirmation prompts on screen. "
        "action='status' checks a task; action='stop' stops the active screen task."
    ),
    "brief": "Operate a desktop app on screen step by step (Windows): start, status, stop.",
    "tier": "core",
    "approval": "reversible",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "enum": ["start", "status", "stop"],
                "description": "Default start.",
            },
            "goal": {
                "type": "STRING",
                "description": "For start: what to accomplish on screen in the user's words.",
            },
            "app": {
                "type": "STRING",
                "description": "Optional target app or window name hint.",
            },
            "max_steps": {"type": "INTEGER"},
            "max_minutes": {"type": "NUMBER"},
            "task_id": {"type": "STRING"},
        },
        "required": [],
    },
    "handler": screen_task,
}
