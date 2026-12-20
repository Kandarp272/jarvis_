"""Offline tests for the Playbill Desk GUI tokens (palette + type helpers).

Run:  python -m unittest tests.test_gui_tokens -v
"""
import os

os.environ["QT_QPA_PLATFORM"] = "offscreen"

import unittest

from PyQt6.QtWidgets import QApplication

from gui.style import (
    SERIF_CSS,
    SERIF_FAMILIES,
    btn_css,
    px_font,
    scroll_css,
    serif_font,
)
from gui.theme import C, _HUE_LINKED, apply_ui_accent

_app = QApplication.instance() or QApplication([])


class TestGuiTokens(unittest.TestCase):
    def test_workspace_palette(self):
        self.assertEqual(C.BG, "#101012")
        self.assertEqual(C.TEXT, "#f5f5f7")
        self.assertEqual(C.PRI, "#b7c9e8")
        self.assertEqual(C.BAR_BG, "#222225")

    def test_accent_derivation_still_works_from_ivory_base(self):
        saved = {k: getattr(C, k) for k in _HUE_LINKED}
        try:
            self.assertTrue(apply_ui_accent("#00d4ff"))
            self.assertNotEqual(C.PRI, "#ece3cb")  # hue-shifted
        finally:
            for k, v in saved.items():
                setattr(C, k, v)

    def test_serif_helpers_exist(self):
        self.assertEqual(
            SERIF_FAMILIES, ["Georgia", "Times New Roman", "DejaVu Serif"]
        )
        self.assertIn("Georgia", SERIF_CSS)
        self.assertTrue(serif_font(12).family())
        self.assertTrue(serif_font(12, italic=True).italic())
        px_font(14, serif=True)  # must not raise

    def test_button_and_scroll_styles_have_no_vermilion(self):
        for kind in ("primary", "dim", "on", "off", "choice"):
            self.assertNotIn(C.ACC, btn_css(kind))
        self.assertNotIn(C.ACC, scroll_css())
        primary = btn_css("primary")
        self.assertIn(C.PRI_GHO, primary)
        self.assertIn(C.BORDER_B, primary)


if __name__ == "__main__":
    unittest.main()
