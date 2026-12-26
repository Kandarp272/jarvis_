"""Tests for Veridic 1.0 Live SI Co-Teacher, AI Laser Pointer, Detour Canvas & repaired smart_board."""
from __future__ import annotations

import os
import re
import time
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from actions import live_teacher
from core import action_loader, gemini, live_teacher as lt_core
from gui.blackboard import SmartBlackboard
from plugins import smart_board

_app = QApplication.instance() or QApplication([])


def test_smart_board_plugin_repaired_and_clean():
    sb_path = Path(__file__).resolve().parents[1] / "plugins" / "smart_board.py"
    lines = sb_path.read_text(encoding="utf-8").splitlines()
    # Was bloated to 950,632 lines with an IndentationError!
    assert len(lines) < 2500
    enum_vals = smart_board.PLUGIN["parameters"]["properties"]["action"]["enum"]
    assert len(enum_vals) == len(set(enum_vals)), "Duplicate action enum entries found"
    for expected in ("side_by_side", "plot_graph", "next_step", "send_board_pdf", "laser_pointer"):
        assert expected in enum_vals


def test_live_teacher_auto_discovered_by_action_loader():
    actions_dir = Path(__file__).resolve().parents[1] / "actions"
    reg = action_loader.discover_actions(actions_dir)
    names = {d["name"] for d in reg.get_tool_declarations()}
    assert "live_teacher" in names
    assert "board_lessons" in names


def test_intro_script_identifies_veridic_and_asks_what_teaching():
    s1 = lt_core.build_intro_script(teacher_name="Mr. Trivedi", last_lesson=None, grade="Grade 10")
    assert "Veridic 1.0" in s1
    assert "Kandarp Trivedi" in s1 and "Dhairya Kanjiya" in s1
    assert "Mr. Trivedi" in s1
    assert "what were we teaching" in s1.lower()

    s2 = lt_core.build_intro_script(
        teacher_name="Ma'am",
        last_lesson={"title": "Quadratic Equations"},
        grade="Grade 10",
    )
    assert "Quadratic Equations" in s2
    assert "Ma'am" in s2


def test_offline_quadratic_plan_and_adaptive_gemini_fallback():
    plan = lt_core.plan_lesson("Quadratic Equations", grade="Grade 10")
    assert plan["ok"] is True
    assert len(plan["sections"]) == 4
    assert plan["source"] == "curriculum_bank"
    for sec in plan["sections"]:
        assert sec["notes"] and sec["speak"] and sec["laser_cues"]
        for cue in sec["laser_cues"]:
            assert cue["target"].lower() in sec["notes"].lower()

    # Younger grade triggers Gemini simplification; when offline it falls back honestly
    fake_ai = {
        "topic": "Quadratic Equations (Intro)",
        "subject": "Mathematics",
        "sections": [
            {
                "title": "1. Curves Everywhere",
                "notes": "1. Curves Everywhere\ny = x^2 makes a U-shape curve.\nSimple Rule:\nHigher x grows fast!",
                "speak": "Look at y equals x squared on the board!",
                "checkpoint": "What shape does y = x^2 make?",
                "laser_cues": [{"target": "y = x^2", "mode": "box", "hold_ms": 1500, "label": "Curve"}],
            }
        ],
    }
    with patch.object(gemini, "as_json", return_value=fake_ai) as m:
        p_young = lt_core.plan_lesson("Quadratic Equations", grade="Grade 7")
    assert m.called
    assert p_young["ok"] is True
    assert p_young["source"] == "gemini"

    # Unknown topic offline must NOT fabricate fake placeholders
    with patch.object(gemini, "as_json", return_value=None):
        p_off = lt_core.plan_lesson("Quantum Chromodynamics", grade="Grade 10")
    assert p_off["ok"] is False
    assert p_off.get("offline") is True


