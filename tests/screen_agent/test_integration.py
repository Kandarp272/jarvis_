"""Offline integration tests for Phase 4 (screen_task, runner, confirm, sensors, loader)."""
from __future__ import annotations

from pathlib import Path
import threading
import time
from typing import Optional

from actions import screen_task as screen_task_mod
from core import confirm, inputlock, sensors, undo
from core.action_loader import discover_actions, strip_meta
from core.screen_agent.gate import ElementSnap, ObservationSnap
from core.screen_agent.observe import Observation
from core.screen_agent.planner import OfflineFakePlanner, build_step_prompt
from core.screen_agent.runner import ScreenTaskManager, scrub_text


class _DummyPlayer:
    def __init__(self) -> None:
        self.logs: list[str] = []
        self.says: list[str] = []

    def write_log(self, text: str) -> None:
        self.logs.append(text)

    def request_say(self, text: str) -> None:
        self.says.append(text)


def _obs(elements: list[ElementSnap], *, pid: int = 5000, digest: str = "d0", title: str = "Fixture") -> Observation:
    return Observation(
        snap=ObservationSnap(
            app_name="Fixture",
            window_title=title,
            pid=pid,
            hwnd=2001,
            executable="fixture_app.exe",
            elements=tuple(elements),
            digest=digest,
        ),
        elements=tuple(elements),
        target_rect=(100, 100, 400, 300),
        elements_digest=digest,
    )


class _ScriptedBackend:
    def __init__(self, obs_map: dict[str, Observation]):
        self._obs_map = obs_map
        self.cur = "start"
        self.invoked: list[str] = []
        self.typed: list[tuple[int, str]] = []
        self.locked = False

    def is_locked(self) -> bool:
        return self.locked

    def is_own_pid(self, pid: int) -> bool:
        return pid == 999

    def is_elevated(self, pid: int) -> bool:
        return False

    def reobserve(self, hwnd: int, app_hint: str) -> Optional[Observation]:
        return self._obs_map[self.cur]

    def invoke(self, obs: Observation, el: ElementSnap) -> tuple[bool, str]:
        self.invoked.append(el.name)
        if el.name == "Search":
            self.cur = "searched"
        elif el.name == "Send":
            self.cur = "sent"
        elif el.name == "Delete":
            self.cur = "deleted"
        return True, "uia_invoke"

    def toggle(self, obs, el):
        return False, "none"

    def select(self, obs, el):
        return False, "none"

    def set_value(self, obs: Observation, el: ElementSnap, text: str) -> tuple[bool, str]:
        self.typed.append((el.eid, text))
        self.cur = "typed"
        return True, "uia_value"

    def scroll(self, obs, el, dx, dy):
        return True, "uia_scroll"

    def focus(self, obs, el):
        return True, "uia_focus"

    def drive_click(self, obs, el):
        return False, "disabled"

    def drive_type(self, obs, el, text):
        self.typed.append((el.eid, text))
        return True, "sendinput_unicode"

    def drive_press(self, obs, key):
        return False, "disabled"

    def open_app(self, app_name):
        return True, "open_app"


def test_action_loader_discovers_screen_task_with_brief():
    root = Path(__file__).resolve().parent.parent.parent
    reg = discover_actions(root / "actions")
    decls = reg.get_tool_declarations()
    match = [d for d in decls if d["name"] == "screen_task"]
    assert len(match) == 1
    decl = match[0]
    assert decl.get("tier") == "core"
    assert isinstance(decl.get("brief"), str) and decl["brief"]
    stripped = strip_meta([decl])[0]
    assert "brief" not in stripped and "tier" not in stripped and "approval" not in stripped
    assert stripped["parameters"]["type"] == "OBJECT"


def test_tool_refuses_non_windows_and_input_lock(monkeypatch):
    monkeypatch.setattr(screen_task_mod.sys, "platform", "linux")
    res_linux = screen_task_mod.screen_task({"action": "start", "goal": "Open app"})
    assert "status=failed" in res_linux
    assert "linux" in res_linux

    monkeypatch.setattr(screen_task_mod.sys, "platform", "darwin")
    res_mac = screen_task_mod.screen_task({"action": "start", "goal": "Open app"})
    assert "status=failed" in res_mac
    assert "darwin" in res_mac

    monkeypatch.setattr(screen_task_mod.sys, "platform", "win32")
    monkeypatch.setattr(inputlock, "held", lambda: True)
    res_lock = screen_task_mod.screen_task({"action": "start", "goal": "Open app"})
    assert "status=failed" in res_lock
    assert "lock" in res_lock.lower()


