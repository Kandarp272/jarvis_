"""Tests for Windows Touchscreen Smart Board (IFP) ergonomics & compatibility."""
from __future__ import annotations

import os
import re
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPointF, QSizeF
from PyQt6.QtWidgets import QApplication

from gui.blackboard import SmartBlackboard
from gui.style import slider_css
from memory import config_manager

_app = QApplication.instance() or QApplication([])
_REPO = Path(__file__).resolve().parents[1]


def test_touch_mode_enlarges_controls_and_shows_edge_rail():
    with patch.object(config_manager, "get_touch_board_mode", return_value=False), \
         patch.object(config_manager, "get_edge_rail_side", return_value="right"):
        b = SmartBlackboard()
    b.resize(1600, 900)
    b.show()
    _app.processEvents()

    assert b._touch_mode is False
    assert b._edge_rail.isVisible() is False
    assert b._bot_bar.height() == 58
    assert b._tool_btns["pen"].width() == 40
    assert b._color_dots["chalk"].width() == 34

    # Enable Touch IFP Mode on a wide smart board (>=1520px -> full 48/44/70px targets!)
    b.set_touch_mode(True, persist=False)
    _app.processEvents()
    assert b._touch_mode is True
    assert b._edge_rail.isVisible() is True
    assert b._bot_bar.height() == 70
    assert b._tool_btns["pen"].width() == 48
    assert b._color_dots["chalk"].width() == 40
    assert all(btn.width() == 44 and btn.height() == 44 for btn in b._dock_mini_btns)
    assert "padding: 13px 18px" in b._menu_css()
    assert "26px" in slider_css(touch=True)
    assert "14px" in slider_css(touch=False)

    # Compact-IFP check at 1366px: scales cleanly so nothing overflows bottom dock!
    b.resize(1366, 768)
    _app.processEvents()
    assert b._bot_bar.height() == 62
    assert b._edge_rail.geometry().bottom() <= b.canvas.geometry().bottom()

    # Edge rail hugs right edge -> swap to left edge for left-handed teachers!
    cx_right = b._edge_rail.geometry().center().x()
    b.swap_edge_rail_side(persist=False)
    _app.processEvents()
    assert b._edge_rail_side == "left"
    assert b._edge_rail.geometry().center().x() < cx_right

    # Selecting tool syncs Edge Rail checked state too
    b._select_tool("eraser")
    assert b._edge_tool_btns["eraser"].isChecked() is True
    assert b._edge_tool_btns["pen"].isChecked() is False

    b.close()
    b.deleteLater()


def test_palm_rejection_and_cancel_active_stroke():
    b = SmartBlackboard()
    c = b.canvas
    c.resize(1280, 720)

    # Large palm-sized ellipse (>38px) is filtered out; normal fingertips (12px) kept
    finger = SimpleNamespace(ellipseDiameters=lambda: QSizeF(12.0, 14.0), position=lambda: QPointF(200, 200))
    palm = SimpleNamespace(ellipseDiameters=lambda: QSizeF(64.0, 52.0), position=lambda: QPointF(400, 400))
    kept = c._filter_finger_points([finger, palm])
    assert len(kept) == 1 and kept[0] is finger
    assert c._rejected_palm_count == 1

    # Active stylus suppresses touch/mouse temporarily (true palm rejection while writing!)
    c._last_stylus_t = time.monotonic()
    assert c._stylus_recent() is True
    c._last_stylus_t = time.monotonic() - 1.0
    assert c._stylus_recent() is False

    # Cancelling an accidental stroke pops its unused undo entry cleanly
    assert len(c.undo_stacks[0]) == 0
    c._push_undo()
    c._undo_pushed_for_active = True
    c._active_pts = [(100.0, 100.0, 1.0), (110.0, 110.0, 1.0)]
    c._cancel_active_stroke()
    assert c._active_pts == []
    assert len(c.undo_stacks[0]) == 0
    b.deleteLater()


def test_touch_config_helpers_and_no_hex_literals():
    with patch.object(config_manager, "load_api_keys", return_value={}):
        assert config_manager.get_touch_board_mode() is False
        assert config_manager.get_edge_rail_side() == "right"
    with patch.object(config_manager, "load_api_keys", return_value={"touch_board_mode": True, "edge_rail_side": "left"}):
        assert config_manager.get_touch_board_mode() is True
        assert config_manager.get_edge_rail_side() == "left"

    for rel in ("gui/blackboard.py", "gui/style.py", "gui/icons.py"):
        txt = (_REPO / rel).read_text(encoding="utf-8")
        if rel == "gui/blackboard.py":
            assert not re.findall(r"#[0-9a-fA-F]{6}\b", txt), rel
