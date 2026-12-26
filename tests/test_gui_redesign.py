"""Targeted tests for the next-generation JARVIS desktop redesign."""
import os
import re
import time
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication

from gui.look import LOOK
from gui.message import CodeHighlighter, add_message_text
from gui.theme import C, _TONES, is_light, set_appearance
from gui.widgets import StatusPill
from gui.window import MainWindow
from gui.workspace import CommandPalette, SettingsDialog

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def win():
    with patch.object(MainWindow, "_check_config", return_value=True), \
         patch("gui.window._read_full_config", return_value={"assistant_name": "JARVIS", "user_name": ""}):
        w = MainWindow("")
    w.hud.hud_style = "face"
    w.show()
    _app.processEvents()
    with patch("memory.config_manager.update_config"):
        yield w
    w.close()
    w.deleteLater()
    _app.processEvents()


def test_no_hex_literals_anywhere_in_gui():
    gui_dir = Path(__file__).resolve().parent.parent / "gui"
    hex_rx = re.compile(r"#[0-9a-fA-F]{6}\b")
    bad = []
    for path in sorted(gui_dir.rglob("*.py")):
        if path.name in ("theme.py", "style.py"):
            continue
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if hex_rx.search(line):
                bad.append(f"{path.relative_to(gui_dir)}:{lineno}: {line.strip()}")
    assert bad == []


def test_status_pill_fits_text_without_excess_width():
    pill = StatusPill()
    pill.set_state("IDLE")
    w_idle = pill.width()
    pill.set_state("PROCESSING")
    w_proc = pill.width()
    assert 72 <= w_idle < w_proc <= 180


def test_no_duplicate_caption_in_conversation_mode(win):
    win._log_sig.emit("You: Hello")
    _app.processEvents()
    win._apply_caption("Streaming reply...")
    _app.processEvents()
    # With the Chat drawer closed, caption stays visible beneath the full-size Avatar.
    assert not win._chat_open
    assert win.hud.show_caption is True
    assert win._chat_unread >= 1
    # Opening the Chat drawer moves live streaming text there (no duplicate caption).
    win._toggle_chat_drawer()
    _app.processEvents()
    assert win._chat_open
    assert win.hud.show_caption is False
    assert win._chat._partial.text() == "Streaming reply..."
    assert win.hud._caption_text == "Streaming reply..."
    # Voice mode hides drawer and re-enables caption directly beneath the avatar.
    win._toggle_voice()
    assert win.hud.show_caption is True


def test_composer_contextual_voice_and_send(win):
    assert win._composer_voice_btn.isVisible()
    assert not win._send_btn.isEnabled()
    win._input.setText("Summarize my notes")
    _app.processEvents()
    assert win._send_btn.isEnabled()
    assert not win._composer_voice_btn.isVisible()
    win._apply_state("SPEAKING")
    _app.processEvents()
    assert win._interrupt_btn.isVisible()


def test_code_card_and_highlighter(win):
    from PyQt6.QtWidgets import QFrame, QPlainTextEdit, QPushButton, QVBoxLayout
    host = QFrame()
    lay = QVBoxLayout(host)
    add_message_text(lay, "Here is code:\n\n```python\ndef add(a, b):\n    return a + b\n```", markdown=True)
    cards = host.findChildren(QFrame, "CodeCard")
    assert len(cards) == 1
    editors = cards[0].findChildren(QPlainTextEdit)
    assert len(editors) == 1
    assert isinstance(getattr(editors[0], "_highlighter", None), CodeHighlighter)
    copy_btns = [b for b in cards[0].findChildren(QPushButton) if b.text() == "Copy"]
    assert len(copy_btns) == 1
    copy_btns[0].click()
    assert QApplication.clipboard().text() == "def add(a, b):\n    return a + b"
    assert copy_btns[0].text() == "Copied"
    host.deleteLater()


def test_markdown_blocks_html_and_images():
    from PyQt6.QtWidgets import QFrame, QLabel, QVBoxLayout
    host = QFrame()
    lay = QVBoxLayout(host)
    add_message_text(lay, "<script>alert(1)</script>\n\n![img](file:///etc/passwd)\n\nSafe **bold**", markdown=True)
    html_text = "".join(lbl.text() for lbl in host.findChildren(QLabel))
    assert "<script" not in html_text.lower()
    assert "<img" not in html_text.lower()
    assert "bold" in html_text
    host.deleteLater()


def test_error_recovery_and_code_job_timeline(win):
    win._show_content("Connection unavailable", "Check provider settings.")
    assert win._content_panel.isVisible()
    assert win._content_panel._footer.count() >= 2
    win._show_code_job({
        "status": "writing",
        "request": "Refactor helper",
        "started": time.time() - 5,
        "files": {"gui/sample.py": {"state": "writing", "action": "edit", "what": "Update layout"}},
        "steps": [(1.2, "Read files"), (3.4, "Editing helper")],
    })
    rendered = win._content_display.toPlainText()
    assert "Completed" in rendered
    assert "Running" in rendered
    assert "Pending" in rendered
    assert "Refactor helper" in rendered


def test_floating_mode_pin_and_compact_input(win):
    avatar = win.hud._avatar
    win._toggle_float()
    assert win._mode == "floating"
    assert win.hud._avatar is avatar
    assert win._voice_dock.isVisible()
    assert win._pin_btn.isVisible()
    assert win._float_input_bar.isHidden()
    win._toggle_float_input()
    assert win._float_input_bar.isVisible()
    win._toggle_float_pin()
    assert not win._float_pinned
    assert not (win.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)
    win._toggle_float()
    assert win._mode == "assistant"
    assert win.hud._avatar is avatar


