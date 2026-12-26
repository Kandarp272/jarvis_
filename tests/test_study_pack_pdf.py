"""Tests for the branded Veridic 1.0 Study Pack PDF Composer."""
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
from PyQt6.QtWidgets import QApplication

_app = QApplication.instance() or QApplication([])


def test_study_pack_pdf_has_cover_boards_and_hw_recap(tmp_path):
    import pymupdf
    from gui.blackboard import SmartBlackboard

    board = SmartBlackboard()
    board.canvas.bg_mode = "chalk_green"
    board.title_in.setText("Quadratic Equations")
    board.subject_in.setText("Mathematics")
    board.grade_in.setText("Grade 10-A")

    board.add_ai_note(
        "Standard Form: ax^2 + bx + c = 0 (a != 0)\n"
        "Discriminant: D = b^2 - 4ac\n"
        "Formula: x = [-b +/- sqrt(b^2 - 4ac)] / 2a",
        title="1. Quadratic Formula",
        animate=False,
    )
    board.canvas.add_page(title="2. Practice Problems")
    board.add_ai_note(
        "Q1. Solve: 2x^2 - 7x + 3 = 0\nQ2. Solve: x^2 - 5x + 6 = 0",
        title="2. Practice Problems",
        animate=False,
    )
    board.canvas.tag_hw_region(QRectF(48.0, 56.0, 620.0, 165.0), label="HW")

    # Add an unpromoted detour page — must be excluded!
    board.start_detour("Why is a != 0?")
    board.add_ai_note("Because otherwise it is linear.", animate=False, skip_page_guard=True)

    out_pdf = tmp_path / "quadratic_study_pack.pdf"
    ok = board.canvas.export_study_pack_pdf(
        out_pdf,
        title="Quadratic Equations",
        subject="Mathematics",
        grade="Grade 10-A",
        teacher="Mr. Sharma",
        next_topic="Nature of Roots (D > 0, D = 0, D < 0)",
        include_detours=False,
    )
    assert ok is True
    assert out_pdf.read_bytes().startswith(b"%PDF-")

    with pymupdf.open(str(out_pdf)) as doc:
        # 1 Cover + 2 Taught Board Pages + 1 Homework & Recap Page = 4 pages (detour excluded!)
        assert len(doc) == 4
        from gui.study_pack_pdf import _collect_hw_items
        assert len(_collect_hw_items(board.canvas.pages[:2])) == 1

    board.close()


def test_study_pack_pdf_has_no_hex_literals():
    src = (REPO / "gui" / "study_pack_pdf.py").read_text(encoding="utf-8")
    assert not re.findall(r"#[0-9a-fA-F]{6}\b", src)
