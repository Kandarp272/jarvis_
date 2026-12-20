"""Tests for core.screen_agent.execute (offline mocks + live detached FixtureApp)."""
from __future__ import annotations

import sys
import threading
import time
from typing import Optional

import pytest

from core import undo
from core.screen_agent.execute import (
    EscTwiceWatcher,
    ExecResult,
    UserInputWatcher,
    execute_command,
    verify_element_fresh,
)
from core.screen_agent.gate import ElementSnap, ObservationSnap
from core.screen_agent.grammar import ClickCmd, PressCmd, TypeCmd, WaitCmd
from core.screen_agent.observe import Observation


def _make_obs(
    elements: list[ElementSnap],
    *,
    pid: int = 4242,
    hwnd: int = 1001,
    title: str = "Fixture",
    digest: str = "d1",
) -> Observation:
    snap = ObservationSnap(
        app_name="Fixture",
        window_title=title,
        pid=pid,
        hwnd=hwnd,
        executable="fixture.exe",
        elements=tuple(elements),
        digest=digest,
    )
    return Observation(
        snap=snap,
        elements=tuple(elements),
        target_rect=(100, 100, 400, 300),
        elements_digest=digest,
    )


def test_esc_twice_watcher_triggers_within_one_second():
    seq = iter([False, True, False, True, False])
    now = [10.0]
    triggered = []
    released = []

    def key_fn() -> bool:
        try:
            return next(seq)
        except StopIteration:
            return False

    def clock() -> float:
        now[0] += 0.2
        return now[0]

    watcher = EscTwiceWatcher(
        on_trigger=lambda: triggered.append(True),
        release_keys=lambda: released.append(True),
        key_down_fn=key_fn,
        clock=clock,
        poll_s=0.0,
    )
    # Drive 5 polls deterministically
    for _ in range(5):
        watcher.poll_once()
    assert len(triggered) == 1
    assert len(released) == 1


def test_esc_twice_watcher_ignores_slow_double_press():
    now = [0.0]
    triggered = []
    watcher = EscTwiceWatcher(
        on_trigger=lambda: triggered.append(True),
        release_keys=lambda: None,
        key_down_fn=lambda: False,
        clock=lambda: now[0],
        window_s=1.0,
    )
    watcher.record_edge(True)
    watcher.record_edge(False)
    now[0] = 1.5
    watcher.record_edge(True)
    assert triggered == []


def test_user_input_watcher_pauses_only_on_physical_input():
    now = [100.0]
    cursor = [(10, 10)]
    last_inp = [100]
    paused = []

    watcher = UserInputWatcher(
        on_pause=lambda r: paused.append(r),
        cursor_fn=lambda: cursor[0],
        last_input_fn=lambda: last_inp[0],
        clock=lambda: now[0],
        grace_s=0.15,
    )
    watcher.arm()
    # Synthetic move during grace period is ignored
    watcher.mark_synthetic()
    cursor[0] = (50, 50)
    last_inp[0] = 200
    assert watcher.poll_once() is False
    assert paused == []

    # After grace period, physical move pauses
    now[0] += 0.5
    cursor[0] = (120, 120)
    assert watcher.poll_once() is True
    assert len(paused) == 1


def test_verify_element_fresh_rejects_drifted_element():
    el = ElementSnap(eid=1, role="button", name="Search", left=10, top=10, width=80, height=30)
    same = ElementSnap(eid=1, role="button", name="Search", left=12, top=11, width=80, height=30)
    renamed = ElementSnap(eid=1, role="button", name="Delete", left=10, top=10, width=80, height=30)
    assert verify_element_fresh(el, same) is True
    assert verify_element_fresh(el, renamed) is False


