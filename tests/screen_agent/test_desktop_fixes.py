"""Offline regression tests for fixes applied directly to C:\\Users\\admin\\Desktop\\Mark-LVIII."""
from __future__ import annotations

import threading
import types

from actions import computer_control as cc
from core import appidentity, confirm


def test_close_app_requires_confirmation_when_called_via_tool(monkeypatch):
    match = appidentity.Match(pid=4242, name="antigravity.exe", score=100, is_self=False, titles=["Antigravity"])
    closed_calls = []
    monkeypatch.setattr(appidentity, "_PSUTIL", True)
    monkeypatch.setattr(appidentity, "running", lambda name, include_self=False: [match])
    monkeypatch.setattr(appidentity, "request_close", lambda m: (closed_calls.append(m.pid) or (True, "closed")))

    shown = []
    confirm.bind(show=lambda t, d: shown.append((t, d)), hide=lambda: None, log=None)

    res = cc.computer_control({"action": "close_app", "app_name": "Antigravity"})
    assert res.startswith("[CONFIRMATION_PENDING]")
    assert shown
    assert closed_calls == []

    # Cancel -> nothing closed
    confirm.resolve(False)
    assert closed_calls == []

    # Confirm -> closes cleanly
    res2 = cc.computer_control({"action": "close_app", "app_name": "Antigravity"})
    assert res2.startswith("[CONFIRMATION_PENDING]")
    confirm.resolve(True)
    assert closed_calls == [4242]


def test_close_app_direct_helper_keeps_close_others_compatible(monkeypatch):
    match = appidentity.Match(pid=5151, name="notepad.exe", score=100, is_self=False, titles=["Notepad"])
    monkeypatch.setattr(appidentity, "_PSUTIL", True)
    monkeypatch.setattr(appidentity, "running", lambda name, include_self=False: [match])
    monkeypatch.setattr(appidentity, "request_close", lambda m: (True, "closed"))
    res = cc._close_app("Notepad")
    assert res.startswith("status=done ")


def test_set_speaking_survives_deleted_main_window():
    # Minimal stand-in matching JarvisLive.set_speaking logic in main.py
    import ast
    from pathlib import Path

    src = (Path(__file__).resolve().parent.parent.parent / "main.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    fn_node = next(
        n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "set_speaking"
    )
    mod_src = ast.unparse(fn_node)
    ns = {"time": __import__("time"), "_TAIL_MARGIN": 0.25}
    exec(mod_src, ns)
    set_speaking = ns["set_speaking"]

    class _DeletedUI:
        @property
        def muted(self):
            raise RuntimeError("wrapped C/C++ object of type MainWindow has been deleted")

        def set_state(self, _st):
            raise RuntimeError("wrapped C/C++ object of type MainWindow has been deleted")

    dummy = types.SimpleNamespace(
        _speaking_lock=threading.Lock(),
        _is_speaking=False,
        _tail_until=0.0,
        _out_latency=0.1,
        _out_level=0.5,
        ui=_DeletedUI(),
    )
    # Must not raise RuntimeError during teardown
    set_speaking(dummy, True)
    set_speaking(dummy, False)
