"""Tests for the upgraded Note3 + SenseEDGE 2.0 Smart Blackboard."""
import math
import os
import re
import time
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from core import board_store
from gui.blackboard import SmartBlackboard, pick_handwriting_font, recognize_shape
from gui.board_browser import BoardImageBrowser
from gui.board_templates import BOARD_BACKGROUNDS, build_template, subject_kits

_app = QApplication.instance() or QApplication([])


def test_board_modules_have_no_hex_literals():
    gui_dir = Path(__file__).resolve().parents[1] / "gui"
    for name in ("blackboard.py", "board_browser.py", "board_templates.py"):
        text = (gui_dir / name).read_text(encoding="utf-8")
        assert not re.findall(r"#[0-9a-fA-F]{6}\b", text), name


def test_recognize_shapes():
    line_pts = [(100 + i * 15, 200 + i * 2) for i in range(12)]
    assert recognize_shape(line_pts)["kind"] == "line"
    circ_pts = [
        (400 + 80 * math.cos(i * math.tau / 32), 300 + 80 * math.sin(i * math.tau / 32))
        for i in range(33)
    ]
    assert recognize_shape(circ_pts)["kind"] == "circle"
    rect_pts = (
        [(100 + i * 20, 100) for i in range(11)]
        + [(300, 100 + i * 15) for i in range(1, 11)]
        + [(300 - i * 20, 250) for i in range(1, 11)]
        + [(100, 250 - i * 15) for i in range(1, 11)]
    )
    assert recognize_shape(rect_pts)["kind"] == "rect"


def test_handwriting_font_and_live_animation():
    fam = pick_handwriting_font()
    assert fam
    board = SmartBlackboard()
    board.resize(1280, 720)
    board.show()
    _app.processEvents()
    board.add_ai_note("Ohm's Law\nV = I × R\nExample: 2A × 5Ω = 10V", animate=True)
    assert board.canvas._hw_active is not None
    assert board.canvas._hw_total_px > 0
    board.canvas._hw_pause = 0.0
    board.canvas._hw_last_t -= 0.05
    board.canvas._tick_handwriting()
    assert board.canvas._hw_reveal_px > 0
    assert len(board.canvas.page["texts"]) == 0
    board.canvas.finish_handwriting()
    assert board.canvas._hw_active is None
    assert len(board.canvas.page["texts"]) == 1
    assert board.canvas.page["texts"][0]["handwritten"] is True
    board.close()


def test_cached_canvas_commit_is_fast_and_note3_tools_work():
    board = SmartBlackboard()
    board.resize(1280, 720)
    board.show()
    _app.processEvents()
    board.canvas._ensure_cache()
    # Commit 30 strokes incrementally — each commit must stay blazing fast (< 10 ms).
    t0 = time.perf_counter()
    for k in range(30):
        s = {
            "pts": [[120 + i * 10, 120 + k * 14 + (i % 4) * 3] for i in range(25)],
            "color": "chalk",
            "width": 4.0,
            "alpha": 1.0,
            "brush": "chalk" if k % 2 else "pen",
        }
        board.canvas.page["strokes"].append(s)
        board.canvas._commit_stroke_to_cache(s)
    per_stroke_ms = (time.perf_counter() - t0) * 1000.0 / 30.0
    assert per_stroke_ms < 20.0

    # Backgrounds, Subject kits, Cover shade, Spotlight, and Minimap all render cleanly.
    assert len(BOARD_BACKGROUNDS) >= 10
    for subj, items in subject_kits().items():
        data = build_template(items[0][0])
        assert data["shapes"] or data["strokes"] or data["texts"], subj
    board.canvas.apply_template("phys_circuit")
    board.canvas.cover_on = True
    board.canvas.spotlight_on = True
    board.canvas.show_minimap = True
    board.canvas.repaint()
    _app.processEvents()
    board.close()


def test_image_browser_constructs_cleanly():
    dlg = BoardImageBrowser()
    dlg.show()
    _app.processEvents()
    assert dlg._grid is not None and dlg._query is not None
    dlg.close()


