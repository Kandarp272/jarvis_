"""Tests for Veridic 1.0 classroom polish:
  - core/telegram_n8n.py native quiz poll delivery (send_poll)
  - core/exit_quiz.py Spot-the-Bug active recall, exit quiz generation & digest
  - actions/live_teacher.py spot_the_bug & send_exit_quiz + finish_and_send_pdf(send_quiz=True)
  - gui/blackboard.py _TouchInputSheet replacing QInputDialog + get_taught_text()
  - gui/workspace.py SettingsDialog 'Classroom' page persistence & live hooks
  - Zero hardcoded hex literals in gui/blackboard.py & core/exit_quiz.py
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtWidgets import QApplication, QCheckBox, QLineEdit, QPushButton, QWidget

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_no_hardcoded_hex_or_qinputdialog():
    bb_src = (REPO / "gui" / "blackboard.py").read_text(encoding="utf-8")
    eq_src = (REPO / "core" / "exit_quiz.py").read_text(encoding="utf-8")
    assert not re.search(r"#[0-9a-fA-F]{6}\b", bb_src), "Hardcoded hex found in gui/blackboard.py"
    assert not re.search(r"#[0-9a-fA-F]{6}\b", eq_src), "Hardcoded hex found in core/exit_quiz.py"
    assert "QInputDialog" not in bb_src, "QInputDialog should be completely replaced by _TouchInputSheet"


def test_telegram_send_poll_payload_and_validation():
    from core import telegram_n8n

    # Missing token fails honestly
    with patch.object(telegram_n8n, "load_config", return_value={"telegram_chat_id": "-1001"}):
        ok, msg = telegram_n8n.send_poll("Q?", ["A", "B"], 0)
        assert not ok
        assert "telegram_bot_token" in msg

    # Validation checks
    ok, msg = telegram_n8n.send_poll("", ["A", "B"], 0)
    assert not ok
    ok, msg = telegram_n8n.send_poll("Q?", ["Only one"], 0)
    assert not ok

    captured = {}

    def fake_req(url, body, content_type, timeout):
        captured["url"] = url
        captured["payload"] = json.loads(body.decode("utf-8"))
        captured["ct"] = content_type
        return True, "Telegram accepted (200)"

    with patch.object(telegram_n8n, "load_config", return_value={
        "telegram_bot_token": "tok123",
        "telegram_chat_id": "-100999",
    }), patch.object(telegram_n8n, "_telegram_request", side_effect=fake_req):
        ok, msg = telegram_n8n.send_poll(
            "Q" * 350,
            ["A" * 120, "B", "C", "D"],
            correct_option_id=9,  # clamped to 3
            explanation="E" * 240,
        )
    assert ok
    assert captured["url"].endswith("/bottok123/sendPoll")
    p = captured["payload"]
    assert p["type"] == "quiz"
    assert p["chat_id"] == "-100999"
    assert len(p["question"]) == 300
    assert len(p["options"][0]) == 100
    assert len(p["explanation"]) == 200
    assert p["correct_option_id"] == 3


def test_exit_quiz_spot_the_bug_and_digest(tmp_path):
    from core import exit_quiz

    # Verified offline bank
    bug = exit_quiz.build_spot_the_bug("Quadratic Equations", grade="Grade 10")
    assert bug["ok"] and bug["source"] == "offline_bank"
    assert "x = (-7 +/- 5) / 4" in bug["notes"]
    assert all(c["target"] in bug["notes"] for c in bug["laser_cues"])

    bug_ohm = exit_quiz.build_spot_the_bug("Ohm's Law")
    assert bug_ohm["ok"] and "I = R / V" in bug_ohm["notes"]

    # Arbitrary topic offline fails honestly (no fabricated placeholder)
    with patch("core.gemini.as_json", return_value=None):
        miss = exit_quiz.build_spot_the_bug("Quantum Chromodynamics")
        assert not miss["ok"] and miss.get("offline")

    # Quiz offline bank
    qres = exit_quiz.generate_exit_quiz("Quadratic Equations", grade="Grade 10", num_questions=3)
    assert qres["ok"] and len(qres["questions"]) == 3
    for q in qres["questions"]:
        assert len(q["options"]) == 4
        assert 0 <= q["correct_idx"] < 4

    # Gemini quiz strictly used when board text is provided
    fake_gemini = {
        "questions": [
            {
                "question": "From today's board, what is momentum?",
                "options": ["p = mv", "p = m/v", "p = ma", "p = v/m"],
                "correct_idx": 0,
                "explanation": "Momentum equals mass times velocity.",
                "concept": "Momentum",
            }
        ]
    }
    with patch("core.gemini.as_json", return_value=fake_gemini):
        gq = exit_quiz.generate_exit_quiz("Momentum", pages_text="Momentum p = m * v", num_questions=1)
    assert gq["ok"] and gq["source"] == "gemini"
    assert gq["questions"][0]["concept"] == "Momentum"

    # Offline arbitrary quiz fails honestly
    with patch("core.gemini.as_json", return_value=None):
        bad_q = exit_quiz.generate_exit_quiz("Medieval Poetry", pages_text="Sonnets in 14 lines")
        assert not bad_q["ok"] and bad_q.get("offline")

    # History digest persistence (atomic tmp_path)
    hist = tmp_path / "quiz_hist.json"
    exit_quiz.record_quiz_sent("Quadratic Equations", qres["questions"], 3, grade="Grade 10", path=hist)
    dig = exit_quiz.latest_quiz_digest(path=hist)
    assert dig["count"] == 1
    assert dig["latest"]["topic"] == "Quadratic Equations"
    assert dig["latest"]["sent_count"] == 3
    assert "Discriminant" in dig["recent_concepts"]


def test_live_teacher_spot_bug_and_exit_quiz_actions():
    from actions import live_teacher as lt
    from core.action_loader import discover_actions

    discovered = discover_actions(REPO / "actions")
    assert discovered.has("live_teacher")
    enum_vals = lt.TOOL["parameters"]["properties"]["action"]["enum"]
    assert "spot_the_bug" in enum_vals
    assert "send_exit_quiz" in enum_vals

    class _FakePlayer:
        def __init__(self):
            self.cmds = []

        def board_command(self, action, payload=None):
            self.cmds.append((action, dict(payload or {})))

        def board_command_sync(self, action, payload=None, timeout=15.0):
            if action == "get_text":
                return {
                    "ok": True,
                    "topic": "Ohm's Law",
                    "grade": "Grade 10",
                    "text": "V = I * R\nAt constant temperature, current is proportional to voltage.",
                }
            return {"ok": True}

    fp = _FakePlayer()
    bug_msg = lt.execute({"action": "spot_the_bug", "topic": "Ohm's Law"}, player=fp)
    assert "DO NOT reveal the answer" in bug_msg
    assert any(a == "write" and p.get("new_page") is True for a, p in fp.cmds)

    with patch("core.telegram_n8n.send_poll", return_value=(True, "Telegram accepted (200)")) as sp, \
         patch("core.gemini.as_json", return_value=None), \
         patch("actions.live_teacher.record_quiz_sent") as rec:
        qmsg = lt.execute({"action": "send_exit_quiz", "num_questions": 3}, player=fp)
    assert "Sent 3/3" in qmsg
    assert sp.call_count == 3
    assert rec.called


def test_smart_blackboard_touch_input_sheet_and_taught_text(qapp):
    from gui.blackboard import SmartBlackboard

    board = SmartBlackboard()
    board.resize(1366, 768)
    board.show()
    qapp.processEvents()

    # Write AI sheet opens with presets and submits cleanly
    captured = []
    board._run_write_ai = lambda req: captured.append(("write", req))
    board._prompt_write_ai()
    qapp.processEvents()
    assert board._input_sheet.isVisible()
    assert len(board._input_sheet._chips) >= 5
    board._input_sheet._chips[1].click()  # Ohm's Law
    assert board._input_sheet._line_in.text() == "Ohm's Law"
    board._input_sheet._submit_btn.click()
    assert not board._input_sheet.isVisible()
    assert captured == [("write", "Ohm's Law")]

    # Draw AI sheet
    board._run_draw_ai = lambda req: captured.append(("draw", req))
    board._prompt_draw_ai()
    qapp.processEvents()
    assert board._input_sheet.isVisible()
    board._input_sheet._chips[0].click()
    board._input_sheet._submit_btn.click()
    assert captured[-1][0] == "draw"

    # Canvas text tool opens multiline sheet and creates text card
    board._prompt_text_card(120.0, 140.0)
    qapp.processEvents()
    assert board._input_sheet._text_in.isVisible()
    board._input_sheet._chips[0].click()  # ax^2 + bx + c = 0
    board._input_sheet._submit_btn.click()
    qapp.processEvents()
    assert any("ax^2 + bx + c = 0" in str(t.get("text")) for t in board.canvas.page["texts"])

    # get_taught_text excludes unpromoted detour pages
    board.canvas.page["ai_text"] = "Quadratic Formula: x = (-b +/- sqrt(D)) / (2a)"
    board.start_detour("Why is sky blue?")
    board.canvas.page["ai_text"] = "Rayleigh scattering of sunlight"
    taught = board.get_taught_text(include_detours=False)
    assert "Quadratic Formula" in taught
    assert "Rayleigh scattering" not in taught
    board.close()


def test_settings_dialog_classroom_page(qapp):
    from gui.workspace import SettingsDialog

    class _FakeBoard:
        def __init__(self):
            self.touch_calls = []
            self._edge_rail_side = "right"
            self.amb_calls = []
            self.repositioned = 0

        def set_touch_mode(self, on, persist=True):
            self.touch_calls.append((on, persist))

        def _position_edge_rail(self):
            self.repositioned += 1

        def update_ambient_badge(self, snap):
            self.amb_calls.append(snap)

    class _FakeWin(QWidget):
        def __init__(self):
            super().__init__()
            self._assistant_name = "Veridic 1.0"
            self._user_name = ""
            self._board = _FakeBoard()
            self.hud = type("H", (), {"hud_style": "face", "_avatar": object()})()
            self.get_plugins = lambda: []
            self._check_autostart = lambda: False
            self._wake_state = lambda: {"enabled": False, "ready": False}

        def __getattr__(self, name):
            if name.startswith("_"):
                return lambda *_a, **_kw: None
            raise AttributeError(name)

    saved = {}
    win = _FakeWin()
    with patch("memory.config_manager.get_touch_board_mode", return_value=False), \
         patch("memory.config_manager.get_edge_rail_side", return_value="right"), \
         patch("memory.config_manager.get_classroom_intro_on_start", return_value=False), \
         patch("memory.config_manager.get_setting", return_value="-100777"), \
         patch("memory.config_manager.save_touch_board_mode", side_effect=lambda v: saved.__setitem__("touch", v)), \
         patch("memory.config_manager.save_edge_rail_side", side_effect=lambda v: saved.__setitem__("side", v)), \
         patch("memory.config_manager.save_classroom_intro_on_start", side_effect=lambda v: saved.__setitem__("intro", v)), \
         patch("memory.config_manager.save_setting", side_effect=lambda k, v: saved.__setitem__(k, v)), \
         patch("core.telegram_n8n.get_bot_token", return_value="secret_tok"):
        dlg = SettingsDialog(win)
        dlg.show()
        # Classroom is nav index 1
        assert dlg._nav_btns[1].text() == "Classroom"
        dlg._select(1)
        qapp.processEvents()

        page = dlg._stack.currentWidget()
        cbs = page.findChildren(QCheckBox)
        cb_map = {cb.text(): cb for cb in cbs}
        touch_cb = next(v for k, v in cb_map.items() if "Touch IFP Mode" in k)
        intro_cb = next(v for k, v in cb_map.items() if "Day-1 classroom" in k)
        touch_cb.setChecked(True)
        intro_cb.setChecked(True)
        assert saved["touch"] is True
        assert saved["intro"] is True
        assert win._board.touch_calls == [(True, False)]

        left_btn = next(b for b in page.findChildren(QPushButton) if b.text() == "Left edge")
        left_btn.click()
        assert saved["side"] == "left"
        assert win._board._edge_rail_side == "left"
        assert win._board.repositioned == 1

        chat_in = page.findChild(QLineEdit)
        assert chat_in.text() == "-100777"
        # Ensure token itself is never exposed inside the Settings page labels
        for w in page.findChildren(QLineEdit):
            assert "secret_tok" not in w.text()
        chat_in.setText("-100888")
        save_btn = next(b for b in page.findChildren(QPushButton) if b.text() == "Save class chat ID")
        save_btn.click()
        assert saved["telegram_chat_id"] == "-100888"
        dlg.close()
