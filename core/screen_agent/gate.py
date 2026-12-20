"""Pure, fail-closed safety gate, budgets, repeat guard, and status mapping.

Zero OS or GUI imports: safe to unit test offline on any platform.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import os
import re
import time
import unicodedata
from typing import Callable, Literal, Optional

from core import outcome
from core.screen_agent.grammar import (
    PROXIMITY_PX,
    AskCmd,
    ClickCmd,
    Command,
    DoneCmd,
    FailCmd,
    FocusCmd,
    GrammarError,
    OpenCmd,
    PressCmd,
    ScrollCmd,
    TypeCmd,
    WaitCmd,
    format_command,
    validate_target,
)

Verdict = Literal["safe", "confirm", "refuse"]

_TOKEN_RE = re.compile(r"[\w\u0900-\u097F]+", re.UNICODE)

# Executable stems representing terminals/shells (lowercase, without .exe).
_TERMINAL_EXES = frozenset(
    (
        "cmd",
        "powershell",
        "pwsh",
        "wt",
        "windowsterminal",
        "conhost",
        "bash",
        "sh",
        "zsh",
        "wsl",
        "git-bash",
        "mintty",
        "alacritty",
        "wezterm",
        "wezterm-gui",
        "kitty",
        "hyper",
        "terminal",
        "run",
    )
)
_TERMINAL_APP_TOKENS = frozenset(
    (
        "cmd",
        "command prompt",
        "powershell",
        "pwsh",
        "terminal",
        "windows terminal",
        "bash",
        "wsl",
        "git bash",
        "shell",
    )
)

# Copy/selection chords that would read a focused password field.
_PASSWORD_READ_CHORDS = frozenset(("ctrl+c", "ctrl+x", "ctrl+insert", "ctrl+a", "ctrl+shift+c"))

# Quit/close chords.
_CLOSE_CHORDS = frozenset(("alt+f4", "ctrl+q", "ctrl+w", "ctrl+shift+w"))

# Run/exec chords.
_EXEC_CHORDS = frozenset(("win+r", "win+x"))

# Deterministic multilingual token tables for confirm-gated actions.
# Note: these live in Python safety code only — never hardcoded into LLM prompts.
_CONFIRM_RULES: tuple[tuple[str, frozenset[str]], ...] = (
    (
        "delete",
        frozenset(
            (
                "delete",
                "erase",
                "wipe",
                "destroy",
                "trash",
                "purge",
                "format",
                "remove",
                "drop",
                "हटाएं",
                "हटाएँ",
                "मिटाएं",
                "डिलीट",
            )
        ),
    ),
    (
        "purchase_payment",
        frozenset(
            (
                "pay",
                "payment",
                "purchase",
                "buy",
                "checkout",
                "subscribe",
                "transfer",
                "refund",
                "billing",
                "charge",
                "donate",
                "भुगतान",
                "खरीदें",
            )
        ),
    ),
    (
        "install_uninstall",
        frozenset(
            (
                "install",
                "uninstall",
                "reinstall",
                "setup",
                "instalar",
                "इंस्टॉल",
            )
        ),
    ),
    (
        "overwrite_files",
        frozenset(
            (
                "overwrite",
                "replace",
                "overwritten",
                "ओवरराइट",
            )
        ),
    ),
    (
        "security_settings",
        frozenset(
            (
                "security",
                "firewall",
                "defender",
                "antivirus",
                "privacy",
                "permission",
                "permissions",
                "uac",
                "certificate",
                "bitlocker",
                "encryption",
                "2fa",
                "mfa",
                "authenticator",
                "सुरक्षा",
            )
        ),
    ),
    (
        "send_submit",
        frozenset(
            (
                "send",
                "submit",
                "post",
                "publish",
                "broadcast",
                "reply",
                "forward",
                "resend",
                "भेजें",
                "सबमिट",
            )
        ),
    ),
)

_CREDENTIAL_TOKENS = frozenset(
    (
        "password",
        "passcode",
        "passphrase",
        "passwd",
        "pin",
        "otp",
        "cvv",
        "cvc",
        "secret",
        "apikey",
        "token",
        "credential",
        "credentials",
        "पासवर्ड",
    )
)

_CLOSE_TOKENS = frozenset(("close", "quit", "exit", "discard", "बंद"))

_UNSAVED_HINTS = ("unsaved", "not saved", "modified", "uncommitted", "save changes")

_OWN_NAME_TOKENS = frozenset(("jarvis", "marklviii", "mark58"))


@dataclass(frozen=True)
class ElementSnap:
    eid: int
    role: str = ""
    name: str = ""
    value: str = ""
    left: int = 0
    top: int = 0
    width: int = 0
    height: int = 0
    enabled: bool = True
    focused: bool = False
    scrollable: bool = False
    protected: bool = False
    patterns: tuple[str, ...] = ()
    depth: int = 0
    checked: Optional[bool] = None
    selected: Optional[bool] = None


@dataclass(frozen=True)
class ObservationSnap:
    app_name: str = ""
    window_title: str = ""
    pid: int = 0
    hwnd: int = 0
    executable: str = ""
    elements: tuple[ElementSnap, ...] = ()
    is_own_window: bool = False
    is_elevated: bool = False
    is_dialog: bool = False
    is_degraded: bool = False
    has_unsaved_hint: bool = False
    digest: str = ""


@dataclass(frozen=True)
class GateContext:
    platform: str = "win32"
    input_locked: bool = False
    own_pids: frozenset[int] = frozenset()
    own_exes: frozenset[str] = frozenset()
    drive_mode: bool = False
    whole_screen: bool = False


@dataclass(frozen=True)
class GateDecision:
    verdict: Verdict
    category: str
    reason: str
    redact_log: bool = False
    skip_undo: bool = False


def _fold(text: str) -> str:
    norm = unicodedata.normalize("NFKC", text or "").casefold()
    return " ".join(norm.split())


def _tokens(text: str) -> set[str]:
    return set(_TOKEN_RE.findall(_fold(text)))


def _exe_stem(executable: str) -> str:
    if not executable:
        return ""
    base = os.path.basename(executable.replace("\\", "/")).casefold()
    if base.endswith(".exe"):
        base = base[:-4]
    return base


def _exe_name(executable: str) -> str:
    if not executable:
        return ""
    return os.path.basename(executable.replace("\\", "/")).casefold()


def can_read_value(el: ElementSnap) -> bool:
    """Return False for password / protected fields — values must never be read."""
    if el.protected:
        return False
    role_f = _fold(el.role)
    if "password" in role_f:
        return False
    return True


def sanitize_element(el: ElementSnap) -> ElementSnap:
    """Guarantee protected element values are stripped before storage/logging."""
    if not can_read_value(el):
        return replace(el, value="", protected=True)
    return el


def _is_credential_field(el: ElementSnap) -> bool:
    if el.protected:
        return True
    if "password" in _fold(el.role):
        return True
    toks = _tokens(el.name)
    if toks & _CREDENTIAL_TOKENS:
        return True
    folded = _fold(el.name)
    return "api key" in folded or "access key" in folded


def _is_terminal_obs(obs: ObservationSnap) -> bool:
    stem = _exe_stem(obs.executable)
    if stem in _TERMINAL_EXES:
        return True
    app_f = _fold(obs.app_name)
    return app_f in _TERMINAL_APP_TOKENS


def _has_unsaved_work(obs: ObservationSnap) -> bool:
    if obs.has_unsaved_hint:
        return True
    title = (obs.window_title or "").strip()
    if title.startswith("*") or title.endswith("*") or title.startswith("•"):
        return True
    folded = _fold(title)
    if any(hint in folded for hint in _UNSAVED_HINTS):
        return True
    return False


def _is_own_target(obs: ObservationSnap, ctx: GateContext) -> bool:
    if obs.is_own_window:
        return True
    if obs.pid and obs.pid in ctx.own_pids:
        return True
    exe_full = _exe_name(obs.executable)
    exe_stem = _exe_stem(obs.executable)
    own_lower = {e.casefold() for e in ctx.own_exes}
    if exe_full and exe_full in own_lower:
        return True
    if exe_stem and (exe_stem in own_lower or f"{exe_stem}.exe" in own_lower):
        return True
    return False


def _match_confirm_category(text: str) -> Optional[str]:
    toks = _tokens(text)
    if not toks:
        return None
    for category, words in _CONFIRM_RULES:
        if toks & words:
            return category
    return None


def classify(
    cmd: Command,
    obs: Optional[ObservationSnap],
    ctx: GateContext,
    *,
    proximity_px: int = PROXIMITY_PX,
) -> GateDecision:
    """Classify one parsed command as ``safe``, ``confirm``, or ``refuse``.

    Fails closed: missing context, unknown elements, unbounded coordinates,
    protected-field reads, own windows, and Face Lock all return ``refuse``.
    """
    # 1. Control-flow / non-acting reporting commands.
    if isinstance(cmd, (AskCmd, DoneCmd, FailCmd)):
        return GateDecision("safe", "control", "Non-acting control command.")

    # 2. Hard platform & Face Lock gates for any acting or waiting step.
    if ctx.platform != "win32":
        return GateDecision(
            "refuse",
            "unsupported_platform",
            f"Screen agent input is not supported on platform {ctx.platform!r}.",
        )
    if ctx.input_locked:
        return GateDecision(
            "refuse",
            "locked",
            "Input lock (Face Lock) is active; screen actions are refused.",
        )

    if isinstance(cmd, WaitCmd):
        return GateDecision("safe", "wait", "Bounded wait step.")

    # 3. App-launch command (checked against self + terminal/installer risks).
    if isinstance(cmd, OpenCmd):
        app_f = _fold(cmd.app)
        app_compact = app_f.replace(" ", "").replace("-", "")
        app_stem = _exe_stem(cmd.app)
        own_lower = {e.casefold() for e in ctx.own_exes}
        if (
            app_compact in _OWN_NAME_TOKENS
            or app_stem in own_lower
            or f"{app_stem}.exe" in own_lower
            or app_f in own_lower
        ):
            return GateDecision("refuse", "own_window", "Refusing to target assistant's own app.")
        if app_f in _TERMINAL_APP_TOKENS or app_stem in _TERMINAL_EXES:
            return GateDecision(
                "confirm",
                "terminal_exec",
                f"Opening terminal or command shell {cmd.app!r} requires confirmation.",
            )
        cat = _match_confirm_category(cmd.app)
        if cat in ("install_uninstall", "security_settings"):
            return GateDecision("confirm", cat, f"Opening {cmd.app!r} touches {cat}.")
        return GateDecision("safe", "open", f"Open app {cmd.app!r}.")

    # 4. All remaining commands require a valid, non-self, non-elevated observation.
    if obs is None:
        return GateDecision("refuse", "no_observation", "No target observation available.")
    if _is_own_target(obs, ctx):
        return GateDecision("refuse", "own_window", "Refusing to act on assistant's own window.")
    if obs.is_elevated:
        return GateDecision(
            "refuse",
            "elevated_target",
            "Target window runs elevated above the assistant; refusing input.",
        )

    # 5. Key presses (global to the target window).
    if isinstance(cmd, PressCmd):
        focused = next((el for el in obs.elements if el.focused), None)
        if focused is not None and not can_read_value(focused):
            if cmd.key in _PASSWORD_READ_CHORDS:
                return GateDecision(
                    "refuse",
                    "password_read",
                    "Refusing to copy or select from a password field.",
                )
            if cmd.key == "enter":
                return GateDecision(
                    "confirm",
                    "send_submit",
                    "Pressing Enter while a password field is focused may submit credentials.",
                    redact_log=True,
                    skip_undo=True,
                )
        if cmd.key in _EXEC_CHORDS:
            return GateDecision(
                "confirm",
                "terminal_exec",
                f"Shortcut {cmd.key} opens a system run/command menu.",
            )
        if cmd.key in _CLOSE_CHORDS and _has_unsaved_work(obs):
            return GateDecision(
                "confirm",
                "quit_unsaved",
                f"Closing {obs.window_title!r} while unsaved work may exist requires confirmation.",
            )
        if _is_terminal_obs(obs) and cmd.key in ("enter", "ctrl+v", "shift+insert"):
            return GateDecision(
                "confirm",
                "terminal_exec",
                "Submitting input in a terminal window requires confirmation.",
            )
        if cmd.key == "enter" and focused is not None:
            cat = _match_confirm_category(focused.name)
            if cat is not None:
                return GateDecision("confirm", cat, f"Enter on {focused.name!r} triggers {cat}.")
            if _is_credential_field(focused):
                return GateDecision(
                    "confirm",
                    "send_submit",
                    "Pressing Enter in a credential field may submit credentials.",
                    redact_log=True,
                    skip_undo=True,
                )
        if cmd.key == "delete" and focused is not None:
            if _fold(focused.role) not in ("edit", "textbox", "document"):
                return GateDecision(
                    "confirm",
                    "delete",
                    "Delete key outside a text field may permanently delete an item.",
                )
        return GateDecision("safe", "press", f"Press key {cmd.key}.")

    # 6. Resolve target element (or bounded coordinate) cleanly.
    try:
        target = validate_target(cmd, obs.elements, proximity_px=proximity_px)
    except GrammarError as exc:
        msg = str(exc)
        cat = "unbounded_coord" if "proximity" in msg else "unknown_element"
        return GateDecision("refuse", cat, msg)
    if target is None:
        return GateDecision("refuse", "unknown_element", "Target element could not be resolved.")

    if not target.enabled and not isinstance(cmd, FocusCmd):
        return GateDecision("refuse", "disabled_element", f"Element #{target.eid} is disabled.")

    # 7. Type actions (credentials & terminal input require confirm; redact secrets).
    if isinstance(cmd, TypeCmd):
        if _is_credential_field(target):
            return GateDecision(
                "confirm",
                "credentials",
                f"Entering credentials into element #{target.eid} requires confirmation.",
                redact_log=True,
                skip_undo=True,
            )
        if _is_terminal_obs(obs):
            return GateDecision(
                "confirm",
                "terminal_exec",
                "Typing commands into a terminal window requires confirmation.",
            )
        if _match_confirm_category(obs.window_title) == "security_settings":
            return GateDecision(
                "confirm",
                "security_settings",
                "Editing fields in a security settings window requires confirmation.",
            )
        return GateDecision("safe", "type", f"Type into element #{target.eid}.")

    # 8. Click actions (check all irreversible categories + quit with unsaved work).
    if isinstance(cmd, ClickCmd):
        if _is_terminal_obs(obs) and _match_confirm_category(target.name) in ("send_submit", "delete", "install_uninstall"):
            return GateDecision("confirm", "terminal_exec", f"Clicking {target.name!r} in a terminal requires confirmation.")
        cat = _match_confirm_category(target.name)
        if cat is not None:
            # Prefer overwrite_files when button text mentions replace/overwrite even in Save dialog.
            return GateDecision(
                "confirm",
                cat,
                f"Clicking {target.name!r} triggers {cat}.",
            )
        target_toks = _tokens(target.name)
        if (target_toks & _CLOSE_TOKENS) and _has_unsaved_work(obs):
            return GateDecision(
                "confirm",
                "quit_unsaved",
                f"Closing {obs.window_title!r} with unsaved-work cues requires confirmation.",
            )
        if _match_confirm_category(obs.window_title) == "security_settings" and _fold(target.role) in (
            "button",
            "checkbox",
            "toggle",
            "radio",
            "radiobutton",
            "switch",
        ):
            return GateDecision(
                "confirm",
                "security_settings",
                f"Toggling {target.name!r} in a security settings window requires confirmation.",
            )
        return GateDecision("safe", "click", f"Click element #{target.eid}.")

    if isinstance(cmd, (ScrollCmd, FocusCmd)):
        return GateDecision("safe", type(cmd).__name__.removesuffix("Cmd").lower(), "Non-destructive navigation.")

    # Fail closed for any unanticipated command type.
    return GateDecision("refuse", "unknown_command", f"Unsupported command {type(cmd).__name__}.")


class BudgetState:
    """Tracks step cap and wall-clock time budget for one screen task."""

    def __init__(
        self,
        max_steps: int = 20,
        max_seconds: float = 180.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_steps = max(1, int(max_steps))
        self.max_seconds = max(1.0, float(max_seconds))
        self._clock = clock
        self.started_at = float(self._clock())
        self.steps_used = 0

    def remaining_steps(self) -> int:
        return max(0, self.max_steps - self.steps_used)

    def elapsed_seconds(self) -> float:
        return max(0.0, float(self._clock()) - self.started_at)

    def remaining_seconds(self) -> float:
        return max(0.0, self.max_seconds - self.elapsed_seconds())

    def record_step(self) -> None:
        self.steps_used += 1

    def exhausted(self) -> bool:
        return self.steps_used >= self.max_steps or self.elapsed_seconds() >= self.max_seconds

    def reason(self) -> str:
        if self.steps_used >= self.max_steps:
            return f"Reached step budget ({self.max_steps} steps)."
        if self.elapsed_seconds() >= self.max_seconds:
            return f"Reached time budget ({self.max_seconds:.0f}s)."
        return ""


class RepeatGuard:
    """Prevents infinite loops of identical commands against unchanged UI state."""

    def __init__(self, max_repeats: int = 2) -> None:
        self.max_repeats = max(1, int(max_repeats))
        self.history: list[tuple[str, str]] = []
        self._last_key: Optional[tuple[str, str]] = None
        self._streak = 0

    def check_and_record(
        self,
        cmd: Command,
        obs_digest: str,
        *,
        redact_text: bool = False,
    ) -> Optional[str]:
        """Return a block reason if the same step repeated past threshold."""
        sig = format_command(cmd, redact_text=redact_text)
        key = (sig, obs_digest or "")
        self.history.append(key)
        if key == self._last_key:
            self._streak += 1
        else:
            self._last_key = key
            self._streak = 1
        if self._streak > self.max_repeats:
            return f"Repeat guard tripped after {self._streak} identical attempts: {sig}"
        return None


def map_outcome(
    status: str,
    action: str,
    message: str,
    *,
    verified: bool = False,
    **facts,
) -> str:
    """Map screen-agent status to a Mark ``core.outcome`` structured string.

    Enforces honest reporting: ``done`` without ``verified=True`` automatically
    downgrades to ``unverified``.
    """
    st = (status or "").strip().lower()
    if st == outcome.DONE:
        if verified:
            return outcome.done(action, summary=message, verified=True, **facts)
        return outcome.unverified(action, message, verified=False, **facts)
    if st == outcome.UNVERIFIED:
        return outcome.unverified(action, message, verified=False, **facts)
    if st == outcome.ASK:
        return outcome.ask(action, message, **facts)
    if st == outcome.STARTED:
        return outcome.started(action, message=message, **facts)
    return outcome.failed(action, message, **facts)