def test_laser_pointer_finds_exact_symbol_and_waits_for_writing():
    board = SmartBlackboard()
    board.resize(1280, 720)
    board.show()
    _app.processEvents()

    plan = lt_core.plan_lesson("Quadratic Equations", grade="Grade 10")
    sec1 = plan["sections"][0]
    board.add_ai_note(sec1["notes"], title="", animate=True)
    cues = list(sec1["laser_cues"])
    queued = board.canvas.run_laser_cues(cues, wait_for_writing=True)
    assert queued == len(cues)
    # While writing is still active, laser waits patiently (write FIRST, explain + point AFTER!)
    assert board.canvas._ai_laser_active is False
    assert len(board.canvas._pending_laser_cues) == len(cues)

    # Finishing handwriting automatically triggers the laser cues!
    board.canvas.finish_handwriting()
    _app.processEvents()
    assert board.canvas._ai_laser_active is True
    assert board.canvas._ai_laser_rect is not None

    # Verify exact substring targeting prefers the formula line over prose "a"
    r_full = board.canvas.find_target_rect("ax^2 + bx + c = 0")
    r_term = board.canvas.find_target_rect("ax^2")
    r_const = board.canvas.find_target_rect("c is the constant term")
    assert r_full is not None and r_term is not None and r_const is not None
    assert r_term.width() < r_full.width()
    assert r_term.left() >= r_full.left() - 2.0

    # Manual laser point + glide tick + pause + stop
    assert board.canvas.point_laser_at("ax^2", mode="circle", hold_ms=1400, label="Quadratic term")
    assert board.canvas._ai_laser_mode == "circle"
    board.canvas._ai_laser_last_t -= 0.05
    board.canvas._tick_ai_laser()
    board.repaint()
    _app.processEvents()

    board.canvas.set_laser_paused(True)
    paused_pos = (board.canvas._ai_laser_pos.x(), board.canvas._ai_laser_pos.y())
    board.canvas._tick_ai_laser()
    assert (board.canvas._ai_laser_pos.x(), board.canvas._ai_laser_pos.y()) == paused_pos

    board.canvas.stop_laser()
    assert board.canvas._ai_laser_active is False
    board.close()
    board.deleteLater()


def test_detour_excluded_from_pdf_unless_promoted(tmp_path):
    board = SmartBlackboard()
    board.title_in.setText("Quadratic Equations")
    board.add_ai_note("Page 1: ax^2 + bx + c = 0", animate=False)
    board.canvas.add_page(title="Page 2")
    board.add_ai_note("Page 2: D = b^2 - 4ac", animate=False)

    # Open Detour Page — should NOT pollute official PDF
    board.start_detour("Why is a != 0?")
    board.add_ai_note("Detour explanation", animate=False, skip_page_guard=True)
    assert len(board.canvas.pages) == 3
    assert board.canvas.page["is_detour"] is True

    pdf_excl = tmp_path / "without_detour.pdf"
    assert board.canvas.export_pdf(pdf_excl, include_detours=False) is True
    assert pdf_excl.read_bytes().startswith(b"%PDF-")

    import pymupdf
    with pymupdf.open(str(pdf_excl)) as doc:
        assert len(doc) == 2

    # Promote Detour -> now included in PDF (3 pages)
    assert board.promote_detour() is True
    pdf_incl = tmp_path / "with_detour.pdf"
    assert board.canvas.export_pdf(pdf_incl, include_detours=False) is True
    with pymupdf.open(str(pdf_incl)) as doc:
        assert len(doc) == 3

    # Test dismiss detour restores main lesson page cleanly
    board.start_detour("Another tangent")
    assert len(board.canvas.pages) == 4
    assert board.dismiss_detour() is True
    assert len(board.canvas.pages) == 3
    assert board.canvas.page["is_detour"] is False
    board.deleteLater()