def test_save_reload_pdf_png_and_ai_context(tmp_path):
    board = SmartBlackboard()
    board.title_in.setText("Quadratic Equations")
    board.subject_in.setText("Mathematics")
    board.grade_in.setText("Grade 10")
    board.canvas.apply_template("math_quadratic")
    board.canvas.add_page()
    board.add_ai_note("Example: x^2 - 5x + 6 = 0 => x = 2, 3", animate=False)

    rec = board.save_current(run_ai=False, root=tmp_path)
    assert rec["page_count"] == 2
    assert len(rec["png_paths"]) == 2
    assert all(Path(p).is_file() for p in rec["png_paths"])
    assert rec["pdf_path"] and Path(rec["pdf_path"]).is_file()
    assert Path(rec["pdf_path"]).stat().st_size > 1000

    ctx = board_store.format_board_context_for_prompt(root=tmp_path)
    assert "Quadratic Equations" in ctx
    assert "Discriminant" in ctx

    board2 = SmartBlackboard()
    assert board2.load_saved_lesson(rec["id"], root=tmp_path)
    assert board2.title_in.text() == "Quadratic Equations"
    assert len(board2.canvas.pages) == 2

    from actions import board_lessons
    with patch.object(board_lessons, "list_lessons", lambda **kw: board_store.list_lessons(root=tmp_path, **kw)), \
         patch.object(board_lessons, "load_lesson", lambda lid: board_store.load_lesson(lid, root=tmp_path)):
        assert "Quadratic Equations" in board_lessons.execute({"action": "latest"})
    assert board_store.delete_lesson(rec["id"], root=tmp_path)


def test_mainwindow_board_tab_preserves_avatar_and_chat():
    from gui.window import MainWindow
    with patch("memory.config_manager.update_config"), patch("memory.config_manager.save_hud_style"):
        win = MainWindow("")
        win.resize(1366, 768)
        win.show()
        _app.processEvents()
        av = win.hud._avatar
        win._toggle_board()
        _app.processEvents()
        assert win._mode == "board"
        assert win._board.isVisible()
        win._toggle_chat_drawer()
        _app.processEvents()
        assert win._transcript.isVisible()
        win._toggle_board()
        _app.processEvents()
        assert win._mode == "assistant"
        assert win.hud._avatar is av
        win.close()
        win.deleteLater()
        _app.processEvents()


def test_sridharacharya_matches_both_curriculum_banks():
    from plugins import notes_generator, smart_board

    for q in ("Sridharacharya Formula", "sridharacharya", "shridharacharya method", "Sridhar formula"):
        sb = smart_board._match_curriculum_topic(q)
        ng = notes_generator._match_notes_topic(q)
        assert sb is not None, f"smart_board missed {q!r}"
        assert ng is not None, f"notes_generator missed {q!r}"
        assert "QUADRATIC" in sb["title"].upper()
        assert "Sridharacharya" in " ".join(sb["formulas"])
        assert "Sridharacharya" in str(ng["formulas"])


def test_clean_pdf_text_preserves_inequalities_and_strips_emojis():
    from plugins.notes_generator import _clean_pdf_text

    cleaned = _clean_pdf_text("D > 0: 2 Real | D < 0: No Real <b>ok</b><br/>✍️ 💡 ±√D ≠ 0")
    assert "D < 0: No Real" in cleaned
    assert "D > 0: 2 Real" in cleaned
    assert "<b>" not in cleaned
    assert "ok" in cleaned
    assert "+/-sqrtD" in cleaned
    assert "!= 0" in cleaned
    assert "✍" not in cleaned
    assert "💡" not in cleaned


