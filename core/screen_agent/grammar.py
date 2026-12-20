"""Closed single-line command grammar for the screen agent.

The model never emits code or shell commands; every step is parsed into one of
these typed dataclasses and validated against the latest observation.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Iterable, Optional, Protocol, Union

PROXIMITY_PX = 16
MIN_WAIT_MS = 50
MAX_WAIT_MS = 10_000
MAX_SCROLL_DELTA = 20
MAX_TEXT_LEN = 1_000
MAX_LINE_LEN = 1_200

_MODIFIER_ORDER = ("ctrl", "alt", "shift", "win")
_MODIFIER_ALIASES = {
    "ctrl": "ctrl",
    "control": "ctrl",
    "alt": "alt",
    "option": "alt",
    "shift": "shift",
    "win": "win",
    "super": "win",
    "meta": "win",
    "windows": "win",
}
_KEY_ALIASES = {
    "return": "enter",
    "enter": "enter",
    "tab": "tab",
    "esc": "escape",
    "escape": "escape",
    "backspace": "backspace",
    "bksp": "backspace",
    "del": "delete",
    "delete": "delete",
    "ins": "insert",
    "insert": "insert",
    "space": "space",
    "up": "up",
    "down": "down",
    "left": "left",
    "right": "right",
    "home": "home",
    "end": "end",
    "pgup": "pageup",
    "pageup": "pageup",
    "pgdn": "pagedown",
    "pagedown": "pagedown",
    "capslock": "capslock",
    "printscreen": "printscreen",
    "apps": "apps",
    "menu": "apps",
}
_ALLOWED_SINGLE_KEYS = frozenset(_KEY_ALIASES.values()) | frozenset(
    f"f{i}" for i in range(1, 13)
) | frozenset("abcdefghijklmnopqrstuvwxyz0123456789")

_ALLOWED_VERBS = frozenset(
    ("click", "type", "press", "scroll", "open", "focus", "wait", "ask", "done", "fail")
)


class GrammarError(ValueError):
    """Raised when a model step violates the closed command grammar."""


class RectLike(Protocol):
    eid: int
    left: int
    top: int
    width: int
    height: int


@dataclass(frozen=True)
class ClickCmd:
    eid: Optional[int] = None
    x: Optional[int] = None
    y: Optional[int] = None


@dataclass(frozen=True)
class TypeCmd:
    eid: int
    text: str


@dataclass(frozen=True)
class PressCmd:
    key: str


@dataclass(frozen=True)
class ScrollCmd:
    eid: int
    dx: int
    dy: int


@dataclass(frozen=True)
class OpenCmd:
    app: str


@dataclass(frozen=True)
class FocusCmd:
    eid: int


@dataclass(frozen=True)
class WaitCmd:
    ms: int


@dataclass(frozen=True)
class AskCmd:
    question: str


@dataclass(frozen=True)
class DoneCmd:
    summary: str


@dataclass(frozen=True)
class FailCmd:
    reason: str


Command = Union[
    ClickCmd,
    TypeCmd,
    PressCmd,
    ScrollCmd,
    OpenCmd,
    FocusCmd,
    WaitCmd,
    AskCmd,
    DoneCmd,
    FailCmd,
]

_EID_RE = re.compile(r"^#([1-9][0-9]*)$")
_UINT_RE = re.compile(r"^[0-9]+$")
_INT_RE = re.compile(r"^-?[0-9]+$")
_VERB_RE = re.compile(r"^([a-z]+)(?:\s+(.*))?$")


def _parse_eid(token: str) -> int:
    m = _EID_RE.match(token)
    if not m:
        raise GrammarError(f"Expected positive element id '#N', got {token!r}.")
    return int(m.group(1))


def _parse_quoted(rest: str, *, allow_empty: bool = False) -> tuple[str, str]:
    """Parse one double-quoted string with only \\\" and \\\\ escapes."""
    s = rest.lstrip(" \t")
    if not s.startswith('"'):
        raise GrammarError("Expected double-quoted string argument.")
    out: list[str] = []
    i = 1
    n = len(s)
    closed = False
    while i < n:
        ch = s[i]
        if ch == "\\":
            if i + 1 >= n:
                raise GrammarError("Unterminated escape sequence in quoted string.")
            nxt = s[i + 1]
            if nxt in ('"', "\\"):
                out.append(nxt)
                i += 2
                continue
            raise GrammarError(f"Disallowed escape sequence '\\{nxt}' in quoted string.")
        if ch == '"':
            closed = True
            i += 1
            break
        if ord(ch) < 32 or ord(ch) == 127:
            raise GrammarError("Control characters are not allowed inside quoted strings.")
        out.append(ch)
        i += 1
    if not closed:
        raise GrammarError("Unterminated quoted string.")
    value = "".join(out)
    if len(value) > MAX_TEXT_LEN:
        raise GrammarError(f"Quoted string exceeds {MAX_TEXT_LEN} characters.")
    if not allow_empty and value == "":
        raise GrammarError("Quoted string argument must not be empty.")
    return value, s[i:]