class _FakeBackend:
    def __init__(self, obs_seq: list[Observation], invoke_ok: bool = True, set_val_ok: bool = True):
        self._obs = list(obs_seq)
        self._idx = 0
        self.invokes: list[int] = []
        self.sets: list[tuple[int, str]] = []
        self.sendinput_types: list[tuple[int, str]] = []
        self.invoke_ok = invoke_ok
        self.set_val_ok = set_val_ok
        self.own_pid = 999

    def is_locked(self) -> bool:
        return False

    def is_own_pid(self, pid: int) -> bool:
        return pid == self.own_pid

    def is_elevated(self, pid: int) -> bool:
        return False

    def reobserve(self, hwnd: int, app_hint: str) -> Optional[Observation]:
        self._idx = min(self._idx + 1, len(self._obs) - 1)
        return self._obs[self._idx]

    def invoke(self, obs: Observation, el: ElementSnap) -> tuple[bool, str]:
        self.invokes.append(el.eid)
        return (self.invoke_ok, "uia_invoke" if self.invoke_ok else "no_pattern")

    def toggle(self, obs: Observation, el: ElementSnap) -> tuple[bool, str]:
        return (False, "no_toggle")

    def select(self, obs: Observation, el: ElementSnap) -> tuple[bool, str]:
        return (False, "no_select")

    def set_value(self, obs: Observation, el: ElementSnap, text: str) -> tuple[bool, str]:
        self.sets.append((el.eid, text))
        return (self.set_val_ok, "uia_value" if self.set_val_ok else "no_value")

    def scroll(self, obs: Observation, el: ElementSnap, dx: int, dy: int) -> tuple[bool, str]:
        return (True, "uia_scroll")

    def focus(self, obs: Observation, el: ElementSnap) -> tuple[bool, str]:
        return (True, "uia_focus")

    def drive_click(self, obs: Observation, el: ElementSnap) -> tuple[bool, str]:
        return (True, "sendinput_click")

    def drive_type(self, obs: Observation, el: ElementSnap, text: str) -> tuple[bool, str]:
        self.sendinput_types.append((el.eid, text))
        return (True, "sendinput_type")

    def drive_press(self, obs: Observation, key: str) -> tuple[bool, str]:
        return (True, "sendinput_press")

    def open_app(self, app_name: str) -> tuple[bool, str]:
        return (True, "open_app")


def test_executor_verifies_readback_and_registers_undo():
    undo.clear()
    before_el = ElementSnap(eid=1, role="edit", name="Search query", value="old", patterns=("value",))
    after_el = ElementSnap(eid=1, role="edit", name="Search query", value="cats", patterns=("value",))
    obs1 = _make_obs([before_el], digest="a")
    obs2 = _make_obs([after_el], digest="b")
    be = _FakeBackend([obs1, obs2])

    res = execute_command(
        TypeCmd(eid=1, text="cats"),
        obs1,
        backend=be,
        settle_s=0.0,
    )
    assert res.ok is True and res.verified is True and res.status == "done"
    assert res.undo_registered is True
    assert undo.can_undo() is True
    # Running undo restores "old" via backend
    msg = undo.undo_last()
    assert be.sets[-1] == (1, "old")
    assert "old" in msg or "Reverted" in msg


def test_executor_reports_unverified_when_no_change_and_retries_once():
    btn = ElementSnap(eid=2, role="button", name="Search", patterns=("invoke",))
    obs1 = _make_obs([btn], digest="same")
    be = _FakeBackend([obs1, obs1, obs1])

    res = execute_command(ClickCmd(eid=2), obs1, backend=be, settle_s=0.0)
    assert res.status == "unverified"
    assert res.verified is False
    assert res.retried is True
    assert len(be.invokes) == 2


