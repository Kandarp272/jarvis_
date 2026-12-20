"""GUI hygiene checks (Task 8): no hex literals outside the palette, and the
lock screen constructs offscreen.

Run:  python -m unittest tests.test_gui_hygiene -v
"""
import os
import re
import unittest
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PyQt6.QtWidgets import QApplication, QWidget

_app = QApplication.instance() or QApplication([])

_GUI = Path(__file__).resolve().parent.parent / "gui"
_HEX = re.compile(r"#[0-9a-fA-F]{6}\b")
_ALLOWED = {"theme.py", "style.py"}


class TestGuiHygiene(unittest.TestCase):
    def test_no_hex_literals_outside_palette(self):
        failures = []
        for path in sorted(_GUI.glob("*.py")):
            if path.name in _ALLOWED:
                continue
            for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if _HEX.search(line):
                    failures.append(f"{path.name}:{lineno}: {line.strip()}")
        self.assertEqual(failures, [], "hex literals outside gui/theme.py:\n" + "\n".join(failures))

    def test_lock_screen_constructs_offscreen(self):
        from gui.lock_screen import LockScreen
        parent = QWidget()
        try:
            lock = LockScreen(parent)
            self.assertIsNotNone(lock)
            self.assertFalse(lock.isVisible())
        finally:
            parent.deleteLater()
            _app.processEvents()


if __name__ == "__main__":
    unittest.main()