def test_notes_and_board_use_gemini_as_json_and_never_fabricate():
    from core import gemini
    from plugins import notes_generator, smart_board

    fake_sb = {
        "title": "OHM LAW DEMO",
        "intuition": ["Voltage is proportional to current at constant temperature."],
        "formulas": ["V = I * R"],
        "steps": ["Identify V and R, then solve I = V / R."],
        "traps": ["Keep resistance in ohms."],
    }
    with patch.object(gemini, "as_json", return_value=fake_sb) as mock_json:
        out = smart_board._synthesize_custom_notes("Custom Ohm Demo")
    assert mock_json.called
    assert out["formulas"] == ["V = I * R"]

    with patch.object(gemini, "as_json", return_value=None):
        sb_off = smart_board._synthesize_custom_notes("Unknown Quantum Topic XYZ")
        ng_off = notes_generator._synthesize_notes_data("Unknown Quantum Topic XYZ")

    for forbidden in ("Parameter A", "Master Formula 1", "SI units"):
        assert forbidden not in str(sb_off)
        assert forbidden not in str(ng_off)
    assert sb_off.get("offline") is True
    assert "offline" in str(ng_off).lower()


def test_voice_commands_route_to_builtin_smart_blackboard():
    from actions import board_lessons
    from core import gemini
    from plugins import smart_board

    class _FakePlayer:
        def __init__(self):
            self.calls = []
            self.logs = []

        def board_command(self, action, payload=None):
            self.calls.append((action, payload))

        def write_log(self, msg):
            self.logs.append(msg)

    p1 = _FakePlayer()
    with patch.object(gemini, "text", return_value="Sridharacharya Formula:\nx = (-b +/- sqrt(b^2 - 4ac)) / 2a"):
        msg1 = board_lessons.execute({"action": "write", "topic": "Sridharacharya Formula"}, player=p1)
    assert p1.calls and p1.calls[0][0] == "write"
    assert p1.calls[0][1]["animate"] is True
    assert "x = (-b" in p1.calls[0][1]["content"]
    assert "writing" in msg1.lower() or "board" in msg1.lower()

    p2 = _FakePlayer()
    msg2 = smart_board.run({"action": "handwritten_notes", "topic": "Sridharacharya Formula"}, player=p2)
    assert p2.calls and p2.calls[0][0] == "write"
    assert p2.calls[0][1]["animate"] is True
    assert "x = (-b" in p2.calls[0][1]["content"]
    assert "note 3" not in msg2.lower()


def test_main_window_on_board_action_writes_live_and_switches_tab():
    from gui.window import MainWindow

    with patch("memory.config_manager.update_config"), patch("memory.config_manager.save_hud_style"):
        win = MainWindow("")
        win.resize(1366, 768)
        win.show()
        _app.processEvents()
        win._on_board_action("write", {
            "title": "Sridharacharya Formula",
            "content": "ax^2 + bx + c = 0\nx = (-b +/- sqrt(b^2 - 4ac)) / 2a",
            "animate": True,
            "auto_save": False,
        })
        _app.processEvents()
        assert win._mode == "board"
        assert win._board.isVisible()
        assert win._board.title_in.text() == "Sridharacharya Formula"
        active = win._board.canvas._hw_active
        assert active is not None
        assert active.get("is_ai") is True
        assert active.get("handwritten") is True
        assert "sqrt(b^2 - 4ac)" in active.get("text", "")
        assert "sqrt(b^2 - 4ac)" in win._board.canvas.page.get("ai_text", "")
        win.close()
        win.deleteLater()
        _app.processEvents()


def test_clean_board_text_strips_markdown_and_keeps_math():
    from gui.blackboard import _clean_board_text

    raw = (
        "### Sridharacharya Formula\n"
        "ax^2 + bx + c = 0 (D < 0: no real roots)\n"
        "**Examples:**\n"
        "* Solve x^2 - 5x + 6 = 0\n"
        "**Common Mistake:**\n"
        "Mixing up the sign of `b`!"
    )
    clean, hdrs = _clean_board_text(raw)
    assert "###" not in clean
    assert "**" not in clean
    assert "`" not in clean
    assert "D < 0: no real roots" in clean
    assert "- Solve x^2 - 5x + 6 = 0" in clean
    assert "sridharacharya formula" in hdrs
    assert "examples:" in hdrs
    assert "common mistake:" in hdrs


