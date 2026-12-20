"""Windows UIA-first executor, opt-in SendInput fallback, verification, undo & safety watchers.

Default mode is "background mode": uses UIA patterns (Invoke, Toggle, Select,
Value, Scroll, SetFocus) so the physical mouse pointer never moves. Real
SendInput actions run only when ``drive_mode=True`` (or for credential typing
after explicit human HUD confirmation).
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import sys
import threading
import time
from typing import Callable, Optional

from core import outcome
from core.screen_agent.gate import ElementSnap
from core.screen_agent.grammar import (
    ClickCmd,
    Command,
    FocusCmd,
    GrammarError,
    OpenCmd,
    PressCmd,
    ScrollCmd,
    TypeCmd,
    WaitCmd,
    validate_target,
)
from core.screen_agent.observe import (
    Observation,
    _norm_role,
    observe_target,
)

RECT_TOLERANCE_PX = 16
SETTLE_SECONDS = 0.2
ESC_WINDOW_SECONDS = 1.0
CURSOR_MOVE_THRESHOLD_PX = 6

# Windows virtual keys / flags.
_VK_ESCAPE = 0x1B
_VK_MODIFIERS = (0x11, 0xA2, 0xA3, 0x10, 0xA0, 0xA1, 0x12, 0xA4, 0xA5, 0x5B, 0x5C)

# UIA pattern IDs.
_UIA_INVOKE_ID = 10000
_UIA_VALUE_ID = 10002
_UIA_SCROLL_ID = 10004
_UIA_EXPAND_COLLAPSE_ID = 10005
_UIA_SELECTION_ITEM_ID = 10010
_UIA_TOGGLE_ID = 10015

# UIA ScrollAmount enum values.
_SCROLL_LARGE_DEC = 0
_SCROLL_SMALL_DEC = 1
_SCROLL_NO_AMOUNT = 2
_SCROLL_LARGE_INC = 3
_SCROLL_SMALL_INC = 4


@dataclass(frozen=True)
class ExecResult:
    ok: bool
    verified: bool
    status: str  # "done" | "unverified" | "failed"
    action: str
    detail: str
    error: str = ""
    strategy: str = ""
    retried: bool = False
    after_obs: Optional[Observation] = None
    undo_registered: bool = False
    act_ms: float = 0.0
    verify_ms: float = 0.0


def verify_element_fresh(
    expected: ElementSnap,
    actual: ElementSnap,
    *,
    tol_px: int = RECT_TOLERANCE_PX,
) -> bool:
    """Confirm a live element still matches the planned (role, name, rect)."""
    if expected.role != actual.role or expected.name != actual.name:
        return False
    if abs(expected.left - actual.left) > tol_px or abs(expected.top - actual.top) > tol_px:
        return False
    if abs(expected.width - actual.width) > tol_px or abs(expected.height - actual.height) > tol_px:
        return False
    return True


def release_held_keys() -> None:
    """Best-effort release of held modifier keys and mouse buttons on Windows."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes

        INPUT_MOUSE = 0
        INPUT_KEYBOARD = 1
        KEYEVENTF_KEYUP = 0x0002
        MOUSEEVENTF_LEFTUP = 0x0004
        MOUSEEVENTF_RIGHTUP = 0x0010
        MOUSEEVENTF_MIDDLEUP = 0x0040

        class _MOUSEINPUT(ctypes.Structure):
            _fields_ = [
                ("dx", wintypes.LONG),
                ("dy", wintypes.LONG),
                ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.c_size_t),
            ]

        class _KEYBDINPUT(ctypes.Structure):
            _fields_ = [
                ("wVk", wintypes.WORD),
                ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.c_size_t),
            ]

        class _UNION(ctypes.Union):
            _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT)]

        class _INPUT(ctypes.Structure):
            _fields_ = [("type", wintypes.DWORD), ("u", _UNION)]

        events: list[_INPUT] = []
        for vk in _VK_MODIFIERS:
            inp = _INPUT()
            inp.type = INPUT_KEYBOARD
            inp.u.ki.wVk = vk
            inp.u.ki.dwFlags = KEYEVENTF_KEYUP
            events.append(inp)
        for flag in (MOUSEEVENTF_LEFTUP, MOUSEEVENTF_RIGHTUP, MOUSEEVENTF_MIDDLEUP):
            inp = _INPUT()
            inp.type = INPUT_MOUSE
            inp.u.mi.dwFlags = flag
            events.append(inp)

        arr = (_INPUT * len(events))(*events)
        ctypes.windll.user32.SendInput(len(events), ctypes.byref(arr), ctypes.sizeof(_INPUT))
    except Exception:
        pass


