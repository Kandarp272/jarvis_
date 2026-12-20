"""Offscreen tests for the right-rail page stack (Task 7).

Run:  python -m unittest tests.test_gui_rail -v
"""
import os

os.environ["QT_QPA_PLATFORM"] = "offscreen"

import unittest

from PyQt6.QtWidgets import QApplication

_app = QApplication.instance() or QApplication([])

PAGES = ("activity", "systems", "windows", "network", "status", "tasks", "history")


class TestRailPages(unittest.TestCase):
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

    def test_all_pages_exist_and_default_is_activity(self):
        win = self.win
        self.assertEqual(tuple(win._rail_pages.keys()), PAGES)
        self.assertEqual(win._rail_page, "activity")
        self.assertIs(win._rail_stack.currentWidget(), win._rail_pages["activity"])
        self.assertTrue(win._right_panel.isAncestorOf(win._rail_stack))
        # Notices are a header popover now, not a fixed top-right box.
        self.assertTrue(win._notice_popover.isAncestorOf(win._notice_board))
        self.assertFalse(win._right_panel.isAncestorOf(win._notice_board))
        self.assertTrue(win._rail_pages["activity"].isAncestorOf(win._log_stack))

    def test_show_rail_page_selects_tasks(self):
        win = self.win
        win.show_rail_page("tasks")
        self.assertEqual(win._rail_page, "tasks")
        self.assertIs(win._rail_stack.currentWidget(), win._rail_pages["tasks"])
        win.show_rail_page("activity")

    def test_unknown_page_is_noop(self):
        win = self.win
        win.show_rail_page("tasks")
        win.show_rail_page("no-such-page")
        self.assertEqual(win._rail_page, "tasks")
        win.show_rail_page("activity")

    def test_module_off_hides_nav_item_and_refuses_page(self):
        from gui.look import LOOK
        win = self.win
        old = dict(LOOK.get("modules") or {})
        try:
            mods = dict(old)
            mods["network"] = False
            LOOK["modules"] = mods
            win._apply_look_modules()
            win.show_rail_page("activity")
            win.show_rail_page("network")
            self.assertEqual(win._rail_page, "activity")
            self.assertIs(win._rail_stack.currentWidget(), win._rail_pages["activity"])
            self.assertTrue(win._nav_rail.buttons["network"].isHidden())
        finally:
            LOOK["modules"] = old
            win._apply_look_modules()
        self.assertFalse(win._nav_rail.buttons["network"].isHidden())

    def test_nav_destination_selects_page(self):
        win = self.win
        win._on_nav("systems")
        _app.processEvents()
        self.assertEqual(win._rail_page, "systems")
        self.assertIs(win._rail_stack.currentWidget(), win._rail_pages["systems"])
        win._on_nav("activity")
        _app.processEvents()
        self.assertEqual(win._rail_page, "activity")

    def test_history_page_has_honest_empty_state(self):
        win = self.win
        win.show_rail_page("history")
        self.assertEqual(win._rail_page, "history")
        self.assertTrue(hasattr(win, "_history_panel"))
        win.show_rail_page("activity")

    def test_startup_marks_the_active_rail_page(self):
        from gui.window import MainWindow
        win = MainWindow("face.png")
        try:
            checked = [p for p, b in win._nav_rail.buttons.items() if b.isChecked()]
            self.assertEqual(checked, ["chat"])
        finally:
            win.close()
            win.deleteLater()
            _app.processEvents()

    def test_chat_destination_closes_utility_panel(self):
        win = self.win
        win._on_nav("systems")
        win._nav_rail.buttons["chat"].click()
        _app.processEvents()
        self.assertEqual(win._rail_page, "chat")
        self.assertTrue(win._right_panel.isHidden())
        self.assertEqual(win._log_tab, "conversation")
        self.assertTrue(win._nav_rail.buttons["chat"].isChecked())
        self.assertFalse(win._nav_rail.buttons["systems"].isChecked())
        win.show_rail_page("activity")

    def test_centre_splitter_and_chat_dock_kept(self):
        win = self.win
        self.assertEqual(win._center_split.count(), 3)
        self.assertTrue(win._center_col.isAncestorOf(win._center_split))
        self.assertTrue(win._center_col.isAncestorOf(win._chat_dock))


if __name__ == "__main__":
    unittest.main()