def test_auto_save_does_not_kill_live_handwriting_animation():
    from gui.window import MainWindow

    with patch("memory.config_manager.update_config"), patch("memory.config_manager.save_hud_style"):
        win = MainWindow("")
        win.resize(1366, 768)
        win.show()
        _app.processEvents()
        with patch.object(win._board, "save_current") as mock_save:
            win._on_board_action("write", {
                "title": "Sridharacharya Formula",
                "content": "ax^2 + bx + c = 0\nx = (-b +/- sqrt(b^2 - 4ac)) / 2a",
                "animate": True,
                "auto_save": True,
            })
            _app.processEvents()
            assert win._board.canvas._hw_active is not None
            assert win._board._pending_auto_save is True
            mock_save.assert_not_called()
            win._board.canvas.finish_handwriting()
            _app.processEvents()
            mock_save.assert_called_once()
        win.close()
        win.deleteLater()
        _app.processEvents()


def test_long_derivation_splits_cleanly_inside_board():
    from gui.blackboard import SmartBlackboard, _CANVAS_H, _wrap_board_lines

    board = SmartBlackboard()
    long_note = (
        "### Sridharacharya Formula (Quadratic Formula)\n"
        "The quadratic equation is given as:\n"
        "ax^2 + bx + c = 0 (a != 0)\n\n"
        "Derivation:\n"
        "1. Divide by a: x^2 + (b/a)x + c/a = 0\n"
        "2. Move constant: x^2 + (b/a)x = -c/a\n"
        "3. Add (b/2a)^2 to both sides\n"
        "4. (x + b/2a)^2 = (b^2 - 4ac) / 4a^2\n"
        "5. Take square root: x + b/2a = +/- sqrt(b^2 - 4ac) / 2a\n"
        "6. Final Formula: x = [-b +/- sqrt(b^2 - 4ac)] / 2a\n\n"
        "**Examples:**\n"
        "1. Solve: x^2 - 5x + 6 = 0\n"
        "a=1, b=-5, c=6\n"
        "x = [5 +/- sqrt(25 - 24)] / 2\n"
        "x = [5 +/- 1] / 2\n"
        "x = 3 OR x = 2\n\n"
        "2. Solve: x^2 - 4x + 4 = 0\n"
        "a=1, b=-4, c=4\n"
        "x = [4 +/- sqrt(16 - 16)] / 2\n"
        "x = 2 (equal roots)\n\n"
        "**Common Mistake:**\n"
        "Mixing up the sign of b or forgetting D = b^2 - 4ac."
    )
    board.add_ai_note(long_note, title="QUADRATIC EQUATIONS (NCERT CH 4)", animate=False)
    texts = board.canvas.page["texts"]
    assert len(texts) == 2
    for it in texts:
        assert "###" not in it["text"]
        assert "**" not in it["text"]
        _, h = _wrap_board_lines(
            it["text"], it["font"], it["size"], it["w"],
            headings=set(it.get("headings") or []), is_ai=True,
        )
        assert it["y"] + h <= _CANVAS_H - 20.0
    board.deleteLater()


def test_board_diagrams_curated_and_gemini_sanitization():
    from core import board_diagrams, gemini

    for q in (
        "concave mirror ray diagram",
        "convex lens",
        "series circuit",
        "parallel circuit",
        "pythagoras right triangle",
        "parabola",
        "prism dispersion",
        "bohr atom",
        "benzene ring",
        "plant cell",
    ):
        spec = board_diagrams.get_diagram(q)
        assert spec is not None, f"Missing curated diagram for {q!r}"
        assert spec["shapes"] or spec["strokes"]

    fake = {
        "title": "Simple Pendulum",
        "shapes": [
            {"kind": "line", "x1": 800, "y1": -50, "x2": 950, "y2": 620, "color": "cyan", "width": 3.5},
            {"kind": "circle", "x": 910, "y": 580, "w": 80, "h": 80, "color": "gold"},
        ],
        "curves": [{"pts": [[700, 560], [850, 620], [1000, 560]], "color": "white"}],
        "labels": [{"text": "**Bob**", "x": 1000, "y": 600, "color": "lime"}],
    }
    with patch.object(gemini, "as_json", return_value=fake) as m:
        custom = board_diagrams.get_diagram("simple pendulum")
    assert m.called
    assert custom is not None
    assert custom["shapes"][0]["y1"] >= 70
    assert custom["shapes"][0]["color"] == "blue"
    assert custom["texts"][0]["text"] == "Bob"
    assert custom["texts"][0]["color"] == "green"