def _esc_is_down_win32() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        return bool(ctypes.windll.user32.GetAsyncKeyState(_VK_ESCAPE) & 0x8000)
    except Exception:
        return False


class EscTwiceWatcher:
    """Global Esc-twice-within-1s kill switch (does not touch Ctrl+Space)."""

    def __init__(
        self,
        on_trigger: Callable[[], None],
        *,
        release_keys: Callable[[], None] = release_held_keys,
        key_down_fn: Callable[[], bool] = _esc_is_down_win32,
        clock: Callable[[], float] = time.monotonic,
        window_s: float = ESC_WINDOW_SECONDS,
        poll_s: float = 0.03,
    ) -> None:
        self._on_trigger = on_trigger
        self._release_keys = release_keys
        self._key_down_fn = key_down_fn
        self._clock = clock
        self._window_s = float(window_s)
        self._poll_s = float(poll_s)
        self._prev_down = False
        self._last_press_at: Optional[float] = None
        self._fired = False
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def record_edge(self, is_down: bool) -> bool:
        """Process one sampled Esc state; returns True when kill switch fires."""
        if self._fired:
            return False
        fired = False
        if is_down and not self._prev_down:
            now = float(self._clock())
            if self._last_press_at is not None and (now - self._last_press_at) <= self._window_s:
                self._fired = True
                fired = True
                self._release_keys()
                self._on_trigger()
            else:
                self._last_press_at = now
        self._prev_down = is_down
        return fired

    def poll_once(self) -> bool:
        return self.record_edge(bool(self._key_down_fn()))

    def start(self) -> None:
        if self._thread is not None or sys.platform != "win32":
            return
        self._stop.clear()

        def _loop() -> None:
            while not self._stop.is_set() and not self._fired:
                self.poll_once()
                self._stop.wait(max(0.01, self._poll_s))

        self._thread = threading.Thread(target=_loop, name="screen-agent-esc-kill", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=0.5)
            self._thread = None


def _cursor_pos_win32() -> tuple[int, int]:
    import ctypes
    from ctypes import wintypes

    pt = wintypes.POINT()
    if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
        return (int(pt.x), int(pt.y))
    return (0, 0)


def _last_input_tick_win32() -> int:
    import ctypes
    from ctypes import wintypes

    class _LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

    info = _LASTINPUTINFO()
    info.cbSize = ctypes.sizeof(_LASTINPUTINFO)
    if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        return int(info.dwTime)
    return 0


class UserInputWatcher:
    """Detects physical mouse/keyboard activity in drive mode and pauses cleanly."""

    def __init__(
        self,
        on_pause: Callable[[str], None],
        *,
        cursor_fn: Callable[[], tuple[int, int]] = _cursor_pos_win32,
        last_input_fn: Callable[[], int] = _last_input_tick_win32,
        clock: Callable[[], float] = time.monotonic,
        grace_s: float = 0.25,
        move_px: int = CURSOR_MOVE_THRESHOLD_PX,
    ) -> None:
        self._on_pause = on_pause
        self._cursor_fn = cursor_fn
        self._last_input_fn = last_input_fn
        self._clock = clock
        self._grace_s = float(grace_s)
        self._move_px = int(move_px)
        self._base_cursor = (0, 0)
        self._base_tick = 0
        self._ignore_until = 0.0
        self._armed = False

    def arm(self) -> None:
        try:
            self._base_cursor = self._cursor_fn()
            self._base_tick = self._last_input_fn()
        except Exception:
            self._base_cursor = (0, 0)
            self._base_tick = 0
        self._armed = True

    def mark_synthetic(self) -> None:
        self._ignore_until = float(self._clock()) + self._grace_s
        try:
            self._base_cursor = self._cursor_fn()
            self._base_tick = self._last_input_fn()
        except Exception:
            pass

    def poll_once(self) -> bool:
        if not self._armed:
            return False
        now = float(self._clock())
        try:
            cur = self._cursor_fn()
            tick = self._last_input_fn()
        except Exception:
            return False
        if now <= self._ignore_until:
            self._base_cursor = cur
            self._base_tick = tick
            return False
        dx = abs(cur[0] - self._base_cursor[0])
        dy = abs(cur[1] - self._base_cursor[1])
        if dx > self._move_px or dy > self._move_px:
            self._on_pause("Paused because you moved the mouse.")
            return True
        if tick != self._base_tick:
            self._on_pause("Paused because physical keyboard or mouse input was detected.")
            return True
        return False


