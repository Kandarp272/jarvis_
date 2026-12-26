"""Capture the real desktop shell with local fixtures, without starting a live session."""
import os
import sys
import time
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if Path("C:/Windows/Fonts").is_dir():
    os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
from PyQt6.QtCore import QEventLoop, QTimer
from PyQt6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from gui.look import LOOK
from gui.window import MainWindow
from gui.workspace import SettingsDialog

app = QApplication.instance() or QApplication([])
app.setStyle("Fusion")
out = ROOT / "design-evidence" / "screenshots"
out.mkdir(exist_ok=True, parents=True)


def settle(ms=420):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def capture(name, widget):
    settle()
    if not widget.grab().save(str(out / f"desktop-{name}.png")):
        raise RuntimeError(name)


def main():
    with patch("memory.config_manager.update_config"), patch("memory.config_manager.save_hud_style"), patch("gui.window._read_full_config", return_value={}), patch.object(MainWindow, "_check_config", return_value=True):
        win = MainWindow("")
        win.hud.hud_style = "face"
        win.show()
        win._input.setFocus()
        win._apply_state("IDLE")
        for width, height in ((1280,720),(1366,768),(1440,900),(1920,1080)):
            win.resize(width,height)
            capture(f"home-{width}x{height}", win)
        win.resize(1366,768)
        LOOK["appearance"] = "light"
        win._on_look_changed("appearance")
        capture("light", win)
        LOOK["appearance"] = "dark"
        win._on_look_changed("appearance")
        win._nav_rail.fold(True, False)
        capture("sidebar", win)
        win._nav_rail.fold(False, False)
        win._log_sig.emit("You: How do I count the lines in a Python file?")
        win._log_sig.emit(f"{win._assistant_name}: Open the file and iterate over its lines.\n\n```python\nwith open('example.py') as source:\n    count = sum(1 for line in source)\n```")
        win._set_chat_open(True)
        capture("conversation", win)
        win._main_split.setSizes([320, max(520, win.width() - 356), 0])
        win._on_main_split_moved(320, 1)
        win._stage_split.setSizes([max(300, win._center_col.width() - 500), 488])
        win._on_stage_split_moved(500, 1)
        capture("resized-panes", win)
        win._main_split.setSizes([248, max(520, win.width() - 284), 0])
        win._on_main_split_moved(248, 1)
        win._stage_split.setSizes([max(300, win._center_col.width() - 412), 400])
        win._on_stage_split_moved(500, 1)
        win._apply_state("LISTENING")
        win.hud.set_audio_level(0.24)
        capture("listening", win)
        win._apply_state("SPEAKING")
        win.hud.push_visemes([(0.6,0.8,0.3)] * 50, 0.02, time.time())
        win._apply_caption("Each iteration reads one line.")
        capture("speaking", win)
        win._set_chat_open(False)
        capture("avatar-speaking-hero", win)
        win._set_chat_open(True)
        win._toggle_voice()
        capture("voice", win)
        win._toggle_float()
        capture("floating", win)
        win._toggle_float()
        win._toggle_voice()
        dialog = SettingsDialog(win)
        dialog.show()
        capture("settings", dialog)
        dialog.close()
        win._apply_caption("")
        win._apply_state("PROCESSING")
        win._show_code_job({"status":"reading", "request":"Review project files","started":time.time()})
        capture("task", win)
        win._apply_state("OFFLINE")
        win._show_content("Connection unavailable", "Check the provider configuration in Settings.")
        capture("error", win)
        LOOK["appearance"] = "light"
        win._on_look_changed("appearance")
        win.resize(1366, 768)
        win._content_panel.hide()
        win._apply_state("IDLE")
        capture("light-conversation", win)
        LOOK["appearance"] = "dark"
        win._on_look_changed("appearance")
        # Living Orb captures across Home, Thinking, Voice, Floating, and Light mode.
        win._set_chat_open(False)
        win._set_hud_style("orb")
        win.resize(1280, 720)
        win._apply_state("IDLE")
        settle(550)
        capture("orb-home", win)
        win._set_chat_open(True)
        win._apply_state("PROCESSING")
        capture("orb-thinking", win)
        win._set_chat_open(False)
        win._apply_state("SPEAKING")
        win.hud.push_visemes([(0.72, 0.85, 0.3)] * 60, 0.02, time.time())
        win._apply_caption("Switching seamlessly between Avatar and Orb.")
        win._toggle_voice()
        capture("orb-voice", win)
        win._toggle_float()
        capture("orb-floating", win)
        win._toggle_float()
        win._toggle_voice()
        LOOK["appearance"] = "light"
        win._on_look_changed("appearance")
        win._apply_state("IDLE")
        win._apply_caption("")
        capture("orb-light", win)
        LOOK["appearance"] = "dark"
        win._on_look_changed("appearance")
        win.close()


def profile():
    import psutil
    from PyQt6.QtCore import QEvent, QObject
    from PyQt6.QtWidgets import QWidget

    class FrameCounter(QObject):
        count = 0

        def eventFilter(self, obj, event):
            if event.type() == QEvent.Type.Paint:
                self.count += 1
            return False

    with patch("memory.config_manager.update_config"), patch.object(MainWindow, "_check_config", return_value=True):
        win = MainWindow("")
        win.hud.hud_style = "face"
        win.resize(1280, 720)
        win.show()
        counter = FrameCounter()
        win.hud.installEventFilter(counter)
        settle()
        for style in ("face", "orb"):
            win.hud.set_hud_style(style, animate=False)
            for state in ("IDLE", "SPEAKING"):
                win._apply_state(state)
                counter.count = 0
                cpu, start = time.process_time(), time.perf_counter()
                settle(2500)
                elapsed = time.perf_counter() - start
                usage = (time.process_time() - cpu) * 100 / elapsed
                rss = psutil.Process().memory_info().rss / 1048576
                print(f"{style.upper():4s} {state:8s}  {usage:.1f}% of one core  {counter.count/elapsed:.1f} paints/s  paint_ms={win.hud._paint_ms:.1f}  {rss:.1f} MiB RSS")
        win.hud.set_hud_style("face", animate=False)
        win._apply_state("IDLE")
        counts = lambda: (len(win.findChildren(QWidget)), len(win.findChildren(QTimer)))
        before = counts()
        for _ in range(30):
            win._toggle_voice()
            win._toggle_float()
            win._toggle_float()
            win._toggle_voice()
        settle()
        print("Widgets and timers before / after 30 cycles", before, counts())
        win.close()


if __name__ == "__main__":
    if "--profile" in sys.argv:
        profile()
    else:
        main()
