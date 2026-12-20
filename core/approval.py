"""
core/approval.py — how risky a tool call is, and whether a human must say yes.

THE TIERS
    read          observes only; nothing changes anywhere.
    reversible    changes something, and the change can be undone
                  (core/undo.py, trash, closing what was opened).
    irreversible  cannot reliably be taken back: shutting the machine down,
                  sending a message to another person.

A tool (an action's TOOL dict or a plugin's PLUGIN dict) may declare its tier
under the "approval" key. That key is project metadata like "tier"/"brief":
main.py strips it before declarations reach any vendor API. It is NOT the
budget "tier" (core/extra) — the two words are unrelated and both exist.

DEFAULTS
    Tools that do not declare a tier get the per-tool default in
    TOOL_DEFAULTS, and anything unknown defaults to "reversible" — never
    silently "read". Defaults are tool-level classification only: a mixed
    tool (computer_settings, file_controller) stays "reversible" here while
    its handler gates its own irreversible sub-actions through
    core/confirm.py. Per-action escalation is the handler's job.

WHO CAN APPROVE
    Nobody approves by origin. An irreversible decision is always "confirm"
    on screen (core/confirm.py), whatever produced the call — voice, the
    dashboard, a web page, a file, an MCP server, call audio. Content from
    those untrusted sources can never self-approve, and there is no
    "confirmed=yes" parameter a model could fill in: the token is issued by
    the interface, per core/confirm.py.

Pure stdlib: no Qt, no I/O, no config reads — safe to import anywhere,
including worker threads and offline tests.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

READ = "read"
REVERSIBLE = "reversible"
IRREVERSIBLE = "irreversible"

TIERS = (READ, REVERSIBLE, IRREVERSIBLE)

# Unknown tools are assumed to change something. Assuming "read" for a tool
# nobody classified is how a delete ends up ungated.
DEFAULT_TIER = REVERSIBLE

# Tool-level starting classification for the built-in tools. Only the clear
# cases are pinned here; everything else falls back to DEFAULT_TIER and may
# declare its own tier in its TOOL/PLUGIN dict.
TOOL_DEFAULTS = {
    # Observations only.
    "system_status": READ,
    "recall_memory": READ,
    "screen_process": READ,
    "weather_report": READ,
    "web_search": READ,
    # flight_finder and file_processor are deliberately absent: both are
    # mixed/state-changing (browser + report file + Notepad; running .py
    # subprocesses + writing outputs), so they take the safe reversible
    # default until a handler can raise their tier per-action.
    # Cannot reliably be taken back.
    "shutdown_jarvis": IRREVERSIBLE,
    "send_message": IRREVERSIBLE,
    # Mixed/undoable tools: handlers gate their own irreversible
    # sub-actions (computer_settings restart/shutdown, window
    # close-others) or undo what they changed (file_controller trashes
    # and pushes undo), so the tool-level default stays reversible.
    "computer_settings": REVERSIBLE,
    "file_controller": REVERSIBLE,
}

# Known Phase 1 gaps, recorded so Phase 2 enforcement has an explicit
# worklist instead of inheriting blind spots. Each entry is a handler (or
# handler sub-action) whose effective tier is irreversible/mixed but which
# does NOT yet pass through core/confirm.py; Phase 2 must gate each one or
# formally exclude it with a recorded reason:
#   send_message                    tool tier irreversible; handler sends
#                                   with no confirm gate.
#   shutdown_jarvis                 tool tier irreversible; inline handler
#                                   acts on the model's word alone.
#   file_processor:run/execute      runs arbitrary .py via subprocess and
#                                   writes converted outputs; no gate.
#   file_controller:write_file      overwriting a large/binary existing
#                                   file is reported by the handler itself
#                                   as not undoable; no gate. (delete is
#                                   trash + undo, hence reversible.)
KNOWN_UNGATED = (
    "send_message",
    "shutdown_jarvis",
    "file_processor:run/execute",
    "file_controller:write_file",
)


def normalize_tier(value) -> Optional[str]:
    """"read"/"reversible"/"irreversible" from a declared value, or None.

    Anything else is "did not say" rather than an error: a typo should fall
    back to the default classification, not stop a working tool loading
    (the same philosophy as the loaders' _opt_tier for budget tiers).
    """
    text = str(value or "").strip().lower()
    return text if text in TIERS else None


def tier_for(name: str, declared=None) -> str:
    """Effective tier for a tool: declared > per-tool default > DEFAULT_TIER."""
    declared_tier = normalize_tier(declared)
    if declared_tier is not None:
        return declared_tier
    return TOOL_DEFAULTS.get(str(name or ""), DEFAULT_TIER)


def requires_confirmation(tier) -> bool:
    """True iff this (declared or effective) tier must be confirmed on screen."""
    return normalize_tier(tier) == IRREVERSIBLE


@dataclass(frozen=True)
class Decision:
    tool: str
    tier: str
    action: str          # "allow" | "confirm"
    origin: str = "user_voice"
    reason: str = ""


def evaluate(name: str, declared=None, origin: str = "user_voice") -> Decision:
    """Classify one tool call before dispatch.

    Irreversible is always "confirm", regardless of origin: untrusted
    content (web pages, files, MCP servers, phone/call audio, other
    plugins) can never talk the assistant into skipping the gate, and a
    trusted origin does not skip it either — the human presses the button.
    """
    tier = tier_for(name, declared)
    org = str(origin or "").strip() or "user_voice"
    if tier == IRREVERSIBLE:
        return Decision(
            tool=str(name or ""), tier=tier, action="confirm", origin=org,
            reason=("irreversible actions require on-screen confirmation; "
                    "no origin can self-approve"),
        )
    return Decision(
        tool=str(name or ""), tier=tier, action="allow", origin=org,
        reason=f"{tier} tier does not require confirmation",
    )
