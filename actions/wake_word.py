"""View or change the custom wake phrase."""
from __future__ import annotations


def _log(msg: str, player=None) -> None:
    try:
        print(f"[wake_word] {msg}")
    except Exception:
        pass
    if player is not None:
        try:
            player.write_log(f"Veridic 1.0: {msg}")
        except Exception:
            pass


def wake_word_tool(parameters: dict | None = None, player=None, **_kwargs) -> str:
    from core.wake_word import get_phrase, set_phrase

    p = dict(parameters or {})
    action = str(p.get("action") or "get").strip().lower()
    try:
        if action in ("set", "change"):
            phrase = set_phrase(p.get("phrase", ""))
            msg = (f"Wake phrase saved: '{phrase}'. Restart the app or toggle WAKE WORD "
                   "to use the new phrase.")
        else:
            msg = f"Current wake phrase: '{get_phrase()}'."
    except Exception as exc:
        msg = f"Wake word error: {exc}"
    _log(msg, player)
    return msg


TOOL = {
    "name": "wake_word",
    "description": (
        "Show or change the custom wake phrase. Use when the user says 'change wake word', "
        "'set wake word to Hey Veridic', or 'what is my wake word'. "
        "action 'get' shows it; 'set' needs phrase (for example 'hey veridic')."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["get", "set"], "description": "get or set"},
            "phrase": {"type": "STRING", "description": "New wake phrase, e.g. hey veridic"},
        },
        "required": [],
    },
    "handler": wake_word_tool,
}
