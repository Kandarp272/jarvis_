"""Offline tests for the spoken-words caption (transcript plumbing + HUD).

Run:  python -m unittest tests.test_gui_caption -v
"""
import os

os.environ["QT_QPA_PLATFORM"] = "offscreen"

import unittest

from PyQt6.QtWidgets import QApplication

from gui.hud import HudCanvas
from gui.style import elide_caption

_app = QApplication.instance() or QApplication([])


class TestElideCaption(unittest.TestCase):
    def test_short_unchanged(self):
        self.assertEqual(elide_caption("short", 110), "short")

    def test_empty_unchanged(self):
        self.assertEqual(elide_caption("", 110), "")

    def test_exactly_max_unchanged(self):
        text = "a" * 110
        self.assertEqual(elide_caption(text, 110), text)

    def test_long_tail_elides_to_ellipsis_and_word_boundary(self):
        result = elide_caption("word " * 40, 110)
        self.assertLessEqual(len(result), 110)
        self.assertTrue(result.startswith("…"))
        # Trimmed back to a word boundary: the partial first word is dropped.
        self.assertTrue(result.startswith("…word"))

    def test_long_no_space_stays_within_budget(self):
        result = elide_caption("a" * 200, 110)
        self.assertLessEqual(len(result), 110)
        self.assertTrue(result.startswith("…"))
        self.assertTrue(result.endswith("a"))

    def test_small_budget_stays_within_budget(self):
        result = elide_caption("hello world again and again", 10)
        self.assertLessEqual(len(result), 10)
        self.assertTrue(result.startswith("…"))
        self.assertTrue(result.endswith("again"))


class TestHudCaption(unittest.TestCase):
    def setUp(self):
        self.hud = HudCanvas("face.png")

    def tearDown(self):
        self.hud.close()

    def test_set_caption_tracks_last_value(self):
        self.hud.set_caption("hello sir")
        self.assertEqual(self.hud._caption_text, "hello sir")
        self.hud.set_caption("")
        self.assertEqual(self.hud._caption_text, "")

    def test_paint_smoke_with_long_and_empty_caption(self):
        self.hud.resize(420, 360)
        self.hud.show()
        _app.processEvents()
        self.hud.set_caption("word " * 40)
        pixmap = self.hud.grab()  # exercises paintEvent with a caption
        self.assertFalse(pixmap.isNull())
        self.hud.set_caption("")
        pixmap = self.hud.grab()  # exercises the state-word fallback
        self.assertFalse(pixmap.isNull())


if __name__ == "__main__":
    unittest.main()
