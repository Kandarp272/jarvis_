"""Tests for Smart Blackboard superpowers:
  - Lasso / Circle-to-Action selection, extract_region_png/text, HW region tagging
  - Magnetic Virtual Ruler (snap + rotation), Protractor (ray + stamp), Compass (true circle)
  - Split-Board Worked vs. Practice Mode (left lock guard, right-only clear with Undo)
  - Zero hardcoded hex literals across gui/board_instruments.py and gui/blackboard.py
"""
from __future__ import annotations

import math
import os
import re
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtCore import QRectF
from PyQt6.QtWidgets import QApplication

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_no_hex_literals_in_instruments_and_blackboard():
    for rel in ("gui/board_instruments.py", "gui/blackboard.py"):
        src = (REPO / rel).read_text(encoding="utf-8")
        assert not re.search(r"#[0-9a-fA-F]{6}\b", src), f"Hardcoded hex literal found in {rel}"


def test_ruler_protractor_compass_math_and_actions(qapp):
    from gui.blackboard import SmartBlackboard

    board = SmartBlackboard()
    board.resize(1366, 768)
    board.show()
    qapp.processEvents()
    c = board.canvas
    ins = c.instruments

    # Ruler snaps point onto top edge cleanly and computes cm distance
    board.toggle_instrument("ruler")
    assert ins.ruler.visible and board._inst_bar.isVisible()
    ins.ruler.cx, ins.ruler.cy, ins.ruler.angle_deg = 800.0, 500.0, 0.0
    snap = ins.ruler.snap_point(800.0, 456.0, tol_world=22.0)
    assert snap is not None
    sx, sy, cm, edge = snap
    assert edge == "top" and abs(sy - (500.0 - 38.0)) < 1e-3 and abs(cm - 8.0) < 1e-2

    # Magnetic angle snap hits exact 45°
    assert ins.begin_drag(800.0 + ins.ruler.half_l() - 22.0, 500.0)
    ins.drag_to(800.0 + 200.0, 500.0 + 195.0)
    ins.end_drag()
    assert ins.ruler.angle_deg == 45.0

    # Protractor sets angle ray and stamps shapes + arc + label
    board.toggle_instrument("protractor")
    assert ins.protractor.visible and board._inst_stamp_btn.isVisible()
    ins.protractor.cx, ins.protractor.cy, ins.protractor.angle_deg = 500.0, 500.0, 0.0
    ins.protractor.set_ray_from_world(500.0, 300.0)
    assert abs(ins.protractor.ray_deg - 90.0) < 1.0
    assert c.stamp_protractor_angle()
    assert any(t.get("text") == "90°" for t in c.page["texts"])

    # Compass draws true 72-segment closed circle matching radius
    board.toggle_instrument("compass")
    assert ins.compass.visible and board._inst_circle_btn.isVisible()
    ins.compass.cx, ins.compass.cy, ins.compass.radius = 900.0, 450.0, 120.0
    before_strokes = len(c.page["strokes"])
    assert c.draw_compass_circle()
    assert len(c.page["strokes"]) == before_strokes + 1
    c_pts = c.page["strokes"][-1]["pts"]
    assert len(c_pts) == 73
    for px, py, _ in c_pts:
        assert abs(math.hypot(px - 900.0, py - 450.0) - 120.0) < 0.5

    board.toggle_instrument("none")
    assert not ins.any_visible() and not board._inst_bar.isVisible()
    board.close()


def test_lasso_selection_extract_and_hw_tagging(qapp):
    from gui.blackboard import SmartBlackboard

    board = SmartBlackboard()
    board.resize(1366, 768)
    board.show()
    qapp.processEvents()
    c = board.canvas
    c.add_text_card("Solve: x^2 - 9 = 0", x=180.0, y=180.0, handwritten=True)

    sel = QRectF(140.0, 140.0, 420.0, 160.0)
    c._lasso_rect = sel
    txt = c.extract_region_text(sel)
    assert "x^2 - 9 = 0" in txt
    png = c.extract_region_png(sel)
    assert png.startswith(b"\x89PNG") and len(png) > 400

    c.lasso_selected.emit(sel, txt)
    qapp.processEvents()
    assert board._lasso_bar.isVisible()

    # Tag as HW adds persistent dashed HW region included in content bounds
    board._run_lasso_action("tag_hw")
    qapp.processEvents()
    assert not board._lasso_bar.isVisible()
    assert len(c.page.get("hw_regions") or []) == 1
    assert c.page["hw_regions"][0]["label"] == "HW"
    board.close()


def test_split_board_practice_mode_protects_left_and_clears_right(qapp):
    from gui.blackboard import SmartBlackboard

    board = SmartBlackboard()
    board.resize(1366, 768)
    board.show()
    qapp.processEvents()
    c = board.canvas

    board.set_practice_mode(True)
    assert c.practice_mode and board._practice_bar.isVisible()
    sx = c.practice_split_x

    # Place one worked example item left and one student stroke/text right
    c.add_text_card("Worked: 2x = 10 -> x = 5", x=sx - 380.0, y=180.0, handwritten=True)
    c.page["strokes"].append({"pts": [(sx + 100.0, 220.0, 1.0), (sx + 260.0, 280.0, 1.0)], "color": "blue", "width": 4.0, "alpha": 1.0, "brush": "pen"})
    c.add_text_card("Student: x = 4?", x=sx + 80.0, y=320.0, handwritten=True)

    # Clear Zone removes ONLY right-side student items, preserves teacher's left worked example
    board._clear_practice_zone()
    left_texts = [t["text"] for t in c.page["texts"]]
    assert any("Worked" in t for t in left_texts)
    assert not any("Student" in t for t in left_texts)
    assert len(c.page["strokes"]) == 0

    # Undo restores student work cleanly
    c.undo()
    assert any("Student" in t["text"] for t in c.page["texts"])

    board.set_practice_mode(False)
    assert not c.practice_mode and not board._practice_bar.isVisible()
    board.close()
