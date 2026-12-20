"""Offscreen tests for the Playbill shell frame (Task 4).

Construction level: MainWindow constructs offscreen on this host, so the
parentage, rail destinations and minimum-size pins are asserted against the
real window (not only textual wiring).

Run:  python -m unittest tests.test_gui_shell -v
"""
import os

os.environ["QT_QPA_PLATFORM"] = "offscreen"

import unittest

from PyQt6.QtWidgets import QApplication

from gui.theme import _MIN_H, _MIN_W

_app = QApplication.instance() or QApplication([])

DESTINATIONS = ("chat", "history", "tasks", "systems", "windows", "network",
                "status")


class TestShellFrame(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from gui.window import MainWindow
        cls.win = MainWindow("face.png")
        cls.win.show()
        _app.processEvents()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.win.close()
            cls.win.deleteLater()
            _app.processEvents()
        except RuntimeError:
            pass

    def test_minimum_size_unchanged(self):
        self.assertEqual((_MIN_W, _MIN_H), (820, 580))
        self.assertEqual(self.win.minimumWidth(), 820)
        self.assertEqual(self.win.minimumHeight(), 580)

    def test_nav_rail_has_destinations(self):
        rail = self.win._nav_rail
        self.assertEqual(set(rail.buttons), set(DESTINATIONS) | {
            "toggle", "new", "memory", "plugins", "appearance", "setup", "activity", "recent", "diagnostics"})
        for page in DESTINATIONS:
            btn = rail.buttons[page]
            self.assertEqual(btn.property("data-page"), page)
            self.assertTrue(btn.accessibleName())
            self.assertTrue(btn.text())

    def test_nav_button_emits_destination(self):
        seen = []
        rail = self.win._nav_rail
        rail.destination.connect(seen.append)
        try:
            rail.buttons["chat"].click()
            _app.processEvents()
        finally:
            try:
                rail.destination.disconnect(seen.append)
            except TypeError:
                pass
        self.assertIn("chat", seen)

    def test_stage_well_contains_hud_stack(self):
        well = self.win._stage_well
        self.assertTrue(well.isAncestorOf(self.win._hud_cam_stack))
        self.assertGreaterEqual(self.win._center_split.indexOf(well), 0)
        # The splitter keeps the stage, content and quiz panes.
        self.assertEqual(self.win._center_split.count(), 3)

    def test_masthead_attributes_kept(self):
        for name in ("_header", "_title_lbl", "_sub_lbl", "_state_chip",
                     "_clock_lbl", "_date_lbl"):
            self.assertTrue(hasattr(self.win, name), name)

    def test_systems_destination_selects_rail_page(self):
        win = self.win
        win._on_nav("systems")
        _app.processEvents()
        self.assertEqual(win._rail_page, "systems")
        self.assertIs(win._rail_stack.currentWidget(), win._rail_pages["systems"])
        win._on_nav("activity")
        _app.processEvents()
        self.assertEqual(win._rail_page, "activity")

    def test_unknown_destination_is_safe_noop(self):
        self.win._on_nav("no-such-page")
        _app.processEvents()


if __name__ == "__main__":
    unittest.main()