def test_end_to_end_live_teacher_voice_cycle_and_sync_pdf(tmp_path):
    from gui.window import MainWindow

    class _SyncPlayer:
        def __init__(self, win):
            self._win = win

        def board_command(self, action, payload=None):
            self._win._on_board_action(action, payload)

        def board_command_sync(self, action, payload=None, timeout=10.0):
            res = {}
            data = dict(payload or {})
            data["_result"] = res
            self._win._on_board_action(action, data)
            return res

        def write_log(self, _msg):
            pass

    with patch("memory.config_manager.update_config"), patch("memory.config_manager.save_hud_style"):
        win = MainWindow("")
        win.resize(1366, 768)
        win.show()
        _app.processEvents()
        player = _SyncPlayer(win)

        # 1) Day-1 intro
        intro = live_teacher.execute({"action": "introduce", "teacher_name": "Kandarp Sir", "grade": "Grade 10"}, player=player)
        assert "Veridic 1.0" in intro and "Kandarp Sir" in intro
        assert win._board._lesson_bar.isVisible() is True

        # 2) Start Grade 10 Quadratic Equations lesson (Page 1 written first + laser cues queued)
        start_msg = live_teacher.execute({
            "action": "start_lesson",
            "topic": "Quadratic Equations",
            "grade": "Grade 10",
        }, player=player)
        _app.processEvents()
        assert "Page 1" in start_msg
        assert win._board.canvas._hw_active is not None
        assert len(win._board.canvas._pending_laser_cues) > 0

        # Finish Page 1 writing -> laser fires automatically!
        win._board.canvas.finish_handwriting()
        _app.processEvents()
        assert win._board.canvas._ai_laser_active is True

        # 3) Explicit point command
        pt_msg = live_teacher.execute({"action": "point", "target": "ax^2", "mode": "circle", "label": "Quadratic"}, player=player)
        assert "ax^2" in pt_msg

        # 4) Move to fresh Page 2 (Page 1 preserved!)
        nxt_msg = live_teacher.execute({"action": "next_section"}, player=player)
        _app.processEvents()
        assert "Page 2" in nxt_msg
        assert len(win._board.canvas.pages) == 2
        assert "ax^2 + bx + c = 0" in (win._board.canvas.pages[0].get("ai_text") or "")

        # 5) Detour doubt -> dismiss
        live_teacher.execute({"action": "detour", "context": "What if a = 0?"}, player=player)
        assert len(win._board.canvas.pages) == 3
        live_teacher.execute({"action": "dismiss_detour"}, player=player)
        assert len(win._board.canvas.pages) == 2

        # 6) Pause / resume
        live_teacher.execute({"action": "pause"}, player=player)
        assert win._board._lesson_paused is True
        live_teacher.execute({"action": "resume"}, player=player)
        assert win._board._lesson_paused is False

        # 7) Finish & send EXACT written board PDF to Telegram synchronously (no race!)
        sent_calls = []
        with patch("core.telegram_n8n.send_document", side_effect=lambda p, **kw: (sent_calls.append((p, kw)) or (True, "Telegram accepted (200)"))):
            done_msg = live_teacher.execute({"action": "finish_and_send_pdf"}, player=player)
        assert "sent it to Telegram" in done_msg
        assert len(sent_calls) == 1
        pdf_sent = Path(sent_calls[0][0])
        assert pdf_sent.is_file() and pdf_sent.read_bytes().startswith(b"%PDF-")

        import pymupdf
        with pymupdf.open(str(pdf_sent)) as doc:
            # Branded Veridic Study Pack: 1 Cover + 2 Taught Board Pages + 1 Homework/Recap = 4 pages (detour excluded!)
            assert len(doc) == 4

        # 8) Honest reporting when Telegram send fails (PDF still saved locally!)
        with patch("core.telegram_n8n.send_document", return_value=(False, "Telegram chat ID is not configured")):
            fail_msg = live_teacher.execute({"action": "finish_and_send_pdf"}, player=player)
        assert "saved it locally" in fail_msg and "failed" in fail_msg

        # 9) End lesson cleanly hides live lesson bar
        live_teacher.execute({"action": "stop"}, player=player)
        _app.processEvents()
        assert win._board._lesson_bar.isVisible() is False

        # Also verify repaired smart_board.py side_by_side & send_board_pdf
        with patch("core.telegram_n8n.send_document", return_value=(True, "ok")):
            sb_pdf_msg = smart_board.run({"action": "send_board_pdf", "topic": "Quadratic Equations"}, player=player)
        assert "sent" in sb_pdf_msg.lower()

        sb_sbs_msg = smart_board.run({"action": "side_by_side", "topic": "concave mirror ray diagram", "content": "1/f = 1/v + 1/u"}, player=player)
        assert "side-by-side" in sb_sbs_msg.lower() or "diagram" in sb_sbs_msg.lower()

        win.close()
        win.deleteLater()
        _app.processEvents()


def test_board_modules_still_have_zero_hex_literals():
    gui_dir = Path(__file__).resolve().parents[1] / "gui"
    for name in ("blackboard.py", "board_browser.py", "board_templates.py"):
        text = (gui_dir / name).read_text(encoding="utf-8")
        assert not re.findall(r"#[0-9a-fA-F]{6}\b", text), name
    core_lt = (Path(__file__).resolve().parents[1] / "core" / "live_teacher.py").read_text(encoding="utf-8")
    assert not re.findall(r"#[0-9a-fA-F]{6}\b", core_lt)