def _send_unicode_text_win32(text: str) -> bool:
    """Type Unicode text via SendInput KEYEVENTF_UNICODE without clipboard or logs."""
    import ctypes
    from ctypes import wintypes

    INPUT_KEYBOARD = 1
    KEYEVENTF_UNICODE = 0x0004
    KEYEVENTF_KEYUP = 0x0002

    class _KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.c_size_t),
        ]

    class _UNION(ctypes.Union):
        _fields_ = [("ki", _KEYBDINPUT), ("pad", ctypes.c_byte * 28)]

    class _INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _UNION)]

    encoded = text.encode("utf-16-le")
    units = [int.from_bytes(encoded[i : i + 2], "little") for i in range(0, len(encoded), 2)]
    if not units:
        return True
    events = (_INPUT * (len(units) * 2))()
    idx = 0
    for code_unit in units:
        e_down = events[idx]
        e_down.type = INPUT_KEYBOARD
        e_down.u.ki.wVk = 0
        e_down.u.ki.wScan = code_unit
        e_down.u.ki.dwFlags = KEYEVENTF_UNICODE
        idx += 1
        e_up = events[idx]
        e_up.type = INPUT_KEYBOARD
        e_up.u.ki.wVk = 0
        e_up.u.ki.wScan = code_unit
        e_up.u.ki.dwFlags = KEYEVENTF_UNICODE | KEYEVENTF_KEYUP
        idx += 1
    sent = ctypes.windll.user32.SendInput(len(events), ctypes.byref(events), ctypes.sizeof(_INPUT))
    return sent == len(events)


def _find_live_uia_info(hwnd: int, target: ElementSnap, *, max_nodes: int = 400):
    """Re-locate the live pywinauto UIAElementInfo matching ``target``."""
    from pywinauto.uia_element_info import UIAElementInfo

    root = UIAElementInfo(handle_or_elem=hwnd)
    queue: deque = deque([root])
    visited = 0
    best = None
    best_dist = float("inf")
    while queue and visited < max_nodes:
        info = queue.popleft()
        visited += 1
        try:
            role = _norm_role(getattr(info, "control_type", "") or "")
            name = (getattr(info, "name", "") or "").strip()
            r = info.rectangle
            cand = ElementSnap(
                eid=target.eid,
                role=role,
                name=name,
                left=int(r.left),
                top=int(r.top),
                width=int(max(0, r.right - r.left)),
                height=int(max(0, r.bottom - r.top)),
            )
            if verify_element_fresh(target, cand):
                dist = abs(cand.left - target.left) + abs(cand.top - target.top)
                if dist < best_dist:
                    best_dist = dist
                    best = info
                    if dist == 0:
                        return info
        except Exception:
            pass
        try:
            for kid in info.children():
                queue.append(kid)
        except Exception:
            pass
    return best


def _get_pattern(info, pattern_id: int, iface_name: str):
    import comtypes.gen.UIAutomationClient as uia_mod

    raw = info.element.GetCurrentPattern(pattern_id)
    if not raw:
        return None
    iface = getattr(uia_mod, iface_name)
    return raw.QueryInterface(iface)


