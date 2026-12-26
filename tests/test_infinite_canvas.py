"""Tests for Smart Blackboard true infinite edge-to-edge writable canvas."""
from __future__ import annotations

import os
import re
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtCore import QPointF
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QApplication

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_infinite_canvas_zero_blank_margins_when_zoomed_out_and_panned(qapp):
    from gui.blackboard import SmartBlackboard, _bg_colors

    board = SmartBlackboard()
    board.resize(1366, 768)
    board.show()
    qapp.processEvents()

    c = board.canvas
    c.bg_mode = "grid"
    c.zoom = 0.25
    c.pan_x = 900.0
    c.pan_y = 650.0
    c.invalidate_cache()
    qapp.processEvents()

    pm = c._ensure_cache()
    img = pm.toImage()
    bg_c, _ln, _light = _bg_colors(c.bg_mode, c.custom_bg_rgb)
    # Every corner pixel inside the viewport must be board background (never dead C.PANEL frame)
    for x, y in ((20, 20), (img.width() - 20, 20), (20, img.height() - 20), (img.width() - 20, img.height() - 20)):
        px = img.pixelColor(x, y)
        # Allow faint grid line tint on top of bg, reject dark C.PANEL border mismatch
        dist = abs(px.red() - bg_c.red()) + abs(px.green() - bg_c.green()) + abs(px.blue() - bg_c.blue())
        assert dist < 90, f"Dead margin pixel at ({x},{y}): got {px.getRgb()}, expected near {bg_c.getRgb()}"
    board.close()


def test_infinite_canvas_unbounded_negative_writing_and_content_bounds(qapp, tmp_path):
    from gui.blackboard import SmartBlackboard

    board = SmartBlackboard()
    board.resize(1280, 720)
    board.show()
    qapp.processEvents()
    c = board.canvas

    # Write far outside default 0..1600 x 0..900 (both negative and positive)
    c.page["strokes"].append({"pts": [(-900.0, -450.0, 1.0), (-600.0, -300.0, 1.0)], "color": "chalk", "width": 5.0, "alpha": 1.0, "brush": "pen"})
    c.page["strokes"].append({"pts": [(2200.0, 1300.0, 1.0), (2500.0, 1450.0, 1.0)], "color": "blue", "width": 5.0, "alpha": 1.0, "brush": "pen"})
    c.add_text_card("Far negative note", x=-850.0, y=-200.0, handwritten=True)

    assert any(float(t["x"]) == -850.0 for t in c.page["texts"])
    bounds = c.page_content_bounds(c.page, pad=64.0)
    assert bounds.left() < -900.0
    assert bounds.top() < -450.0
    assert bounds.right() > 2500.0
    assert bounds.bottom() > 1450.0

    # fit_content brings BOTH far strokes cleanly inside visible_world_rect
    c.fit_content()
    qapp.processEvents()
    vr = c.visible_world_rect()
    assert vr.left() <= -900.0 and vr.right() >= 2500.0
    assert vr.top() <= -450.0 and vr.bottom() >= 1450.0
    assert board._zoom_btn.text() == f"{int(round(c.zoom * 100))}%"

    # PDF export covers full unbounded page cleanly
    pdf_out = tmp_path / "infinite_bounds.pdf"
    assert c.export_pdf(pdf_out)
    assert pdf_out.is_file() and pdf_out.stat().st_size > 1500
    board.close()


def test_infinite_canvas_zoom_range_and_cursor_anchor(qapp):
    from PyQt6.QtCore import QPoint
    from PyQt6.QtGui import QWheelEvent
    from gui.blackboard import SmartBlackboard, _MIN_ZOOM, _MAX_ZOOM

    board = SmartBlackboard()
    board.resize(1280, 720)
    board.show()
    qapp.processEvents()
    c = board.canvas

    c.zoom_by(0.01)
    assert c.zoom == pytest.approx(_MIN_ZOOM)
    c.zoom_by(100.0)
    assert c.zoom == pytest.approx(_MAX_ZOOM)

    c.reset_view()
    anchor = QPointF(300.0, 220.0)
    before = c._to_world(anchor)
    ev = QWheelEvent(
        anchor, anchor, QPoint(0, 0), QPoint(0, 120),
        QApplication.mouseButtons(), QApplication.keyboardModifiers(),
        qapp.platformName() and __import__("PyQt6.QtCore", fromlist=["Qt"]).Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    c.wheelEvent(ev)
    after = c._to_world(anchor)
    assert abs(before[0] - after[0]) < 1.5
    assert abs(before[1] - after[1]) < 1.5
    board.close()


def test_blackboard_still_zero_hex_literals():
    src = (REPO / "gui" / "blackboard.py").read_text(encoding="utf-8")
    assert not re.search(r"#[0-9a-fA-F]{6}\b", src)