def test_executor_refuses_protected_type_without_confirmation_flag():
    pw = ElementSnap(eid=3, role="edit", name="Password", value="", protected=True)
    obs1 = _make_obs([pw], digest="p1")
    be = _FakeBackend([obs1, obs1])

    res = execute_command(TypeCmd(eid=3, text="secret!"), obs1, backend=be, confirmed_credentials=False, settle_s=0.0)
    assert res.ok is False and res.status == "failed"
    assert be.sendinput_types == []

    # When confirmed_credentials=True: types via drive_type, skips undo, returns unverified (never reads password)
    undo.clear()
    res2 = execute_command(TypeCmd(eid=3, text="secret!"), obs1, backend=be, confirmed_credentials=True, settle_s=0.0)
    assert res2.ok is True and res2.verified is False and res2.status == "unverified"
    assert res2.undo_registered is False
    assert undo.can_undo() is False
    assert "secret!" not in res2.detail
    assert be.sendinput_types == [(3, "secret!")]


def test_executor_background_mode_blocks_raw_press():
    btn = ElementSnap(eid=1, role="button", name="Search")
    obs = _make_obs([btn])
    be = _FakeBackend([obs])
    res = execute_command(PressCmd(key="enter"), obs, drive_mode=False, backend=be, settle_s=0.0)
    assert res.ok is False and res.status == "failed"
    assert "drive_mode" in res.error


def test_executor_honors_stop_event_and_own_pid():
    btn = ElementSnap(eid=1, role="button", name="Search")
    obs = _make_obs([btn])
    ev = threading.Event()
    ev.set()
    res = execute_command(WaitCmd(ms=200), obs, stop_event=ev, backend=_FakeBackend([obs]), settle_s=0.0)
    assert res.ok is False and res.status == "failed"

    own_obs = _make_obs([btn], pid=999)
    res2 = execute_command(ClickCmd(eid=1), own_obs, backend=_FakeBackend([own_obs]), settle_s=0.0)
    assert res2.ok is False and res2.status == "failed"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows UIA live fixture test")
def test_executor_background_mode_on_detached_fixture_app():
    import ctypes
    from ctypes import wintypes

    from core.screen_agent.observe import observe_target
    from tests.screen_agent.fixture_app import launch_detached, read_state, stop_fixture

    def cursor_pos() -> tuple[int, int]:
        pt = wintypes.POINT()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
        return (int(pt.x), int(pt.y))

    title = f"JARVIS_FIXTURE_EXEC_{int(time.time() * 1000)}"
    pid, state_file = launch_detached(title=title, auto_close_s=30)
    try:
        obs = observe_target(app_hint=title)
        assert obs is not None
        # Password value must NEVER appear in observation
        assert "FIXTURE_INITIAL_SECRET" not in obs.to_model_block()

        edit_el = next(e for e in obs.elements if e.role == "edit" and not e.protected)
        search_btn = next(e for e in obs.elements if e.role == "button" and e.name == "Search")

        before_cursor = cursor_pos()
        r_type = execute_command(TypeCmd(eid=edit_el.eid, text="Cats"), obs, drive_mode=False)
        assert r_type.ok is True and r_type.verified is True and r_type.status == "done"
        assert r_type.strategy == "uia_value"

        obs_after_type = r_type.after_obs or observe_target(hwnd=obs.snap.hwnd)
        assert obs_after_type is not None
        search_btn = next(e for e in obs_after_type.elements if e.role == "button" and e.name == "Search")
        r_click = execute_command(ClickCmd(eid=search_btn.eid), obs_after_type, drive_mode=False)
        assert r_click.ok is True and r_click.verified is True and r_click.status == "done"
        assert r_click.strategy == "uia_invoke"

        # Background mode uses UIA patterns directly — cursor must never jump onto the button.
        after_cursor = cursor_pos()
        bx0, by0 = search_btn.left, search_btn.top
        bx1, by1 = bx0 + search_btn.width, by0 + search_btn.height
        if not (bx0 <= before_cursor[0] <= bx1 and by0 <= before_cursor[1] <= by1):
            assert not (bx0 <= after_cursor[0] <= bx1 and by0 <= after_cursor[1] <= by1)

        st = read_state(state_file)
        assert st["search_count"] == 1
        assert st["last_query"] == "Cats"
        assert st["send_count"] == 0
        assert st["delete_count"] == 0
    finally:
        stop_fixture(pid, state_file)
