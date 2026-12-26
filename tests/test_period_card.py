"""Tests for the Walk-In Opening Ritual (PeriodOpeningCard + WarmupTimerBar)."""
from __future__ import annotations

import os
import re
import sys
from datetime import datetime
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from PyQt6.QtWidgets import QApplication

_app = QApplication.instance() or QApplication([])


def test_greeting_and_warmup_selector_grounding():
    from gui.period_card import build_period_greeting, pick_warmup_for_brief

    brief_quad = {
        "section_name": "10-B",
        "grade": "Grade 10",
        "subject": "Mathematics",
        "teacher_name": "Mr. Sharma",
        "last_topic": "Discriminant (b^2 - 4ac)",
        "next_topic": "Nature of Roots",
    }
    g = build_period_greeting(brief_quad, now=datetime(2026, 12, 26, 9, 15))
    assert "Good morning" in g and "Mr. Sharma" in g and "10-B" in g and "Nature of Roots" in g

    # Matching topic picks verified Spot-the-Bug challenge
    wu = pick_warmup_for_brief(brief_quad)
    assert wu["kind"] == "spot_the_bug" and wu["has_verified_bug"] is True
    assert "Spot the Bug" in wu["notes"]

    # Non-bank topic uses honest brief-grounded recall (no fabricated quiz!)
    brief_hist = {
        "section_name": "9-A",
        "grade": "Grade 9",
        "subject": "History",
        "last_topic": "French Revolution Causes",
        "hw_summary": "Read p.12–14",
        "next_topic": "Reign of Terror",
    }
    wu2 = pick_warmup_for_brief(brief_hist)
    assert wu2["kind"] == "recall" and wu2["has_verified_bug"] is False
    assert "French Revolution Causes" in wu2["notes"]
    assert "Read p.12–14" in wu2["notes"]


def test_period_card_flow_and_warmup_timer():
    from gui.blackboard import SmartBlackboard

    board = SmartBlackboard()
    board.resize(1366, 768)
    board.show()
    _app.processEvents()

    events = []
    board.period_started.connect(lambda d: events.append(d))

    brief = {
        "section_name": "10-B",
        "grade": "Grade 10",
        "subject": "Mathematics",
        "teacher_name": "Ms. Patel",
        "is_proxy": True,
        "room": "204",
        "start_time": "10:15",
        "end_time": "11:00",
        "last_topic": "Discriminant",
        "hw_summary": "Ex 4.1 Q1-Q3",
        "weak_point": "Watch the leading minus sign in -b",
        "pacing_note": "10-B is 1 topic(s) behind 10-A",
        "next_topic": "Nature of Roots (Quadratic Formula)",
    }
    board.prepare_lecture(brief)
    _app.processEvents()
    assert board._period_card.isVisible() is True
    assert board._period_card._eyebrow.text() == "PROXY HANDOFF"
    assert board._period_card._bug_btn.isVisible() is True

    # Start Period with warm-up -> card closes, warm-up page added, timer running!
    board._period_card._on_start()
    _app.processEvents()
    assert board._period_card.isVisible() is False
    assert len(board.canvas.pages) == 2
    assert board._warmup_bar.isVisible() is True
    assert events and events[0]["warmup_kind"] == "spot_the_bug"

    # Timer controls
    board._warmup_bar.add_seconds(30)
    assert board._warmup_bar._remaining == 90
    board._warmup_bar.toggle_pause()
    assert board._warmup_bar._paused is True
    board._warmup_bar.stop()
    assert board._warmup_bar.isVisible() is False

    # Open Blank flow
    board.prepare_lecture(brief)
    board._period_card._on_blank()
    _app.processEvents()
    assert board._period_card.isVisible() is False
    assert not board.canvas.page["texts"]
    board.close()


def test_period_card_has_no_hex_literals():
    src = (REPO / "gui" / "period_card.py").read_text(encoding="utf-8")
    assert not re.findall(r"#[0-9a-fA-F]{6}\b", src)