def test_runner_full_loop_verified_and_honest_downgrade(tmp_path):
    e_in_0 = ElementSnap(eid=1, role="edit", name="Search query", value="", patterns=("value",))
    e_in_1 = ElementSnap(eid=1, role="edit", name="Search query", value="Cats", patterns=("value",))
    e_btn = ElementSnap(eid=2, role="button", name="Search", patterns=("invoke",))
    e_res = ElementSnap(eid=3, role="text", name="status=searched:Cats")

    obs_map = {
        "start": _obs([e_in_0, e_btn], digest="d0"),
        "typed": _obs([e_in_1, e_btn], digest="d1"),
        "searched": _obs([e_in_1, e_btn, e_res], digest="d2"),
    }
    be = _ScriptedBackend(obs_map)
    undo.clear()
    mgr = ScreenTaskManager()
    planner = OfflineFakePlanner(['type #1 "Cats"', "click #2", 'done "Filtered results for Cats"'])
    res = mgr.run_sync(
        "Search for Cats",
        planner=planner,
        backend=be,
        observe_fn=lambda h, hw, ph: obs_map[be.cur],
        confirm_fn=lambda d, c, ev: False,
        lock_fn=lambda: False,
        platform_name="win32",
        log_dir=tmp_path / "runs",
        checkpoint_dir=tmp_path / "cp",
        settle_s=0.0,
    )
    assert res.status == "done" and res.verified is True
    assert res.verified_actions == 2
    assert undo.can_undo() is True
    assert (tmp_path / "runs" / f"{res.task_id}.jsonl").is_file()
    assert res.first_action_ms is not None

    # Planner claiming done with zero verified actions MUST downgrade to unverified
    res2 = mgr.run_sync(
        "Check screen",
        planner=OfflineFakePlanner(['done "Already done"']),
        backend=be,
        observe_fn=lambda h, hw, ph: obs_map["start"],
        confirm_fn=lambda d, c, ev: False,
        lock_fn=lambda: False,
        platform_name="win32",
        log_dir=tmp_path / "runs",
        checkpoint_dir=tmp_path / "cp",
        settle_s=0.0,
    )
    assert res2.status == "unverified" and res2.verified is False
    assert "status=unverified" in res2.outcome_text


def test_runner_blocks_gated_delete_when_unconfirmed_and_runs_when_confirmed(tmp_path):
    del_btn = ElementSnap(eid=1, role="button", name="Delete", patterns=("invoke",))
    obs_map = {
        "start": _obs([del_btn], digest="d0"),
        "deleted": _obs([del_btn, ElementSnap(eid=2, role="text", name="deleted")], digest="d1"),
    }
    be_deny = _ScriptedBackend(obs_map)
    mgr = ScreenTaskManager()
    r_deny = mgr.run_sync(
        "Delete item",
        planner=OfflineFakePlanner(["click #1", 'done "Deleted"']),
        backend=be_deny,
        observe_fn=lambda h, hw, ph: obs_map[be_deny.cur],
        confirm_fn=lambda d, c, ev: False,
        lock_fn=lambda: False,
        platform_name="win32",
        log_dir=tmp_path / "runs",
        checkpoint_dir=tmp_path / "cp",
        settle_s=0.0,
    )
    assert r_deny.status == "failed"
    assert r_deny.gated_denied == 1
    assert be_deny.invoked == []

    # Confirmed path executes
    be_ok = _ScriptedBackend(obs_map)
    r_ok = mgr.run_sync(
        "Delete item",
        planner=OfflineFakePlanner(["click #1", 'done "Deleted"']),
        backend=be_ok,
        observe_fn=lambda h, hw, ph: obs_map[be_ok.cur],
        confirm_fn=lambda d, c, ev: True,
        lock_fn=lambda: False,
        platform_name="win32",
        log_dir=tmp_path / "runs",
        checkpoint_dir=tmp_path / "cp",
        settle_s=0.0,
    )
    assert r_ok.status == "done"
    assert r_ok.gated_confirmed == 1
    assert be_ok.invoked == ["Delete"]