def _escape_quoted(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def normalise_chord(raw: str) -> str:
    """Validate and canonicalize a key or modifier+key chord."""
    token = raw.strip().lower()
    if not token:
        raise GrammarError("Key name must not be empty.")
    if not re.fullmatch(r"[a-z0-9+]+", token):
        raise GrammarError(f"Invalid key token {raw!r}.")
    parts = token.split("+")
    if any(not p for p in parts):
        raise GrammarError(f"Malformed key chord {raw!r}.")
    if len(parts) > 4:
        raise GrammarError(f"Key chord has too many keys: {raw!r}.")

    seen_mods: set[str] = set()
    main_key: Optional[str] = None
    for idx, part in enumerate(parts):
        is_last = idx == len(parts) - 1
        if not is_last:
            mod = _MODIFIER_ALIASES.get(part)
            if not mod:
                raise GrammarError(f"Unknown modifier {part!r} in chord {raw!r}.")
            if mod in seen_mods:
                raise GrammarError(f"Duplicate modifier {mod!r} in chord {raw!r}.")
            seen_mods.add(mod)
        else:
            key = _KEY_ALIASES.get(part, part)
            if key not in _ALLOWED_SINGLE_KEYS:
                raise GrammarError(f"Disallowed key {part!r}.")
            main_key = key

    if main_key is None:
        raise GrammarError(f"Missing primary key in chord {raw!r}.")
    ordered = [m for m in _MODIFIER_ORDER if m in seen_mods]
    ordered.append(main_key)
    return "+".join(ordered)


def parse_command(line: str) -> Command:
    """Parse one closed-grammar command line. Raises GrammarError on rejection."""
    if not isinstance(line, str):
        raise GrammarError("Command must be a string.")
    if "\n" in line or "\r" in line or "\x00" in line:
        raise GrammarError("Command must be a single line without null/newline bytes.")
    stripped = line.strip()
    if not stripped:
        raise GrammarError("Command line is empty.")
    if len(stripped) > MAX_LINE_LEN:
        raise GrammarError(f"Command line exceeds {MAX_LINE_LEN} characters.")

    m = _VERB_RE.match(stripped)
    if not m:
        raise GrammarError(f"Invalid command syntax: {stripped!r}.")
    verb = m.group(1)
    rest = (m.group(2) or "").strip()
    if verb not in _ALLOWED_VERBS:
        raise GrammarError(f"Unknown command verb {verb!r}.")

    if verb == "click":
        parts = rest.split()
        if len(parts) == 1:
            return ClickCmd(eid=_parse_eid(parts[0]))
        if len(parts) == 2 and _UINT_RE.match(parts[0]) and _UINT_RE.match(parts[1]):
            return ClickCmd(x=int(parts[0]), y=int(parts[1]))
        raise GrammarError("Usage: click #N | click X Y")

    if verb == "type":
        first = rest.split(None, 1)
        if len(first) != 2:
            raise GrammarError('Usage: type #N "text"')
        eid = _parse_eid(first[0])
        text, tail = _parse_quoted(first[1])
        if tail.strip():
            raise GrammarError("Unexpected trailing tokens after quoted text.")
        return TypeCmd(eid=eid, text=text)

    if verb == "press":
        parts = rest.split()
        if len(parts) != 1:
            raise GrammarError("Usage: press KEY")
        return PressCmd(key=normalise_chord(parts[0]))

    if verb == "scroll":
        parts = rest.split()
        if len(parts) != 3:
            raise GrammarError("Usage: scroll #N dx dy")
        eid = _parse_eid(parts[0])
        if not (_INT_RE.match(parts[1]) and _INT_RE.match(parts[2])):
            raise GrammarError("Scroll deltas dx and dy must be integers.")
        dx, dy = int(parts[1]), int(parts[2])
        if not (-MAX_SCROLL_DELTA <= dx <= MAX_SCROLL_DELTA and -MAX_SCROLL_DELTA <= dy <= MAX_SCROLL_DELTA):
            raise GrammarError(f"Scroll deltas must be within [-{MAX_SCROLL_DELTA}, {MAX_SCROLL_DELTA}].")
        if dx == 0 and dy == 0:
            raise GrammarError("Scroll deltas dx and dy cannot both be zero.")
        return ScrollCmd(eid=eid, dx=dx, dy=dy)

    if verb == "open":
        app, tail = _parse_quoted(rest)
        if tail.strip():
            raise GrammarError("Unexpected trailing tokens after app name.")
        return OpenCmd(app=app.strip())

    if verb == "focus":
        parts = rest.split()
        if len(parts) != 1:
            raise GrammarError("Usage: focus #N")
        return FocusCmd(eid=_parse_eid(parts[0]))

    if verb == "wait":
        parts = rest.split()
        if len(parts) != 1 or not _UINT_RE.match(parts[0]):
            raise GrammarError("Usage: wait MS")
        ms = int(parts[0])
        if not (MIN_WAIT_MS <= ms <= MAX_WAIT_MS):
            raise GrammarError(f"wait MS must be between {MIN_WAIT_MS} and {MAX_WAIT_MS}.")
        return WaitCmd(ms=ms)

    if verb == "ask":
        q, tail = _parse_quoted(rest)
        if tail.strip():
            raise GrammarError("Unexpected trailing tokens after question.")
        return AskCmd(question=q)

    if verb == "done":
        s, tail = _parse_quoted(rest)
        if tail.strip():
            raise GrammarError("Unexpected trailing tokens after summary.")
        return DoneCmd(summary=s)

    if verb == "fail":
        r, tail = _parse_quoted(rest)
        if tail.strip():
            raise GrammarError("Unexpected trailing tokens after reason.")
        return FailCmd(reason=r)

    raise GrammarError(f"Unhandled command verb {verb!r}.")


def format_command(cmd: Command, *, redact_text: bool = False) -> str:
    """Render a command back into canonical grammar form."""
    if isinstance(cmd, ClickCmd):
        if cmd.eid is not None:
            return f"click #{cmd.eid}"
        return f"click {cmd.x} {cmd.y}"
    if isinstance(cmd, TypeCmd):
        shown = "<REDACTED>" if redact_text else cmd.text
        return f"type #{cmd.eid} {_escape_quoted(shown)}"
    if isinstance(cmd, PressCmd):
        return f"press {cmd.key}"
    if isinstance(cmd, ScrollCmd):
        return f"scroll #{cmd.eid} {cmd.dx} {cmd.dy}"
    if isinstance(cmd, OpenCmd):
        return f"open {_escape_quoted(cmd.app)}"
    if isinstance(cmd, FocusCmd):
        return f"focus #{cmd.eid}"
    if isinstance(cmd, WaitCmd):
        return f"wait {cmd.ms}"
    if isinstance(cmd, AskCmd):
        return f"ask {_escape_quoted(cmd.question)}"
    if isinstance(cmd, DoneCmd):
        return f"done {_escape_quoted(cmd.summary)}"
    if isinstance(cmd, FailCmd):
        return f"fail {_escape_quoted(cmd.reason)}"
    raise GrammarError(f"Unknown command type: {type(cmd).__name__}")


def _distance_to_rect(x: int, y: int, el: RectLike) -> float:
    x0, y0 = el.left, el.top
    x1, y1 = el.left + max(0, el.width), el.top + max(0, el.height)
    dx = max(x0 - x, 0, x - x1)
    dy = max(y0 - y, 0, y - y1)
    return (dx * dx + dy * dy) ** 0.5


def validate_target(
    cmd: Command,
    elements: Iterable[RectLike],
    *,
    proximity_px: int = PROXIMITY_PX,
) -> Optional[RectLike]:
    """Validate that a command's target exists in the observation.

    For ``click X Y``, accepts coordinates only within ``proximity_px`` of an
    observed element rect and returns the nearest matching element.
    """
    el_list = list(elements)
    if isinstance(cmd, (TypeCmd, ScrollCmd, FocusCmd)):
        for el in el_list:
            if el.eid == cmd.eid:
                return el
        raise GrammarError(f"Unknown element #{cmd.eid}.")
    if isinstance(cmd, ClickCmd):
        if cmd.eid is not None:
            for el in el_list:
                if el.eid == cmd.eid:
                    return el
            raise GrammarError(f"Unknown element #{cmd.eid}.")
        if cmd.x is None or cmd.y is None:
            raise GrammarError("Click command missing both element id and coordinates.")
        best_el: Optional[RectLike] = None
        best_dist = float("inf")
        for el in el_list:
            if el.width <= 0 or el.height <= 0:
                continue
            d = _distance_to_rect(cmd.x, cmd.y, el)
            if d < best_dist:
                best_dist = d
                best_el = el
        if best_el is None or best_dist > proximity_px:
            raise GrammarError(
                f"Coordinate ({cmd.x}, {cmd.y}) is outside proximity ({proximity_px}px) of any observed element."
            )
        return best_el
    return None
