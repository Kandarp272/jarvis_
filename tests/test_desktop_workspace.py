"""Exercise the production window without starting capture devices or an AI provider."""
import os
import threading
import time
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication
from gui.look import LOOK
from gui.theme import C
from gui.window import MainWindow


@pytest.fixture
def desktop():
    app = QApplication.instance() or QApplication([])
    with patch.object(MainWindow, "_check_config", return_value=True):
        window = MainWindow("")
    window.show()
    app.processEvents()
    with patch("memory.config_manager.update_config"):
        yield window
    window.close()
    window.deleteLater()
    app.processEvents()


def test_playback_clock_survives_layout_transitions(desktop):
    window = desktop
    hud = window.hud
    avatar = hud._avatar
    assert avatar is not None
    hud._tmr.stop()
    window._apply_state("SPEAKING")
    frames = [(0.7, 0.4, -0.2), (0.3, 0.8, 0.4)]
    onset = time.time() + 1
    hud.push_visemes(frames, .02, onset)
    timers = len(hud.findChildren(QTimer))
    for _ in range(8):
        window._toggle_voice()
        window._toggle_float()
        assert window._mode == "floating"
        window._toggle_float()
        window._toggle_voice()
    assert hud._avatar is avatar and hud._visemes == (frames, onset, .02)
    assert len(hud.findChildren(QTimer)) == timers
    with patch.object(avatar, "step", wraps=avatar.step) as step:
        with patch("gui.hud.time.time", return_value=onset - .001):
            hud._step()
        assert step.call_args.kwargs["v_seq"] is None
        with patch("gui.hud.time.time", return_value=onset + .001):
            hud._step()
        assert step.call_args.kwargs["v_seq"] == frames[:1]
        with patch("gui.hud.time.time", return_value=onset + .021):
            hud._step()
        assert step.call_args.kwargs["v_seq"] == frames[1:]
    window._apply_state("LISTENING")
    assert hud._visemes is None
    hud.set_audio_level(.9)
    with patch.object(avatar, "step", wraps=avatar.step) as step:
        hud._step()
    assert not step.call_args.kwargs["speaking"]


def test_composer_history_and_media(desktop):
    got = []
    delivered = threading.Event()

    def receive(text):
        got.append(text)
        delivered.set()

    desktop.on_text_command = receive
    desktop.on_new_conversation = lambda: True
    edit = desktop._input
    edit.setText("One")
    edit.moveCursor(edit.textCursor().MoveOperation.End)
    QTest.keyClick(edit, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    QTest.keyClicks(edit, "Two")
    QTest.keyClick(edit, Qt.Key.Key_Return)
    assert delivered.wait(2)
    assert got == ["One\nTwo"]
    assert desktop._chat.isVisible()
    desktop._caption_sig.emit("Partial response")
    assert desktop._chat._partial.text() == "Partial response"
    avatar = desktop.hud._avatar
    desktop._on_cam_stream(True)
    assert desktop._hud_cam_stack.currentIndex() == 1
    desktop._on_cam_stream(False)
    assert desktop._hud_cam_stack.currentWidget() is desktop.hud
    assert desktop.hud._avatar is avatar
    desktop._new_chat()
    assert desktop._home.isVisible()
    desktop._on_nav("history")
    assert "One\nTwo" in desktop._history_text.toPlainText()


def test_theme_sensors_and_confirmation(desktop):
    avatar = desktop.hud._avatar
    with patch.dict(LOOK, {"appearance":"light"}), patch("gui.window._read_full_config", return_value={}):
        desktop._on_look_changed("appearance")
        assert C.BG == "#fafafa"
        assert desktop.hud._avatar is avatar
    desktop._on_look_changed("appearance")
    desktop._on_sensors_changed({"camera":["fixture"], "screen":["fixture"]})
    assert desktop._sensor_bar.isVisible() and "Camera" in desktop._sensor_lbl.text()
    desktop._on_sensors_changed({})
    assert desktop._sensor_bar.isHidden()
    desktop._show_confirm_banner("Review action", "Fixture request")
    desktop._workspace_shortcut(desktop._toggle_float)
    assert desktop._mode == "assistant"
    desktop._hide_confirm_banner()


def test_face_gaze_blink_and_media_return(desktop, tmp_path):
    from PyQt6.QtGui import QImage
    hud = desktop.hud
    avatar = hud._avatar
    hud._tmr.stop()
    hud.glance(.4, -.2, 1.0)
    assert avatar._glance[:2] == (.4, -.2)
    avatar._blink_at = 0
    avatar._blink = 0
    desktop._apply_state("LISTENING")
    hud._step()
    assert avatar._blink > 0
    image = QImage(80, 60, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.blue)
    path = tmp_path / "still.png"
    assert image.save(str(path))
    desktop._on_image_open(str(path), "Still")
    desktop._on_cam_stream(False)
    assert desktop._hud_cam_stack.currentIndex() == 2
    desktop._on_video_close()
    assert desktop._hud_cam_stack.currentWidget() is hud
    assert hud._avatar is avatar and not hud.grab().isNull()
