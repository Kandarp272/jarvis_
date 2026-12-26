"""Verify superscript rendering, measurement, and laser targeting on SmartBlackboard."""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from PyQt6.QtCore import QRectF
from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter
from PyQt6.QtWidgets import QApplication

_app = QApplication.instance() or QApplication([])


def test_parse_math_runs_variants():
    from gui.blackboard import _parse_math_runs

    def simple(s: str) -> list[tuple[str, bool]]:
        return [(chunk, is_sup) for _, _, chunk, is_sup in _parse_math_runs(s)]

    assert simple("2x^2 - 7x + 3 = 0") == [
        ("2x", False), ("2", True), (" - 7x + 3 = 0", False),
    ]
    assert simple("(-7)^2") == [("(-7)", False), ("2", True)]
    assert simple("(b/2a)^2") == [("(b/2a)", False), ("2", True)]
    assert simple("10^-3") == [("10", False), ("-3", True)]
    assert simple("e^-x") == [("e", False), ("-x", True)]
    assert simple("a^(n+1)") == [("a", False), ("n+1", True)]
    assert simple("x^{n+1}") == [("x", False), ("n+1", True)]
    assert simple("x^2y") == [("x", False), ("2", True), ("y", False)]
    assert simple("x^23") == [("x", False), ("23", True)]
    assert simple("ax^2 + bx + c = 0") == [
        ("ax", False), ("2", True), (" + bx + c = 0", False),
    ]
    assert simple("b^2 - 4ac") == [("b", False), ("2", True), (" - 4ac", False)]
    assert simple("^") == [("^", False)]
    assert simple("a ^ b") == [("a ^ b", False)]
    assert simple("plain text") == [("plain text", False)]
    assert simple("") == []


def test_measure_and_char_x_skip_caret():
    from gui.blackboard import _math_char_x, _measure_math_text

    f = QFont("Sans Serif")
    f.setPixelSize(28)
    fm = QFontMetricsF(f)

    # Hidden '^' and scaled exponent must make rendered width strictly narrower
    w_math = _measure_math_text("2x^2", f)
    w_raw = fm.horizontalAdvance("2x^2")
    assert w_math < w_raw

    # Char index mapping must match sub-slices exactly
    eq = "Solve: 2x^2 - 7x + 3 = 0"
    x_term = _math_char_x(eq, eq.index("2x^2"), f)
    x_term_end = _math_char_x(eq, eq.index("2x^2") + len("2x^2"), f)
    assert abs(x_term - fm.horizontalAdvance("Solve: ")) < 0.01
    assert abs((x_term_end - x_term) - w_math) < 0.01

    # Brace exponent char offsets stay exact
    br = "a^{n+1} + b"
    plus_outer = br.index(" + ") + 1
    assert abs(_math_char_x(br, plus_outer, f) - _measure_math_text("a^{n+1} ", f)) < 0.01
    assert abs(_math_char_x(br, br.index("n"), f) - _measure_math_text("a", f)) < 0.01


def test_superscript_renders_above_baseline_and_preserves_raw_text():
    from gui.blackboard import SmartBlackboard, _draw_math_text, _measure_math_text

    f = QFont("Sans Serif")
    f.setPixelSize(36)
    img_plain = QImage(320, 120, QImage.Format.Format_ARGB32)
    img_plain.fill(QColor(0, 0, 0, 0))
    img_sup = QImage(320, 120, QImage.Format.Format_ARGB32)
    img_sup.fill(QColor(0, 0, 0, 0))

    baseline = 86.0
    p1 = QPainter(img_plain)
    p1.setPen(QColor(255, 255, 255))
    p1.setFont(f)
    p1.drawText(20, int(baseline), "x2")
    p1.end()

    p2 = QPainter(img_sup)
    p2.setPen(QColor(255, 255, 255))
    _draw_math_text(p2, 20.0, baseline, "x^2", f)
    p2.end()

    def bottom_ink_y_right_of(img: QImage, x_start: int) -> int:
        for y in range(img.height() - 1, -1, -1):
            for x in range(x_start, img.width()):
                if img.pixelColor(x, y).alpha() > 30:
                    return y
        return 0

    def top_ink_y_right_of(img: QImage, x_start: int) -> int:
        for y in range(img.height()):
            for x in range(x_start, img.width()):
                if img.pixelColor(x, y).alpha() > 30:
                    return y
        return img.height()

    x_split = int(20 + _measure_math_text("x", f) + 1)
    bot_plain = bottom_ink_y_right_of(img_plain, x_split)
    bot_sup = bottom_ink_y_right_of(img_sup, x_split)
    mid_plain = (top_ink_y_right_of(img_plain, x_split) + bot_plain) / 2.0
    mid_sup = (top_ink_y_right_of(img_sup, x_split) + bot_sup) / 2.0
    assert bot_sup < bot_plain - 10, f"Expected superscript bottom lifted above baseline ({bot_sup} vs {bot_plain})"
    assert mid_sup < mid_plain - 6, f"Expected superscript center above base ({mid_sup} vs {mid_plain})"

    # Raw text on page must keep '^' intact for laser cues and existing assertions
    board = SmartBlackboard()
    board.add_ai_note("Solve: 2x^2 - 7x + 3 = 0\nDiscriminant: b^2 - 4ac", title="Quadratics", animate=False)
    assert any("2x^2" in it.get("text", "") for it in board.canvas.page["texts"])
    assert "2x^2" in board.canvas.page.get("ai_text", "")


def test_laser_target_rect_matches_rendered_superscript_width():
    from gui.blackboard import SmartBlackboard, _measure_math_text

    board = SmartBlackboard()
    board.add_ai_note("ax^2 + bx + c = 0\nb^2 - 4ac", title="Formula", animate=False)
    r_full = board.canvas.find_target_rect("ax^2 + bx + c = 0")
    r_term = board.canvas.find_target_rect("ax^2")
    r_disc = board.canvas.find_target_rect("b^2 - 4ac")
    assert r_full is not None and r_term is not None and r_disc is not None

    it = board.canvas.page["texts"][0]
    f = QFont(it["font"])
    f.setPixelSize(int(it["size"]))
    expected_w = _measure_math_text("ax^2", f)
    assert abs(r_term.width() - expected_w) < 2.0
    assert r_term.left() < r_full.right()
    assert abs(r_disc.width() - _measure_math_text("b^2 - 4ac", f)) < 2.0


def test_blackboard_keeps_no_hex_literals():
    src = (REPO / "gui" / "blackboard.py").read_text(encoding="utf-8")
    assert not re.findall(r"#[0-9a-fA-F]{6}\b", src)
