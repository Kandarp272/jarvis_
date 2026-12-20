"""Offline tests for the flat-matte look cull (Task 3, Playbill Desk).

Run:  python -m unittest tests.test_gui_look -v
"""
import os

os.environ["QT_QPA_PLATFORM"] = "offscreen"

import unittest
from unittest.mock import patch

from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QApplication

from gui.look import HudRoot
from gui.theme import C
import memory.config_manager as cfg

_app = QApplication.instance() or QApplication([])


class TestHudStyleDefault(unittest.TestCase):
    def test_default_is_face(self):
        with patch.object(cfg, "load_api_keys", return_value={}):
            self.assertEqual(cfg.get_hud_style(), "face")

    def test_retired_keys_do_not_break_default(self):
        data = {"look_glow": True, "ui_look": {"glow": 90, "glass": 80}}
        with patch.object(cfg, "load_api_keys", return_value=data):
            self.assertEqual(cfg.get_hud_style(), "face")

    def test_saved_style_stays_selectable(self):
        for style in ("deck", "face", "core"):
            with patch.object(cfg, "load_api_keys", return_value={"hud_style": style}):
                self.assertEqual(cfg.get_hud_style(), style)

    def test_unknown_style_falls_back_to_face(self):
        with patch.object(cfg, "load_api_keys", return_value={"hud_style": "banana"}):
            self.assertEqual(cfg.get_hud_style(), "face")


class TestUiLookRetirement(unittest.TestCase):
    def test_retired_look_keys_load_without_error_and_are_dropped(self):
        raw = {"ui_look": {
            "panels": "hud", "motion": "calm",
            "backdrop": "stars", "glow": 90, "glass": 80,
            "parallax": True, "scanlines": True, "boot": True,
            "modules": {"tasks": False},
        }}
        with patch.object(cfg, "load_api_keys", return_value=raw):
            look = cfg.get_ui_look()
        self.assertEqual(look.get("panels"), "hud")
        self.assertEqual(look.get("motion"), "calm")
        self.assertEqual(look.get("modules", {}).get("tasks"), False)
        for retired in ("backdrop", "glow", "glass", "parallax", "scanlines", "boot"):
            self.assertNotIn(retired, look)


class TestFlatGround(unittest.TestCase):
    def test_hud_root_ground_is_flat_bg(self):
        root = HudRoot()
        root.resize(400, 300)
        root.show()
        _app.processEvents()
        try:
            # Even after hints arrive, the ground stays flat matte C.BG.
            root.set_geometry_hints([], (200, 150, 80))
            _app.processEvents()
            img = root.grab().toImage()
            self.assertEqual(img.pixelColor(200, 150), QColor(C.BG))
            self.assertEqual(img.pixelColor(40, 40), QColor(C.BG))
            self.assertTrue(root.picture().size().width() >= 400)
        finally:
            root.close()


if __name__ == "__main__":
    unittest.main()
