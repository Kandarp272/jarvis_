"""Unit tests for core.screen_agent.grammar (offline, pure logic)."""
from __future__ import annotations

import pytest

from core.screen_agent.grammar import (
    PROXIMITY_PX,
    AskCmd,
    ClickCmd,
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
    parse_command,
    validate_target,
)
from core.screen_agent.gate import ElementSnap


def _el(eid: int, left: int = 10, top: int = 20, width: int = 100, height: int = 30, **kw) -> ElementSnap:
    return ElementSnap(
        eid=eid,
        role=kw.get("role", "button"),
        name=kw.get("name", f"Item {eid}"),
        value=kw.get("value", ""),
        left=left,
        top=top,
        width=width,
        height=height,
        enabled=kw.get("enabled", True),
        focused=kw.get("focused", False),
        scrollable=kw.get("scrollable", False),
        protected=kw.get("protected", False),
    )


def test_parse_valid_commands():
    assert parse_command("click #3") == ClickCmd(eid=3)
    assert parse_command("click 50 35") == ClickCmd(x=50, y=35)
    assert parse_command('type #1 "hello \\"world\\" \\\\ ok"') == TypeCmd(eid=1, text='hello "world" \\ ok')
    assert parse_command("press Enter") == PressCmd(key="enter")
    assert parse_command("press Shift+Ctrl+a") == PressCmd(key="ctrl+shift+a")
    assert parse_command("scroll #2 0 -5") == ScrollCmd(eid=2, dx=0, dy=-5)
    assert parse_command('open "notepad"') == OpenCmd(app="notepad")
    assert parse_command("focus #4") == FocusCmd(eid=4)
    assert parse_command("wait 250") == WaitCmd(ms=250)
    assert parse_command('ask "Which item?"') == AskCmd(question="Which item?")
    assert parse_command('done "Search updated"') == DoneCmd(summary="Search updated")
    assert parse_command('fail "Element missing"') == FailCmd(reason="Element missing")


def test_parse_strips_outer_whitespace():
    assert parse_command("   click   #12   ") == ClickCmd(eid=12)
    assert parse_command('  type #1 "  keep spaces  "  ') == TypeCmd(eid=1, text="  keep spaces  ")


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "   ",
        "click #0",
        "click #-1",
        "click #1; rm -rf /",
        "click #1 && done \"x\"",
        "click #1\ndone \"x\"",
        "click #1\r\nclick #2",
        "click 10",
        "click 10 20 30",
        "click -5 20",
        "eval('1+1')",
        "__import__('os').system('calc')",
        'type #1 "unterminated',
        'type #1 "line1\nline2"',
        r'type #1 "sneaky\nenter"',
        r'type #1 "bad\xescape"',
        'type #1 "ok" extra',
        'type #1 ""',
        "press rm_rf",
        "press ctrl+alt+shift+win+a",
        "press ctrl+ctrl+a",
        "press enter;tab",
        "scroll #1 0 999",
        "scroll #1 -21 0",
        "scroll #1 0 0",
        "wait 10",
        "wait 60000",
        "wait -100",
        'open ""',
        'open "app\x00name"',
        'ask ""',
        'done ""',
        'fail ""',
        'click #1 #2',
        "exec \"whoami\"",
        '```click #1```',
    ],
)
def test_parse_rejects_adversarial_inputs(bad: str):
    with pytest.raises(GrammarError):
        parse_command(bad)


def test_parse_unicode_text_for_multilingual_ui():
    cmd = parse_command('type #1 "नमस्ते दुनिया"')
    assert cmd == TypeCmd(eid=1, text="नमस्ते दुनिया")
    assert format_command(cmd) == 'type #1 "नमस्ते दुनिया"'


def test_validate_target_element_id_and_proximity():
    els = [_el(1, 100, 100, 80, 40)]

    assert validate_target(ClickCmd(eid=1), els) == els[0]
    with pytest.raises(GrammarError, match="Unknown element"):
        validate_target(ClickCmd(eid=99), els)

    # Inside element rect -> valid
    assert validate_target(ClickCmd(x=120, y=115), els) == els[0]
    # Exactly at PROXIMITY_PX outside -> valid
    assert validate_target(ClickCmd(x=100 - PROXIMITY_PX, y=115), els) == els[0]
    # Beyond PROXIMITY_PX -> rejected
    with pytest.raises(GrammarError, match="proximity"):
        validate_target(ClickCmd(x=100 - PROXIMITY_PX - 1, y=115), els)
    with pytest.raises(GrammarError, match="proximity"):
        validate_target(ClickCmd(x=500, y=500), els)


def test_format_command_redacts_secret_text():
    cmd = TypeCmd(eid=2, text="hunter2!")
    assert "hunter2!" not in format_command(cmd, redact_text=True)
    assert "<REDACTED>" in format_command(cmd, redact_text=True)
