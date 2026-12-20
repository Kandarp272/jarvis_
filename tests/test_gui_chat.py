"""Offscreen tests for the docked chat mirror (Task 5).

Run:  python -m unittest tests.test_gui_chat -v
"""
import os

os.environ["QT_QPA_PLATFORM"] = "offscreen"

import unittest

from PyQt6.QtWidgets import QApplication

_app = QApplication.instance() or QApplication([])


class TestChatLogWidget(unittest.TestCase):
    def test_only_you_and_assistant_lines_pass(self):
        from gui.widgets import ChatLogWidget
        chat = ChatLogWidget()
        chat.append_line("You: hi")
        chat.append_line("JARVIS: hello")
        chat.append_line("SYS: internal note")
        chat.append_line("ERR: something broke")
        chat.append_line("QUIZ: score")
        text = chat.toPlainText()
        self.assertIn("hi", text)
        self.assertIn("hello", text)
        self.assertNotIn("internal note", text)
        self.assertNotIn("something broke", text)
        self.assertNotIn("score", text)
        self.assertNotIn("SYS", text)
        self.assertNotIn("ERR", text)

    def test_empty_and_sys_only_leave_mirror_empty(self):
        from gui.widgets import ChatLogWidget
        chat = ChatLogWidget()
        chat.append_line("")
        chat.append_line("SYS: only noise")
        chat.append_line("ERR: failure")
        self.assertEqual(chat.toPlainText().strip(), "")

    def test_long_line_does_not_raise(self):
        from gui.widgets import ChatLogWidget
        chat = ChatLogWidget()
        long_text = "a" * 4000
        chat.append_line("You: " + long_text)
        self.assertIn(long_text, chat.toPlainText())

    def test_empty_placeholder_shows_until_first_line(self):
        from gui.widgets import ChatLogWidget
        chat = ChatLogWidget()
        chat.resize(400, 80)
        chat.show()
        _app.processEvents()
        self.assertTrue(chat._empty_lbl.isVisible())
        self.assertIn("conversation", chat._empty_lbl.text().lower())
        chat.append_line("You: hi")
        _app.processEvents()
        self.assertFalse(chat._empty_lbl.isVisible())
        chat.close()

    def test_renamed_assistant_lines_are_kept(self):
        from gui.widgets import ChatLogWidget
        chat = ChatLogWidget()
        chat._ai_name_lc = "friday"
        chat.append_line("FRIDAY: hello boss")
        chat.append_line("SYS: hidden")
        text = chat.toPlainText()
        self.assertIn("hello boss", text)
        self.assertNotIn("hidden", text)


class TestChatDockInWindow(unittest.TestCase):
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

    def test_chat_dock_is_in_centre_column_under_stage(self):
        win = self.win
        self.assertTrue(hasattr(win, "_chat_dock"))
        self.assertTrue(win._chat_dock.isAncestorOf(win._input))
        self.assertTrue(win._center_col.isAncestorOf(win._chat_dock))
        # The static transcript left the command dock for the right panel.
        self.assertFalse(win._chat_dock.isAncestorOf(win._chat))
        self.assertTrue(win._center_col.isAncestorOf(win._chat))

    def test_log_signal_splits_conversation_and_system_log(self):
        win = self.win
        win._log_sig.emit("You: ping from test")
        win._log_sig.emit("JARVIS: pong from test")
        win._log_sig.emit("SYS: hidden system note")
        _app.processEvents()
        mirror = win._chat.toPlainText()
        self.assertIn("ping from test", mirror)
        self.assertIn("pong from test", mirror)
        self.assertNotIn("hidden system note", mirror)
        syslog = win._sys_log.toPlainText()
        self.assertIn("hidden system note", syslog)
        self.assertNotIn("ping from test", syslog)
        self.assertTrue(win._right_panel.isAncestorOf(win._sys_log))
        self.assertTrue(hasattr(win, "_log"))


if __name__ == "__main__":
    unittest.main()