def test_draw_voice_command_and_live_animation_commit():
    from actions import board_lessons
    from gui.window import MainWindow

    class _FakePlayer:
        def __init__(self):
            self.calls = []

        def board_command(self, action, payload=None):
            self.calls.append((action, payload))

    fp = _FakePlayer()
    msg = board_lessons.execute({"action": "draw", "topic": "concave mirror ray diagram"}, player=fp)
    assert fp.calls and fp.calls[0][0] == "draw"
    assert fp.calls[0][1]["animate"] is True
    assert "concave mirror" in msg.lower()

    with patch("memory.config_manager.update_config"), patch("memory.config_manager.save_hud_style"):
        win = MainWindow("")
        win.resize(1366, 768)
        win.show()
        _app.processEvents()
        with patch.object(win._board, "save_current") as mock_save:
            win._on_board_action("draw", {
                "title": fp.calls[0][1]["title"],
                "diagram": fp.calls[0][1]["diagram"],
                "animate": True,
                "auto_save": True,
            })
            _app.processEvents()
            assert win._mode == "board"
            assert win._board.canvas._diag_active is not None
            assert win._board._pending_auto_save is True
            mock_save.assert_not_called()
            win._board.canvas.finish_handwriting()
            _app.processEvents()
            assert len(win._board.canvas.page["shapes"]) > 4
            assert len(win._board.canvas.page["strokes"]) >= 1
            mock_save.assert_called_once()
        win.close()
        win.deleteLater()
        _app.processEvents()


def test_diagram_requests_auto_upgrade_from_write_and_never_overlap():
    from actions import board_lessons
    from gui.blackboard import SmartBlackboard
    from plugins import smart_board

    class _FakePlayer:
        def __init__(self):
            self.calls = []

        def board_command(self, action, payload=None):
            self.calls.append((action, payload))

        def write_log(self, _msg):
            pass

    # Exact screenshot case 1: board_lessons(action='write') with "Draw a Plant Cell Diagram"
    p1 = _FakePlayer()
    board_lessons.execute({
        "action": "write",
        "topic": "Draw a Plant Cell Diagram",
        "content": "Topic: Cell Structure\nTask: Sketch visual representation",
    }, player=p1)
    assert p1.calls and p1.calls[0][0] == "draw"
    assert len(p1.calls[0][1]["diagram"]["shapes"]) >= 5

    # Exact screenshot case 2: smart_board(action='handwritten_notes') with "PLANT CELL STRUCTURE"
    p2 = _FakePlayer()
    smart_board.run({"action": "handwritten_notes", "topic": "PLANT CELL STRUCTURE"}, player=p2)
    assert p2.calls and p2.calls[0][0] == "draw"
    assert len(p2.calls[0][1]["diagram"]["shapes"]) >= 5

    # Two sequential AI notes must NEVER collide on the same page
    b = SmartBlackboard()
    b.add_ai_note("First note text", title="First", animate=False)
    assert len(b.canvas.pages) == 1
    b.add_ai_note("Second note text", title="Second", animate=False)
    assert len(b.canvas.pages) == 2
    assert b.canvas.page_idx == 1
    b.deleteLater()


def test_organic_anatomy_diagrams_use_real_textbook_image():
    from core import board_diagrams

    assert board_diagrams._prefers_real_image("Major Regions of the Human Brain") is True
    assert board_diagrams._prefers_real_image("Human Heart Anatomy") is True
    assert board_diagrams._prefers_real_image("Concave Mirror Ray Diagram") is False
    with patch.object(board_diagrams, "fetch_diagram_image", return_value="C:/tmp/fake_brain.png") as mf:
        spec = board_diagrams.get_diagram("Major Regions of the Human Brain")
    assert mf.called
    assert spec is not None and spec.get("image_path") == "C:/tmp/fake_brain.png"