def test_settings_dialog_and_command_palette_construct(win):
    dlg = SettingsDialog(win)
    assert len(dlg._nav_btns) == 9
    dlg._select(1)
    assert dlg._stack.currentIndex() == 1
    dlg.close()
    dlg.deleteLater()

    called = []
    pal = CommandPalette([("Test action", "Quick", "chat", lambda: called.append(True))], parent=win)
    pal._filter("test")
    assert pal._list.count() == 1
    pal._run_selected()
    pal.deleteLater()


def test_light_dark_switch_preserves_avatar_and_contrast(win):
    avatar = win.hud._avatar
    with patch.dict(LOOK, {"appearance": "light"}):
        win._on_look_changed("appearance")
        assert is_light()
        assert win.hud._avatar is avatar
    with patch.dict(LOOK, {"appearance": "dark"}):
        win._on_look_changed("appearance")
        assert not is_light()
        assert win.hud._avatar is avatar
    # Check primary & secondary text contrast >= 4.5:1 on main surfaces
    def lum(h):
        h = h.lstrip("#")
        rgb = [int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
        rgb = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
        return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]

    def cr(a, b):
        l1, l2 = lum(a), lum(b)
        return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)

    for idx in (0, 1):
        for fg in ("TEXT", "TEXT_MED", "MUTED"):
            for bg in ("BG", "PANEL", "PANEL2", "CARD_BG"):
                assert cr(_TONES[fg][idx], _TONES[bg][idx]) >= 4.5, f"{fg} on {bg} mode={idx}"


def test_responsive_avatar_heights(win):
    with patch.dict(LOOK, {"motion": "off"}):
        for w, h in ((1280, 720), (1366, 768), (1440, 900), (1920, 1080)):
            win.resize(w, h)
            _app.processEvents()
            assert 300 <= win.hud.face_height <= 440
        win._toggle_voice()
        _app.processEvents()
        assert 340 <= win.hud.face_height <= 480
        win._toggle_voice()
        _app.processEvents()
        win._log_sig.emit("You: Check height")
        win._set_chat_open(True)
        _app.processEvents()
        # Even with the right-side Chat drawer open, Avatar stays large & visible.
        assert 250 <= win.hud.face_height <= 380
        assert win._transcript.isVisible()


def test_avatar_orb_interchange_and_shared_session(win):
    from memory.config_manager import HUD_STYLES
    assert "face" in HUD_STYLES and "orb" in HUD_STYLES
    av = win.hud._avatar
    orb = win.hud._orb
    assert av is not None and orb is not None
    with patch("memory.config_manager.save_hud_style") as save_mock:
        win._set_hud_style("orb")
        _app.processEvents()
        assert win.hud.hud_style == "orb"
        assert win._style_switch._current == "orb"
        save_mock.assert_called_with("orb")
        # Both live instances preserved (zero reload, shared session).
        assert win.hud._avatar is av
        assert win.hud._orb is orb
        # Orb steps smoothly across states & reacts to audio without raising.
        for st, spk, mut, lv in (
            ("IDLE", False, False, 0.0),
            ("LISTENING", False, False, 0.25),
            ("PROCESSING", False, False, 0.0),
            ("SPEAKING", True, False, 0.72),
            ("IDLE", False, True, 0.5),
        ):
            win._apply_state(st)
            win.hud.set_audio_level(lv)
            orb.step(0.016, lv, speaking=spk, muted=mut, state=st, v_open=0.6)
        pm = win.hud.grab()
        assert pm.width() > 0 and pm.height() > 0
        # Switch back cleanly via ModeSwitch signal path.
        win._style_switch.picked.emit("face")
        _app.processEvents()
        assert win.hud.hud_style == "face"
        assert win.hud._avatar is av
        save_mock.assert_called_with("face")


def test_orb_module_has_no_hex_literals():
    from pathlib import Path
    import re
    text = Path(__file__).resolve().parents[1].joinpath("gui", "orb.py").read_text(encoding="utf-8")
    assert not re.findall(r"#[0-9a-fA-F]{6}\b", text)


def test_resizable_panes_via_splitters(win):
    from gui.workspace import FluidSplitter
    assert isinstance(win._main_split, FluidSplitter)
    assert isinstance(win._stage_split, FluidSplitter)
    assert win._main_split.opaqueResize() and win._stage_split.opaqueResize()
    assert not win._main_split.childrenCollapsible() and not win._stage_split.childrenCollapsible()
    # Resize sidebar wider & chat drawer wider, verify widths stick across refresh/toggle.
    win.resize(1440, 900)
    win._set_chat_open(True)
    _app.processEvents()
    win._main_split.setSizes([320, 1100, 0])
    win._on_main_split_moved(320, 1)
    win._stage_split.setSizes([600, 488])
    win._on_stage_split_moved(600, 1)
    _app.processEvents()
    assert win._pane_widths["sidebar"] >= 300
    assert win._pane_widths["chat"] >= 460
    # Close & reopen chat drawer — user's dragged width is preserved.
    win._set_chat_open(False)
    win._set_chat_open(True)
    _app.processEvents()
    assert win._stage_split.sizes()[1] >= 460
