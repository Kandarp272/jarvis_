"""Create, list, restore, or send Veridic 1.0 data backups."""
from __future__ import annotations


def _log(msg: str, player=None) -> None:
    try:
        print(f"[backup] {msg}")
    except Exception:
        pass
    if player is not None:
        try:
            player.write_log(f"Veridic 1.0: {msg}")
        except Exception:
            pass


def backup_tool(parameters: dict | None = None, player=None, **_kwargs) -> str:
    from core.backup import create_backup, list_backups, restore_backup
    from core.telegram_n8n import send_document

    p = dict(parameters or {})
    action = str(p.get("action") or "create").strip().lower()
    path_arg = str(p.get("path") or "").strip()
    try:
        if action in ("create", "backup", "save"):
            path = create_backup()
            msg = f"Backup saved: {path.name} ({path.stat().st_size // 1024} KB)."
        elif action == "list":
            backups = list_backups()
            if not backups:
                msg = "No backups yet."
            else:
                lines = ["Backups:"]
                for b in backups[:10]:
                    lines.append(f"- {b.name} ({b.stat().st_size // 1024} KB)")
                msg = "\n".join(lines)
        elif action == "restore":
            result = restore_backup(path_arg or None)
            msg = (f"Restored {result['restored_files']} files from {result['zip']}. "
                   f"Safety backup: {result['safety_backup'] or 'none'}.")
        elif action in ("send_telegram", "send", "telegram"):
            path = create_backup()
            ok, detail = send_document(path, caption="Veridic 1.0 backup",
                                       event="backup", timeout=60)
            msg = (f"Backup created and sent to Telegram: {path.name}." if ok
                   else f"Backup saved as {path.name}, but Telegram send failed: {detail}")
        else:
            msg = f"Unknown backup action '{action}'. Use create, list, restore, or send_telegram."
    except Exception as exc:
        msg = f"Backup error: {exc}"
    _log(msg, player)
    return msg


TOOL = {
    "name": "backup",
    "description": (
        "Back up or restore Veridic 1.0 local data (students, attendance, study log, "
        "routines, notes, settings in memory/). Use when the user says 'backup my data', "
        "'restore my backup', 'send backup to Telegram', or 'list backups'. "
        "Actions: create, list, restore (latest backup unless path is given), send_telegram."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["create", "list", "restore", "send_telegram"],
                       "description": "Backup action"},
            "path": {"type": "STRING", "description": "Backup zip path for restore (optional)"},
        },
        "required": [],
    },
    "handler": backup_tool,
}
