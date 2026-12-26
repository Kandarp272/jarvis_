"""Tests for handwritten textbook math (fractions, radicals, subscripts, superscripts, chalk ops)."""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from PyQt6.QtGui import QColor, QFont, QImage, QPainter
from PyQt6.QtWidgets import QApplication

_app = QApplication.instance() or QApplication([])


def _kinds(nodes) -> list[str]:
    return [nd.kind for nd in nodes]


def test_math_ast_parses_textbook_math_and_skips_prose():
    from gui.math_text import _parse_expr, split_math_wrap_tokens

    q = _parse_expr("x = [-b +/- sqrt(b^2 - 4ac)] / 2a")
    assert any(nd.kind == "frac" for nd in q)
    fr = next(nd for nd in q if nd.kind == "frac")
    assert any(nd.kind == "sqrt" for nd in fr.num)
    rad = next(nd for nd in fr.num if nd.kind == "sqrt")
    assert any(nd.kind == "sup" for nd in rad.children)

    chem = _parse_expr("2H_2 + O_2 -> 2H_2O, SO_4^(2-)")
    assert sum(1 for nd in chem if nd.kind == "sub") == 4
    assert sum(1 for nd in chem if nd.kind == "sup") == 1

    # Ordinary prose / snake_case / units / dates stay plain inline text!
    prose = _parse_expr("hello_world file_name 12/05/2026 m/s km/h and/or http://example.com")
    assert all(nd.kind == "text" for nd in prose)

    # Atomic tokenizer keeps full fraction glued together
    toks = split_math_wrap_tokens("Final Formula: x = [-b +/- sqrt(b^2 - 4ac)] / 2a done")
    assert "[-b +/- sqrt(b^2 - 4ac)] / 2a" in toks

    # Vector chalk ops
    ops = _parse_expr("a != 0, D >= 0, D <= 0")
    assert [nd.text for nd in ops if nd.kind == "op"] == ["≠", "≥", "≤"]

    # Explicit LaTeX \frac
    lf = _parse_expr(r"\frac{d}{dx}")
    assert _kinds(lf) == ["frac"]

    # Compact physics fractions
    lens = _parse_expr("1/f = 1/v + 1/u")
    assert sum(1 for nd in lens if nd.kind == "frac") == 3

    # Trailing sqrt fraction
    sf = _parse_expr("sqrt(b^2 - 4ac) / 2a")
    assert _kinds(sf) == ["frac"] and _kinds(sf[0].num) == ["sqrt"]

    # Power in numerator stacks cleanly: P = V^2/R
    pwr = _parse_expr("P = V^2/R")
    assert any(nd.kind == "frac" and any(c.kind == "sup" for c in nd.num) for nd in pwr)


def test_vertical_metrics_and_pixel_geometry():
    from gui.math_text import draw_math_line, layout_math_line

    f = QFont("Sans Serif")
    f.setPixelSize(28)

    plain = layout_math_line("x = 5", f)
    frac = layout_math_line("x = [-b +/- sqrt(b^2 - 4ac)] / 2a", f)
    assert frac.ascent > plain.ascent + 8.0
    assert frac.descent > plain.descent + 8.0

    # Render stacked fraction and verify ink exists both above and below baseline
    img = QImage(420, 180, QImage.Format.Format_ARGB32)
    img.fill(QColor(0, 0, 0, 0))
    baseline = 96.0
    p = QPainter(img)
    p.setPen(QColor(255, 255, 255))
    draw_math_line(p, 20.0, baseline, frac, f)
    p.end()

    above_ink = sum(
        1 for y in range(0, int(baseline - 20)) for x in range(img.width())
        if img.pixelColor(x, y).alpha() > 40
    )
    below_ink = sum(
        1 for y in range(int(baseline + 8), img.height()) for x in range(img.width())
        if img.pixelColor(x, y).alpha() > 40
    )
    assert above_ink > 100 and below_ink > 40

    # Subscript drops ink below plain baseline
    img_sub = QImage(200, 120, QImage.Format.Format_ARGB32)
    img_sub.fill(QColor(0, 0, 0, 0))
    img_pl = QImage(200, 120, QImage.Format.Format_ARGB32)
    img_pl.fill(QColor(0, 0, 0, 0))
    p = QPainter(img_sub)
    p.setPen(QColor(255, 255, 255))
    draw_math_line(p, 20.0, 70.0, layout_math_line("H_2", f), f)
    p.end()
    p = QPainter(img_pl)
    p.setPen(QColor(255, 255, 255))
    draw_math_line(p, 20.0, 70.0, layout_math_line("H2", f), f)
    p.end()

    def bottom_y(im: QImage) -> int:
        for y in range(im.height() - 1, -1, -1):
            if any(im.pixelColor(x, y).alpha() > 40 for x in range(im.width())):
                return y
        return 0

    assert bottom_y(img_sub) >= bottom_y(img_pl) + 3


def test_laser_pointer_targets_inside_fraction_and_radical():
    from gui.blackboard import SmartBlackboard

    board = SmartBlackboard()
    board.add_ai_note("x = [-b +/- sqrt(b^2 - 4ac)] / 2a", title="Formula", animate=False)
    r_disc = board.canvas.find_target_rect("b^2 - 4ac")
    r_den = board.canvas.find_target_rect("2a")
    assert r_disc is not None and r_den is not None
    # Discriminant inside numerator MUST sit strictly above denominator `2a`!
    assert r_disc.center().y() < r_den.center().y() - 10.0
    board.close()


def test_math_text_has_no_hex_literals():
    for rel in ("gui/math_text.py", "gui/blackboard.py"):
        src = (REPO / rel).read_text(encoding="utf-8")
        assert not re.findall(r"#[0-9a-fA-F]{6}\b", src), f"Hex literal in {rel}"
