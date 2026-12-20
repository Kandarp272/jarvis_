"""Windows-first UIA observation, password masking, and Private-mode capture.

All Win32/UIA/mss/PIL imports are lazy so importing this module stays cheap on
every platform and never breaks macOS/Linux discovery.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import hashlib
from io import BytesIO
import os
import sys
import time
import unicodedata
from typing import Callable, Iterable, Optional, Protocol

from core import outcome
from core.screen_agent.gate import ElementSnap, ObservationSnap, sanitize_element

SCAN_BUDGET_S = 1.2
MAX_ELEMENTS = 220
MAX_DEPTH = 18
YIELD_EVERY = 50
MIN_SIZE_PX = 3
MAX_VALUE_LEN = 200
MAX_NAME_LEN = 160
MAX_IMAGE_W = 1280
MAX_IMAGE_H = 720
THIN_INTERACTABLE = 3

# Standard Windows UI Automation property IDs.
_UIA_HAS_KB_FOCUS = 30008
_UIA_IS_PASSWORD = 30019
_UIA_IS_EXPAND_COLLAPSE_AVAIL = 30028
_UIA_IS_INVOKE_AVAIL = 30031
_UIA_IS_RANGE_VALUE_AVAIL = 30033
_UIA_IS_SELECTION_ITEM_AVAIL = 30036
_UIA_IS_SCROLL_AVAIL = 30037
_UIA_IS_TOGGLE_AVAIL = 30041
_UIA_IS_VALUE_AVAIL = 30043
_UIA_IS_WINDOW_AVAIL = 30044
_UIA_VALUE_VALUE = 30045
_UIA_SEL_ITEM_IS_SELECTED = 30079
_UIA_TOGGLE_STATE = 30086

_INTERACTIVE_ROLES = frozenset(
    (
        "button",
        "edit",
        "textbox",
        "checkbox",
        "radiobutton",
        "combobox",
        "menuitem",
        "tabitem",
        "listitem",
        "treeitem",
        "hyperlink",
        "link",
        "slider",
        "spinner",
        "splitbutton",
        "toggle",
    )
)
_PASSWORD_NAME_HINTS = ("password", "passcode", "passwd", "पासवर्ड")


@dataclass(frozen=True)
class WindowInfo:
    hwnd: int
    pid: int
    process: str
    product: str
    title: str
    minimized: bool
    left: int
    top: int
    width: int
    height: int

    @property
    def rect(self) -> tuple[int, int, int, int]:
        return (self.left, self.top, self.width, self.height)


@dataclass(frozen=True)
class Observation:
    snap: ObservationSnap
    elements: tuple[ElementSnap, ...]
    image_bytes: Optional[bytes] = None
    image_hash: Optional[str] = None
    image_mime: str = "image/png"
    capture_mode: str = "private"
    target_rect: tuple[int, int, int, int] = (0, 0, 0, 0)
    elements_digest: str = ""
    degraded_reason: str = ""
    skipped_image_reason: str = ""

    def to_model_block(self, max_elements: int = 180) -> str:
        """Render the observation strictly wrapped as untrusted screen data."""
        lines: list[str] = [
            f"app={self.snap.app_name} title={self.snap.window_title!r} "
            f"pid={self.snap.pid} hwnd={self.snap.hwnd} dialog={self.snap.is_dialog}"
        ]
        if self.degraded_reason:
            lines.append(f"tree_note={self.degraded_reason}")
        shown = self.elements[: max(1, max_elements)]
        for el in shown:
            safe = sanitize_element(el)
            flags: list[str] = []
            if not safe.enabled:
                flags.append("disabled")
            if safe.focused:
                flags.append("focused")
            if safe.protected:
                flags.append("password")
            if safe.scrollable:
                flags.append("scrollable")
            if safe.checked is not None:
                flags.append(f"checked={str(safe.checked).lower()}")
            if safe.selected is not None:
                flags.append(f"selected={str(safe.selected).lower()}")
            pats = ",".join(safe.patterns) if safe.patterns else "-"
            val_part = f' val={safe.value!r}' if safe.value and not safe.protected else ""
            flag_part = f" [{' '.join(flags)}]" if flags else ""
            lines.append(
                f"#{safe.eid} {safe.role} {safe.name!r}{val_part} "
                f"pats={pats} rect=({safe.left},{safe.top},{safe.width},{safe.height}){flag_part}"
            )
        if len(self.elements) > len(shown):
            lines.append(f"... ({len(self.elements) - len(shown)} more elements omitted)")
        return outcome.untrusted("screen", "\n".join(lines))


class NodeLike(Protocol):
    control_type: str
    name: str
    enabled: bool
    focused: bool
    is_password: bool
    patterns: tuple[str, ...]
    selected: Optional[bool]
    checked: Optional[bool]

    def rectangle(self) -> tuple[int, int, int, int]: ...
    def read_value(self) -> str: ...
    def children(self) -> list["NodeLike"]: ...


def _fold(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text or "").casefold().split())


def _is_own_window_info(
    win: WindowInfo,
    own_pids: frozenset[int],
    own_exes: frozenset[str],
) -> bool:
    if win.pid and win.pid in own_pids:
        return True
    proc = os.path.basename((win.process or "").replace("\\", "/")).casefold()
    stem = proc[:-4] if proc.endswith(".exe") else proc
    own_lower = {e.casefold() for e in own_exes}
    return (proc and proc in own_lower) or (stem and (stem in own_lower or f"{stem}.exe" in own_lower))


def resolve_target(
    app_hint: str,
    hwnd: int,
    windows: Iterable[WindowInfo],
    *,
    own_pids: frozenset[int] = frozenset(),
    own_exes: frozenset[str] = frozenset(),
) -> Optional[WindowInfo]:
    """Select one non-own target window matching hwnd/app_hint, or frontmost."""
    safe_wins = [w for w in windows if not _is_own_window_info(w, own_pids, own_exes)]
    if hwnd:
        for w in safe_wins:
            if w.hwnd == hwnd:
                return w
        return None
    hint = _fold(app_hint)
    if hint:
        exact: list[WindowInfo] = []
        partial: list[WindowInfo] = []
        for w in safe_wins:
            fields = (_fold(w.product), _fold(w.process), _fold(w.title))
            if any(hint == f for f in fields if f):
                exact.append(w)
            elif any(hint in f for f in fields if f):
                partial.append(w)
        pool = exact or partial
        if not pool:
            return None
        pool.sort(key=lambda w: (w.minimized, 0))
        return pool[0]
    visible = [w for w in safe_wins if not w.minimized and w.width >= MIN_SIZE_PX and w.height >= MIN_SIZE_PX]
    return visible[0] if visible else (safe_wins[0] if safe_wins else None)


def _norm_role(raw: str) -> str:
    r = (raw or "control").strip().casefold()
    return r.removesuffix("control") or "control"


def _looks_password_name(role: str, name: str) -> bool:
    if role not in ("edit", "textbox", "document"):
        return False
    folded = _fold(name)
    return any(h in folded for h in _PASSWORD_NAME_HINTS)


def walk_uia_tree(
    root: NodeLike,
    *,
    max_elements: int = MAX_ELEMENTS,
    max_depth: int = MAX_DEPTH,
    budget_s: float = SCAN_BUDGET_S,
    yield_every: int = YIELD_EVERY,
    clock: Callable[[], float] = time.monotonic,
) -> tuple[list[ElementSnap], str]:
    """Breadth-first UIA walk with strict budgets and password protection.

    Checks ``node.is_password`` BEFORE ever calling ``node.read_value()``.
    """
    elements: list[ElementSnap] = []
    degraded = ""
    deadline = clock() + max(0.05, budget_s)
    queue: deque[tuple[NodeLike, int]] = deque([(root, 0)])
    visited = 0

    while queue and len(elements) < max_elements:
        if clock() >= deadline:
            degraded = f"scan_budget_exceeded:{budget_s:.2f}s"
            break
        node, depth = queue.popleft()
        visited += 1
        if yield_every > 0 and visited % yield_every == 0:
            time.sleep(0)

        try:
            left, top, width, height = node.rectangle()
        except Exception:
            left = top = width = height = 0

        role = _norm_role(getattr(node, "control_type", ""))
        name = (getattr(node, "name", "") or "").strip()[:MAX_NAME_LEN]
        enabled = bool(getattr(node, "enabled", True))
        focused = bool(getattr(node, "focused", False))
        is_pw = bool(getattr(node, "is_password", False)) or _looks_password_name(role, name)
        patterns = tuple(getattr(node, "patterns", ()) or ())
        selected = getattr(node, "selected", None)
        checked = getattr(node, "checked", None)
        scrollable = "scroll" in patterns

        keep = (
            (width >= MIN_SIZE_PX and height >= MIN_SIZE_PX)
            or focused
            or is_pw
            or role in _INTERACTIVE_ROLES
        )
        if keep:
            value = ""
            if not is_pw and "value" in patterns:
                try:
                    raw_val = node.read_value()
                    if isinstance(raw_val, str):
                        value = raw_val[:MAX_VALUE_LEN]
                except Exception:
                    value = ""
            el = ElementSnap(
                eid=len(elements) + 1,
                role=role,
                name=name,
                value="" if is_pw else value,
                left=int(left),
                top=int(top),
                width=int(max(0, width)),
                height=int(max(0, height)),
                enabled=enabled,
                focused=focused,
                scrollable=scrollable,
                protected=is_pw,
                patterns=patterns,
                depth=depth,
                checked=checked,
                selected=selected,
            )
            elements.append(sanitize_element(el))

        if depth < max_depth and len(elements) < max_elements:
            try:
                kids = node.children()
            except Exception:
                kids = []
            for kid in kids:
                queue.append((kid, depth + 1))

    if queue and not degraded and len(elements) >= max_elements:
        degraded = f"element_cap_reached:{max_elements}"
    return elements, degraded


def compute_elements_digest(elements: Iterable[ElementSnap]) -> str:
    """Stable hash of UI structure and safe values (excludes protected values)."""
    h = hashlib.sha256()
    for el in elements:
        safe = sanitize_element(el)
        h.update(
            f"{safe.eid}|{safe.role}|{safe.name}|{safe.value}|{safe.enabled}|"
            f"{safe.focused}|{safe.checked}|{safe.selected}|{safe.protected}\n".encode("utf-8")
        )
    return h.hexdigest()[:16]


def is_tree_insufficient(elements: Iterable[ElementSnap]) -> tuple[bool, str]:
    """Return True when UIA exposes too few interactive controls (e.g. canvas)."""
    items = list(elements)
    if not items:
        return True, "empty_tree"
    interactive = sum(1 for el in items if el.role in _INTERACTIVE_ROLES)
    if interactive < THIN_INTERACTABLE:
        return True, f"thin_tree:{interactive}_interactive"
    return False, ""


def should_attach_image(
    is_insufficient: bool,
    new_hash: Optional[str],
    prev_hash: Optional[str],
    *,
    force_vision: bool = False,
) -> tuple[bool, str]:
    """Change-gate screenshots: attach only when needed and visually changed."""
    if not force_vision and not is_insufficient:
        return False, "uia_sufficient"
    if not new_hash:
        return False, "no_image"
    if prev_hash and new_hash == prev_hash:
        return False, "unchanged"
    return True, "forced" if force_vision else "insufficient_uia"


def _average_hash(img) -> str:
    """Compute a 64-bit grayscale average hash hex string via Pillow."""
    small = img.convert("L").resize((8, 8))
    if hasattr(small, "get_flattened_data"):
        pixels = list(small.get_flattened_data())
    else:
        pixels = list(small.getdata())
    avg = sum(pixels) / max(1, len(pixels))
    bits = 0
    for p in pixels:
        bits = (bits << 1) | (1 if p >= avg else 0)
    return f"{bits:016x}"


def _intersect_local(
    origin_rect: tuple[int, int, int, int],
    mask_rect: tuple[int, int, int, int],
) -> Optional[tuple[int, int, int, int]]:
    ox, oy, ow, oh = origin_rect
    mx, my, mw, mh = mask_rect
    x0 = max(ox, mx)
    y0 = max(oy, my)
    x1 = min(ox + ow, mx + mw)
    y1 = min(oy + oh, my + mh)
    if x1 <= x0 or y1 <= y0:
        return None
    return (x0 - ox, y0 - oy, x1 - ox, y1 - oy)


def _grab_mss_win32(rect: tuple[int, int, int, int]):
    import mss
    from PIL import Image

    left, top, width, height = rect
    mon = {"left": int(left), "top": int(top), "width": int(width), "height": int(height)}
    with mss.mss() as sct:
        shot = sct.grab(mon)
        return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")


def capture_target_image(
    target_rect: tuple[int, int, int, int],
    occluding_rects: Iterable[tuple[int, int, int, int]],
    own_rects: Iterable[tuple[int, int, int, int]],
    *,
    whole_screen: bool = False,
    grab_fn: Optional[Callable[[tuple[int, int, int, int]], object]] = None,
    max_width: int = MAX_IMAGE_W,
    max_height: int = MAX_IMAGE_H,
) -> tuple[bytes, str]:
    """Capture target window (Private mode default), masking non-target regions black."""
    from PIL import Image, ImageDraw

    ox, oy, ow, oh = target_rect
    if ow <= 0 or oh <= 0:
        raise ValueError("Target rectangle must have positive width and height.")
    grab = grab_fn or _grab_mss_win32
    img = grab(target_rect)
    if not isinstance(img, Image.Image):
        raise TypeError("grab_fn must return a PIL Image.")
    img = img.convert("RGB")
    draw = ImageDraw.Draw(img)

    # Own assistant windows are ALWAYS blacked out regardless of mode.
    for rect in own_rects:
        local = _intersect_local(target_rect, rect)
        if local is not None:
            draw.rectangle(local, fill=(0, 0, 0))

    # In Private mode (default), any overlapping non-target window is blacked out.
    if not whole_screen:
        for rect in occluding_rects:
            local = _intersect_local(target_rect, rect)
            if local is not None:
                draw.rectangle(local, fill=(0, 0, 0))

    if img.width > max_width or img.height > max_height:
        img.thumbnail((max_width, max_height), Image.Resampling.LANCZOS)

    img_hash = _average_hash(img)
    buf = BytesIO()
    img.save(buf, format="PNG", optimize=False)
    return buf.getvalue(), img_hash


def observe_with_backend(
    win: WindowInfo,
    *,
    root_node: NodeLike,
    grab_fn: Optional[Callable[[tuple[int, int, int, int]], object]] = None,
    occluding_rects: Iterable[tuple[int, int, int, int]] = (),
    own_rects: Iterable[tuple[int, int, int, int]] = (),
    own_pids: frozenset[int] = frozenset(),
    own_exes: frozenset[str] = frozenset(),
    is_elevated: bool = False,
    prev_image_hash: Optional[str] = None,
    whole_screen: bool = False,
    force_vision: bool = False,
    budget_s: float = SCAN_BUDGET_S,
) -> Observation:
    """Build a complete Observation from injectable UIA + capture backends."""
    elements, degraded = walk_uia_tree(root_node, budget_s=budget_s)
    insufficient, insuff_reason = is_tree_insufficient(elements)
    digest = compute_elements_digest(elements)
    is_dialog = any(el.role == "dialog" for el in elements) or (
        win.width > 0 and win.height > 0 and win.width < 600 and win.height < 420
    )

    img_bytes: Optional[bytes] = None
    img_hash: Optional[str] = None
    skipped_reason = "uia_sufficient"
    if (insufficient or force_vision) and win.width >= MIN_SIZE_PX and win.height >= MIN_SIZE_PX and not win.minimized:
        try:
            cand_bytes, cand_hash = capture_target_image(
                win.rect,
                occluding_rects,
                own_rects,
                whole_screen=whole_screen,
                grab_fn=grab_fn,
            )
            attach, reason = should_attach_image(
                insufficient,
                cand_hash,
                prev_image_hash,
                force_vision=force_vision,
            )
            img_hash = cand_hash
            if attach:
                img_bytes = cand_bytes
                skipped_reason = ""
            else:
                skipped_reason = reason
        except Exception as exc:
            skipped_reason = f"capture_error:{type(exc).__name__}"
    elif not insufficient and not force_vision:
        skipped_reason = "uia_sufficient"
    else:
        skipped_reason = "window_minimized_or_empty"

    snap = ObservationSnap(
        app_name=win.product or win.process,
        window_title=win.title,
        pid=win.pid,
        hwnd=win.hwnd,
        executable=win.process,
        elements=tuple(elements),
        is_own_window=_is_own_window_info(win, own_pids, own_exes),
        is_elevated=is_elevated,
        is_dialog=is_dialog,
        is_degraded=bool(degraded or insufficient),
        digest=digest,
    )
    return Observation(
        snap=snap,
        elements=tuple(elements),
        image_bytes=img_bytes,
        image_hash=img_hash,
        capture_mode="whole_screen" if whole_screen else "private",
        target_rect=win.rect,
        elements_digest=digest,
        degraded_reason=degraded or insuff_reason,
        skipped_image_reason=skipped_reason,
    )


class _RealUIANode:
    """Lazy wrapper around pywinauto UIAElementInfo checking IsPassword first."""

    def __init__(self, info) -> None:
        self._info = info
        el = getattr(info, "element", None)
        self._el = el
        self.control_type = getattr(info, "control_type", "") or ""
        self.name = getattr(info, "name", "") or ""
        try:
            self.enabled = bool(getattr(info, "enabled", True))
        except Exception:
            self.enabled = True
        self.focused = bool(self._prop(_UIA_HAS_KB_FOCUS, False))
        pw_flag = bool(self._prop(_UIA_IS_PASSWORD, False))
        self.is_password = pw_flag or _looks_password_name(_norm_role(self.control_type), self.name)
        pats: list[str] = []
        if self._prop(_UIA_IS_INVOKE_AVAIL, False):
            pats.append("invoke")
        if self._prop(_UIA_IS_TOGGLE_AVAIL, False):
            pats.append("toggle")
        if self._prop(_UIA_IS_SELECTION_ITEM_AVAIL, False):
            pats.append("selection_item")
        if self._prop(_UIA_IS_VALUE_AVAIL, False):
            pats.append("value")
        if self._prop(_UIA_IS_RANGE_VALUE_AVAIL, False):
            pats.append("range_value")
        if self._prop(_UIA_IS_SCROLL_AVAIL, False):
            pats.append("scroll")
        if self._prop(_UIA_IS_EXPAND_COLLAPSE_AVAIL, False):
            pats.append("expand_collapse")
        if self._prop(_UIA_IS_WINDOW_AVAIL, False):
            pats.append("window")
        self.patterns = tuple(pats)

        self.checked: Optional[bool] = None
        if "toggle" in self.patterns:
            state = self._prop(_UIA_TOGGLE_STATE, None)
            if state in (0, 1):
                self.checked = state == 1
        self.selected: Optional[bool] = None
        if "selection_item" in self.patterns:
            sel = self._prop(_UIA_SEL_ITEM_IS_SELECTED, None)
            if isinstance(sel, bool):
                self.selected = sel

    def _prop(self, prop_id: int, default):
        if self._el is None:
            return default
        try:
            val = self._el.GetCurrentPropertyValue(prop_id)
            return default if val is None else val
        except Exception:
            return default

    def rectangle(self) -> tuple[int, int, int, int]:
        r = self._info.rectangle
        return (int(r.left), int(r.top), int(r.right - r.left), int(r.bottom - r.top))

    def read_value(self) -> str:
        # Defense in depth: never read value when protected.
        if self.is_password:
            return ""
        val = self._prop(_UIA_VALUE_VALUE, "")
        return val if isinstance(val, str) else ""

    def children(self) -> list["_RealUIANode"]:
        try:
            return [_RealUIANode(c) for c in self._info.children()]
        except Exception:
            return []


def _window_rect_win32(hwnd: int) -> tuple[int, int, int, int]:
    import ctypes
    from ctypes import wintypes

    rect = wintypes.RECT()
    if ctypes.windll.user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect)):
        return (int(rect.left), int(rect.top), int(rect.right - rect.left), int(rect.bottom - rect.top))
    return (0, 0, 0, 0)


def _occluding_rects_win32(target_hwnd: int, target_rect: tuple[int, int, int, int]) -> list[tuple[int, int, int, int]]:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    dwmapi = getattr(ctypes.windll, "dwmapi", None)
    GW_HWNDPREV = 3
    DWMWA_CLOAKED = 14
    out: list[tuple[int, int, int, int]] = []
    cur = user32.GetWindow(wintypes.HWND(target_hwnd), GW_HWNDPREV)
    steps = 0
    while cur and steps < 200:
        steps += 1
        if user32.IsWindowVisible(cur) and not user32.IsIconic(cur):
            cloaked = wintypes.DWORD(0)
            if dwmapi is not None:
                try:
                    dwmapi.DwmGetWindowAttribute(cur, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
                except Exception:
                    pass
            if not cloaked.value:
                r = _window_rect_win32(int(cur))
                if r[2] > 0 and r[3] > 0 and _intersect_local(target_rect, r) is not None:
                    out.append(r)
        cur = user32.GetWindow(cur, GW_HWNDPREV)
    return out


def list_windows_win32() -> list[WindowInfo]:
    """Enumerate taskbar windows with real pixel rects on Windows."""
    if sys.platform != "win32":
        return []
    from core import screenview

    screenview.ensure_per_monitor_dpi()
    wins: list[WindowInfo] = []
    for item in screenview.taskbar_windows():
        hwnd = int(item.get("hwnd") or 0)
        pid = int(item.get("pid") or 0)
        left, top, width, height = _window_rect_win32(hwnd) if hwnd else (0, 0, 0, 0)
        wins.append(
            WindowInfo(
                hwnd=hwnd,
                pid=pid,
                process=str(item.get("process") or ""),
                product=str(item.get("product") or ""),
                title=str(item.get("title") or ""),
                minimized=bool(item.get("minimized")),
                left=left,
                top=top,
                width=width,
                height=height,
            )
        )
    return wins


def observe_target(
    app_hint: str = "",
    hwnd: int = 0,
    *,
    prev_image_hash: Optional[str] = None,
    whole_screen: bool = False,
    force_vision: bool = False,
    own_pids: Optional[frozenset[int]] = None,
    own_exes: Optional[frozenset[str]] = None,
    budget_s: float = SCAN_BUDGET_S,
) -> Optional[Observation]:
    """Observe a non-own Windows target window via UIA (+ Private capture if needed)."""
    if sys.platform != "win32":
        return None
    from core import appidentity, screenview
    from pywinauto.uia_element_info import UIAElementInfo

    screenview.ensure_per_monitor_dpi()
    pids = own_pids if own_pids is not None else frozenset(appidentity.own_pids())
    exes = own_exes if own_exes is not None else frozenset(appidentity.self_exes())
    wins = list_windows_win32()
    target = resolve_target(app_hint, hwnd, wins, own_pids=pids, own_exes=exes)
    if target is None:
        return None

    # Double-check own window via screenview guard right before touching UIA.
    if screenview.is_own_pid(target.pid):
        return None

    root_info = UIAElementInfo(handle_or_elem=target.hwnd)
    root_node = _RealUIANode(root_info)
    occluding = _occluding_rects_win32(target.hwnd, target.rect)
    own_rects = screenview.own_window_rects()
    elevated = bool(screenview.outranks_us(target.pid))

    return observe_with_backend(
        target,
        root_node=root_node,
        occluding_rects=occluding,
        own_rects=own_rects,
        own_pids=pids,
        own_exes=exes,
        is_elevated=elevated,
        prev_image_hash=prev_image_hash,
        whole_screen=whole_screen,
        force_vision=force_vision,
        budget_s=budget_s,
    )