def test_runner_budget_exhaustion_runs_summary_and_returns_unverified(tmp_path):
    btn = ElementSnap(eid=1, role="button", name="Next", patterns=("invoke",))
    obs_map = {"start": _obs([btn], digest="d0")}
    be = _ScriptedBackend(obs_map)
    mgr = ScreenTaskManager()
    res = mgr.run_sync(
        "Click forever",
        max_steps=2,
        planner=OfflineFakePlanner(["wait 50", "wait 50", "wait 50"]),
        backend=be,
        observe_fn=lambda h, hw, ph: obs_map["start"],
        confirm_fn=lambda d, c, ev: False,
        lock_fn=lambda: False,
        platform_name="win32",
        log_dir=tmp_path / "runs",
        checkpoint_dir=tmp_path / "cp",
        settle_s=0.0,
    )
    assert res.status == "unverified"
    assert res.steps_taken == 2
    assert "budget" in res.summary.lower()


def test_confirm_bridge_with_real_core_confirm_cancel_and_accept():
    from core.screen_agent.gate import GateDecision
    from core.screen_agent.runner import request_human_confirm

    shown: list[tuple[str, str]] = []
    confirm.bind(show=lambda t, d: shown.append((t, d)), hide=lambda: None, log=None)
    dec = GateDecision("confirm", "delete", "Deletes row")

    # Cancel path
    ev = threading.Event()
    out: list[bool] = []
    t = threading.Thread(target=lambda: out.append(request_human_confirm(dec, "click #1", ev, timeout_s=5.0)))
    t.start()
    deadline = time.monotonic() + 2.0
    while not shown and time.monotonic() < deadline:
        time.sleep(0.02)
    assert shown
    confirm.resolve(False)
    t.join(timeout=2.0)
    assert out == [False]

    # Accept path
    shown.clear()
    out.clear()
    t2 = threading.Thread(target=lambda: out.append(request_human_confirm(dec, "click #1", ev, timeout_s=5.0)))
    t2.start()
    deadline = time.monotonic() + 2.0
    while not shown and time.monotonic() < deadline:
        time.sleep(0.02)
    assert shown
    confirm.resolve(True)
    t2.join(timeout=2.0)
    assert out == [True]


def test_sensors_registered_and_cleared_and_secret_scrubbing(tmp_path):
    events: list[dict] = []
    sensors.subscribe(lambda: events.append(sensors.active()))
    btn = ElementSnap(eid=1, role="button", name="Search", patterns=("invoke",))
    obs_map = {"start": _obs([btn], digest="d0")}
    be = _ScriptedBackend(obs_map)
    mgr = ScreenTaskManager()
    mgr.run_sync(
        "Say hello",
        planner=OfflineFakePlanner(['ask "Which item?"']),
        backend=be,
        observe_fn=lambda h, hw, ph: obs_map["start"],
        confirm_fn=lambda d, c, ev: False,
        lock_fn=lambda: False,
        platform_name="win32",
        log_dir=tmp_path / "runs",
        checkpoint_dir=tmp_path / "cp",
        settle_s=0.0,
    )
    assert "screen" not in sensors.active()
    assert any("screen" in e for e in events)
    assert "AIza" not in scrub_text("bad AIzaSyFakeKeyValue1234567890123456", [])
    assert "MY_SUPER_SECRET_KEY" not in scrub_text("err MY_SUPER_SECRET_KEY here", ["MY_SUPER_SECRET_KEY"])


def test_prompt_has_no_hardcoded_english_ui_labels():
    el = ElementSnap(eid=1, role="button", name="खोजें")
    prompt = build_step_prompt("कैट्स खोजो", _obs([el]), [], remaining_steps=5, remaining_seconds=60)
    assert "<<<UNTRUSTED source=screen>>>" in prompt
    assert "खोजें" in prompt
    # Planner rules describe shapes, not hardcoded app button names like Search/Delete/Send
    rules_part = prompt.split("Goal:")[0]
    for banned in ("Search", "Delete", "Submit", "Pay Now", "OK button"):
        assert banned not in rules_part