class WindowsBackend:
    """Real Windows UIA + lazy SendInput executor backend."""

    def is_locked(self) -> bool:
        from core import inputlock

        return bool(inputlock.held())

    def is_own_pid(self, pid: int) -> bool:
        from core import appidentity, screenview

        if not pid:
            return True
        return bool(screenview.is_own_pid(pid) or pid in appidentity.own_pids())

    def is_elevated(self, pid: int) -> bool:
        from core import screenview

        return bool(screenview.outranks_us(pid))

    def reobserve(self, hwnd: int, app_hint: str) -> Optional[Observation]:
        return observe_target(app_hint=app_hint, hwnd=hwnd)

    def invoke(self, obs: Observation, el: ElementSnap) -> tuple[bool, str]:
        try:
            info = _find_live_uia_info(obs.snap.hwnd, el)
            if info is None:
                return False, "element_not_found"
            pat = _get_pattern(info, _UIA_INVOKE_ID, "IUIAutomationInvokePattern")
            if pat is None:
                return False, "no_invoke_pattern"
            pat.Invoke()
            return True, "uia_invoke"
        except Exception as exc:
            return False, f"invoke_error:{type(exc).__name__}"

    def toggle(self, obs: Observation, el: ElementSnap) -> tuple[bool, str]:
        try:
            info = _find_live_uia_info(obs.snap.hwnd, el)
            if info is None:
                return False, "element_not_found"
            pat = _get_pattern(info, _UIA_TOGGLE_ID, "IUIAutomationTogglePattern")
            if pat is None:
                return False, "no_toggle_pattern"
            pat.Toggle()
            return True, "uia_toggle"
        except Exception as exc:
            return False, f"toggle_error:{type(exc).__name__}"

    def select(self, obs: Observation, el: ElementSnap) -> tuple[bool, str]:
        try:
            info = _find_live_uia_info(obs.snap.hwnd, el)
            if info is None:
                return False, "element_not_found"
            pat = _get_pattern(info, _UIA_SELECTION_ITEM_ID, "IUIAutomationSelectionItemPattern")
            if pat is None:
                return False, "no_selection_item_pattern"
            pat.Select()
            return True, "uia_select"
        except Exception as exc:
            return False, f"select_error:{type(exc).__name__}"

    def set_value(self, obs: Observation, el: ElementSnap, text: str) -> tuple[bool, str]:
        if el.protected:
            return False, "protected_field"
        try:
            info = _find_live_uia_info(obs.snap.hwnd, el)
            if info is None:
                return False, "element_not_found"
            pat = _get_pattern(info, _UIA_VALUE_ID, "IUIAutomationValuePattern")
            if pat is None:
                return False, "no_value_pattern"
            pat.SetValue(text)
            return True, "uia_value"
        except Exception as exc:
            return False, f"value_error:{type(exc).__name__}"

    def scroll(self, obs: Observation, el: ElementSnap, dx: int, dy: int) -> tuple[bool, str]:
        try:
            info = _find_live_uia_info(obs.snap.hwnd, el)
            if info is None:
                return False, "element_not_found"
            pat = _get_pattern(info, _UIA_SCROLL_ID, "IUIAutomationScrollPattern")
            if pat is None:
                return False, "no_scroll_pattern"

            def _amt(delta: int) -> int:
                if delta == 0:
                    return _SCROLL_NO_AMOUNT
                if abs(delta) >= 5:
                    return _SCROLL_LARGE_INC if delta > 0 else _SCROLL_LARGE_DEC
                return _SCROLL_SMALL_INC if delta > 0 else _SCROLL_SMALL_DEC

            pat.Scroll(_amt(dx), _amt(dy))
            return True, "uia_scroll"
        except Exception as exc:
            return False, f"scroll_error:{type(exc).__name__}"

    def focus(self, obs: Observation, el: ElementSnap) -> tuple[bool, str]:
        try:
            from core import appidentity

            appidentity.raise_hwnd(obs.snap.hwnd)
            info = _find_live_uia_info(obs.snap.hwnd, el)
            if info is None:
                return False, "element_not_found"
            info.element.SetFocus()
            return True, "uia_focus"
        except Exception as exc:
            return False, f"focus_error:{type(exc).__name__}"

    def drive_click(self, obs: Observation, el: ElementSnap) -> tuple[bool, str]:
        from core import screenact, screenview

        cx = el.left + max(1, el.width // 2)
        cy = el.top + max(1, el.height // 2)
        if self.is_own_pid(screenview.window_pid_at(cx, cy)):
            return False, "own_window_at_point"
        act = screenact.click(cx, cy)
        return (bool(act.ok), "sendinput_click" if act.ok else (act.error or "click_failed"))

    def drive_type(self, obs: Observation, el: ElementSnap, text: str) -> tuple[bool, str]:
        from core import appidentity, screenview

        # Re-check target window PID immediately before typing.
        if self.is_own_pid(obs.snap.pid) or self.is_elevated(obs.snap.pid):
            return False, "unsafe_target"
        appidentity.raise_hwnd(obs.snap.hwnd)
        info = _find_live_uia_info(obs.snap.hwnd, el)
        if info is None:
            return False, "element_not_found"
        info.element.SetFocus()
        time.sleep(0.05)
        fg_pid = screenview.foreground_pid()
        if self.is_own_pid(fg_pid):
            return False, "own_window_foreground"
        ok = _send_unicode_text_win32(text)
        return (ok, "sendinput_unicode" if ok else "sendinput_failed")

    def drive_press(self, obs: Observation, key: str) -> tuple[bool, str]:
        from core import appidentity, screenact, screenview

        appidentity.raise_hwnd(obs.snap.hwnd)
        time.sleep(0.05)
        if self.is_own_pid(screenview.foreground_pid()):
            return False, "own_window_foreground"
        act = screenact.press(key)
        return (bool(act.ok), "sendinput_press" if act.ok else (act.error or "press_failed"))

    def open_app(self, app_name: str) -> tuple[bool, str]:
        try:
            from actions import open_app as open_app_mod

            res = open_app_mod.open_app({"app_name": app_name})
            ok = "status=failed" not in str(res).lower()
            return ok, "open_app"
        except Exception as exc:
            return False, f"open_error:{type(exc).__name__}"


def _verify_change(
    cmd: Command,
    before: Observation,
    after: Optional[Observation],
    target: Optional[ElementSnap],
    *,
    is_protected: bool = False,
) -> tuple[bool, str]:
    if after is None:
        return False, "reobserve_failed"
    if isinstance(cmd, TypeCmd):
        if is_protected:
            # Never read back password field contents.
            return False, "protected_value_not_read"
        if target is None:
            return False, "missing_target"
        match = next(
            (e for e in after.elements if e.eid == target.eid and e.role == target.role),
            None,
        )
        if match is None:
            match = next(
                (e for e in after.elements if e.role == target.role and e.name == target.name),
                None,
            )
        if match is not None and match.value == cmd.text:
            return True, f"readback_matched:#{match.eid}"
        return False, "readback_mismatch"
    if isinstance(cmd, FocusCmd):
        if target is None:
            return False, "missing_target"
        match = next(
            (e for e in after.elements if e.role == target.role and e.name == target.name),
            None,
        )
        if match is not None and match.focused:
            return True, f"focused:#{match.eid}"
        if after.elements_digest != before.elements_digest:
            return True, "digest_changed"
        return False, "focus_not_confirmed"
    if isinstance(cmd, (ClickCmd, ScrollCmd, PressCmd)):
        if after.snap.window_title != before.snap.window_title:
            return True, "title_changed"
        if after.snap.is_dialog != before.snap.is_dialog:
            return True, "dialog_changed"
        if after.elements_digest != before.elements_digest:
            return True, "digest_changed"
        return False, "no_observable_change"
    return False, "unverified"


def _register_type_undo(
    obs: Observation,
    target: ElementSnap,
    before_value: str,
    backend,
) -> bool:
    try:
        from core import undo

        label = f"Revert text in {target.name or f'#{target.eid}'}"

        def _undo_fn() -> str:
            if backend.is_locked():
                return outcome.failed("undo", "Input lock (Face Lock) is active.")
            if backend.is_own_pid(obs.snap.pid):
                return outcome.failed("undo", "Refusing to undo on assistant's own window.")
            ok, why = backend.set_value(obs, target, before_value)
            if ok:
                return f"Reverted {target.name or f'#{target.eid}'} to {before_value!r}."
            return f"Could not revert {target.name or f'#{target.eid}'}: {why}"

        undo.push_undo(label, _undo_fn)
        return True
    except Exception:
        return False


def execute_command(
    cmd: Command,
    obs: Optional[Observation],
    *,
    drive_mode: bool = False,
    confirmed_credentials: bool = False,
    skip_undo: bool = False,
    stop_event: Optional[threading.Event] = None,
    user_watcher: Optional[UserInputWatcher] = None,
    backend=None,
    settle_s: float = SETTLE_SECONDS,
) -> ExecResult:
    """Execute one gated command with pre-act checks, verification, 1x retry, and undo."""
    if backend is None:
        if sys.platform != "win32":
            return ExecResult(
                False,
                False,
                outcome.FAILED,
                "screen_task",
                "",
                error="Screen agent execution is only supported on Windows.",
            )
        backend = WindowsBackend()

    if stop_event is not None and stop_event.is_set():
        return ExecResult(False, False, outcome.FAILED, "screen_task", "", error="Stopped by kill switch.")

    if backend.is_locked():
        return ExecResult(False, False, outcome.FAILED, "screen_task", "", error="Input lock (Face Lock) is active.")

    if isinstance(cmd, WaitCmd):
        if stop_event is not None:
            interrupted = stop_event.wait(cmd.ms / 1000.0)
            if interrupted:
                return ExecResult(False, False, outcome.FAILED, "wait", "", error="Stopped during wait.")
        else:
            time.sleep(cmd.ms / 1000.0)
        return ExecResult(True, True, outcome.DONE, "wait", f"Waited {cmd.ms}ms.", strategy="wait")

    if isinstance(cmd, OpenCmd):
        ok, strat = backend.open_app(cmd.app)
        if not ok:
            return ExecResult(False, False, outcome.FAILED, "open", "", error=strat, strategy=strat)
        if settle_s > 0:
            time.sleep(settle_s)
        after = observe_target(app_hint=cmd.app) if isinstance(backend, WindowsBackend) else backend.reobserve(0, cmd.app)
        if after is not None:
            return ExecResult(True, True, outcome.DONE, "open", f"Opened {cmd.app!r}.", strategy=strat, after_obs=after)
        return ExecResult(
            True,
            False,
            outcome.UNVERIFIED,
            "open",
            f"Launch requested for {cmd.app!r}, but no matching window appeared yet.",
            strategy=strat,
        )

    if obs is None:
        return ExecResult(False, False, outcome.FAILED, "screen_task", "", error="Missing observation.")

    if backend.is_own_pid(obs.snap.pid):
        return ExecResult(False, False, outcome.FAILED, "screen_task", "", error="Refusing to act on assistant's own window.")

    if backend.is_elevated(obs.snap.pid):
        return ExecResult(False, False, outcome.FAILED, "screen_task", "", error="Target window is elevated above assistant.")

    if isinstance(cmd, PressCmd):
        if not drive_mode:
            return ExecResult(
                False,
                False,
                outcome.FAILED,
                "press",
                "",
                error="Keyboard press requires drive_mode=True in settings.",
            )
        if user_watcher is not None:
            user_watcher.mark_synthetic()
        ok, strat = backend.drive_press(obs, cmd.key)
        if not ok:
            return ExecResult(False, False, outcome.FAILED, "press", "", error=strat, strategy=strat)
        if settle_s > 0:
            time.sleep(settle_s)
        after = backend.reobserve(obs.snap.hwnd, obs.snap.app_name)
        verified, v_detail = _verify_change(cmd, obs, after, None)
        return ExecResult(
            True,
            verified,
            outcome.DONE if verified else outcome.UNVERIFIED,
            "press",
            f"Pressed {cmd.key} ({v_detail}).",
            strategy=strat,
            after_obs=after,
        )

    # Element-targeted commands.
    try:
        target = validate_target(cmd, obs.elements)
    except GrammarError as exc:
        return ExecResult(False, False, outcome.FAILED, "screen_task", "", error=str(exc))
    if target is None:
        return ExecResult(False, False, outcome.FAILED, "screen_task", "", error="Target element not found.")

    if isinstance(cmd, TypeCmd) and target.protected:
        if not confirmed_credentials:
            return ExecResult(
                False,
                False,
                outcome.FAILED,
                "type",
                "",
                error="Typing into a protected credential field requires explicit human confirmation.",
            )
        if user_watcher is not None:
            user_watcher.mark_synthetic()
        ok, strat = backend.drive_type(obs, target, cmd.text)
        if not ok:
            return ExecResult(False, False, outcome.FAILED, "type", "", error=strat, strategy=strat)
        if settle_s > 0:
            time.sleep(settle_s)
        after = backend.reobserve(obs.snap.hwnd, obs.snap.app_name)
        # Never read back, log, or register undo for protected credential values.
        return ExecResult(
            True,
            False,
            outcome.UNVERIFIED,
            "type",
            f"Typed credential into protected element #{target.eid} after confirmation; value not read back.",
            strategy=strat,
            after_obs=after,
            undo_registered=False,
        )

    # Build ordered attempt strategies (background UIA first; drive_mode only as fallback).
    strategies: list[tuple[str, Callable[[], tuple[bool, str]]]] = []
    if isinstance(cmd, ClickCmd):
        if "invoke" in target.patterns:
            strategies.append(("uia_invoke", lambda: backend.invoke(obs, target)))
        if "toggle" in target.patterns:
            strategies.append(("uia_toggle", lambda: backend.toggle(obs, target)))
        if "selection_item" in target.patterns:
            strategies.append(("uia_select", lambda: backend.select(obs, target)))
        if not strategies:
            strategies.append(("uia_invoke", lambda: backend.invoke(obs, target)))
        if drive_mode:
            strategies.append(("sendinput_click", lambda: backend.drive_click(obs, target)))
    elif isinstance(cmd, TypeCmd):
        strategies.append(("uia_value", lambda: backend.set_value(obs, target, cmd.text)))
        if drive_mode:
            strategies.append(("sendinput_type", lambda: backend.drive_type(obs, target, cmd.text)))
    elif isinstance(cmd, ScrollCmd):
        strategies.append(("uia_scroll", lambda: backend.scroll(obs, target, cmd.dx, cmd.dy)))
    elif isinstance(cmd, FocusCmd):
        strategies.append(("uia_focus", lambda: backend.focus(obs, target)))

    last_err = "no_strategy"
    last_strat = ""
    last_after: Optional[Observation] = None
    retried = False
    total_act_ms = 0.0
    total_verify_ms = 0.0
    max_attempts = 2
    for attempt in range(max_attempts):
        if stop_event is not None and stop_event.is_set():
            return ExecResult(False, False, outcome.FAILED, "screen_task", "", error="Stopped by kill switch.", act_ms=total_act_ms, verify_ms=total_verify_ms)
        if backend.is_locked():
            return ExecResult(False, False, outcome.FAILED, "screen_task", "", error="Input lock (Face Lock) is active.", act_ms=total_act_ms, verify_ms=total_verify_ms)
        if attempt > 0:
            retried = True
        strat_idx = min(attempt, len(strategies) - 1)
        strat_name, fn = strategies[strat_idx]
        last_strat = strat_name
        if strat_name.startswith("sendinput_") and user_watcher is not None:
            user_watcher.mark_synthetic()
        _a0 = time.monotonic()
        ok, detail = fn()
        total_act_ms += (time.monotonic() - _a0) * 1000.0
        if not ok:
            last_err = detail
            continue
        _v0 = time.monotonic()
        if settle_s > 0:
            time.sleep(settle_s)
        after = backend.reobserve(obs.snap.hwnd, obs.snap.app_name)
        last_after = after
        verified, v_detail = _verify_change(cmd, obs, after, target, is_protected=False)
        total_verify_ms += (time.monotonic() - _v0) * 1000.0
        if verified:
            undo_ok = False
            if (
                isinstance(cmd, TypeCmd)
                and not target.protected
                and not skip_undo
                and target.value != cmd.text
            ):
                undo_ok = _register_type_undo(obs, target, target.value, backend)
            return ExecResult(
                True,
                True,
                outcome.DONE,
                type(cmd).__name__.removesuffix("Cmd").lower(),
                f"{strat_name} verified ({v_detail}).",
                strategy=strat_name,
                retried=retried,
                after_obs=after,
                undo_registered=undo_ok,
                act_ms=total_act_ms,
                verify_ms=total_verify_ms,
            )
        last_err = v_detail

    if last_after is not None:
        return ExecResult(
            True,
            False,
            outcome.UNVERIFIED,
            type(cmd).__name__.removesuffix("Cmd").lower(),
            f"Action attempted ({last_strat}) but not verified ({last_err}).",
            error=last_err,
            strategy=last_strat,
            retried=retried,
            after_obs=last_after,
            act_ms=total_act_ms,
            verify_ms=total_verify_ms,
        )
    return ExecResult(
        False,
        False,
        outcome.FAILED,
        type(cmd).__name__.removesuffix("Cmd").lower(),
        "",
        error=last_err,
        strategy=last_strat,
        retried=retried,
        act_ms=total_act_ms,
        verify_ms=total_verify_ms,
    )
