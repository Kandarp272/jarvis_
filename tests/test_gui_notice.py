"""Offscreen tests for the notice board and notice plumbing (Task 6).

Run:  python -m unittest tests.test_gui_notice -v
"""
import os

os.environ["QT_QPA_PLATFORM"] = "offscreen"

import unittest
from unittest.mock import patch

from PyQt6.QtWidgets import QApplication

_app = QApplication.instance() or QApplication([])


class TestNoticeBoardWidget(unittest.TestCase):
    def test_empty_board(self):
        from gui.notice_board import NoticeBoard
        board = NoticeBoard()
        self.assertEqual(board.count(), 0)
        board.acknowledge_all()          # must not raise on an empty board
        self.assertEqual(board.count(), 0)

    def test_post_three_newest_first_and_unread(self):
        from gui.notice_board import NoticeBoard
        board = NoticeBoard()
        board.post("First", "one")
        board.post("Second", "two")
        board.post("Third", "three")
        self.assertEqual(board.count(), 3)
        rows = board.rows()
        self.assertEqual(rows[0].title, "Third")
        self.assertEqual(rows[-1].title, "First")
        self.assertTrue(all(r.unread for r in rows))

    def test_acknowledge_all_clears_unread(self):
        from gui.notice_board import NoticeBoard
        board = NoticeBoard()
        for i in range(3):
            board.post(f"N{i}", f"body {i}")
        board.acknowledge_all()
        self.assertEqual(board.unread_count(), 0)
        self.assertTrue(all(not r.unread for r in board.rows()))

    def test_row_click_expands_and_acknowledges(self):
        from gui.notice_board import NoticeBoard
        board = NoticeBoard()
        board.post("Headline", "body text")
        row = board.rows()[0]
        self.assertFalse(row.expanded)
        row.activate()
        self.assertTrue(row.expanded)
        self.assertFalse(row.unread)
        row.activate()
        self.assertFalse(row.expanded)

    def test_dismiss_removes_row(self):
        from gui.notice_board import NoticeBoard
        board = NoticeBoard()
        board.post("Headline", "body text")
        row = board.rows()[0]
        row.dismissed.emit(row)
        _app.processEvents()
        self.assertEqual(board.count(), 0)

    def test_cap_at_fifty_oldest_dropped(self):
        from gui.notice_board import NoticeBoard, MAX_NOTICES
        self.assertEqual(MAX_NOTICES, 50)
        board = NoticeBoard()
        for i in range(55):
            board.post(f"Title {i}", f"body {i}")
        self.assertEqual(board.count(), 50)
        titles = [r.title for r in board.rows()]
        self.assertEqual(titles[0], "Title 54")
        self.assertEqual(titles[-1], "Title 5")
        self.assertNotIn("Title 0", titles)

    def test_board_grows_with_rows_and_counts_unread(self):
        from PyQt6.QtCore import QPoint, QRect
        from gui.notice_board import NoticeBoard
        board = NoticeBoard()
        board.resize(290, 300)
        board.show()
        _app.processEvents()
        empty_h = board.height()
        board.post("First", "one")
        board.post("Second", "two")
        _app.processEvents()
        self.assertGreater(board.height(), empty_h)
        self.assertEqual(board._count_lbl.text(), "2 NEW")
        vp = board._scroll.viewport()
        for row in board.rows():
            top_left = row.mapTo(vp, QPoint(0, 0))
            self.assertTrue(QRect(top_left, row.size()).intersects(vp.rect()),
                            row.title)
        board.rows()[0].acknowledge()
        _app.processEvents()
        self.assertEqual(board._count_lbl.text(), "1 NEW")
        board.acknowledge_all()
        _app.processEvents()
        self.assertEqual(board._count_lbl.text(), "")
        board.close()
        board.deleteLater()

    def test_acknowledge_title_matches_opened_card(self):
        from gui.notice_board import NoticeBoard
        board = NoticeBoard()
        board.post("BACKGROUND TASK", "done")
        board.post("NEWS", "headline")
        board.acknowledge_title("BACKGROUND TASK")
        by_title = {r.title: r for r in board.rows()}
        self.assertFalse(by_title["BACKGROUND TASK"].unread)
        self.assertTrue(by_title["NEWS"].unread)


class TestNoticePlumbing(unittest.TestCase):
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

    def test_board_is_header_popover_and_signal_posts(self):
        win = self.win
        self.assertTrue(hasattr(win, "_notice_board"))
        self.assertTrue(win._notice_popover.isAncestorOf(win._notice_board))
        self.assertFalse(win._right_panel.isAncestorOf(win._notice_board))
        self.assertFalse(win._notice_popover.isVisible())
        win._notice_sig.emit("Headline", "major story", "info")
        _app.processEvents()
        self.assertGreaterEqual(win._notice_board.count(), 1)
        self.assertEqual(win._notice_board.rows()[0].title, "Headline")
        self.assertEqual(win._notice_bell._count, win._notice_board.count())
        win._toggle_notice_popover()
        _app.processEvents()
        self.assertTrue(win._notice_popover.isVisible())
        win._toggle_notice_popover()
        _app.processEvents()
        self.assertFalse(win._notice_popover.isVisible())
        for r in list(win._notice_board.rows()):
            win._notice_board._remove_row(r)
        _app.processEvents()
        self.assertEqual(win._notice_bell._count, 0)

    def test_on_demand_content_does_not_light_notice_but_acknowledges_match(self):
        win = self.win
        board = win._notice_board
        board.acknowledge_all()
        before = board.count()
        board.post("BACKGROUND TASK", "the full result")
        board.post("OTHER", "unrelated")
        self.assertTrue(board.rows()[0].unread)
        # On-demand task detail open: same title, no new notice, matching one acked.
        win._show_content("BACKGROUND TASK", "the full result")
        _app.processEvents()
        self.assertEqual(board.count(), before + 2)
        by_title = {r.title: r for r in board.rows()}
        self.assertFalse(by_title["BACKGROUND TASK"].unread)
        self.assertTrue(by_title["OTHER"].unread)


class TestNoticeProducers(unittest.TestCase):
    def test_jarvis_ui_show_content_announce_posts_notice(self):
        from ui import JarvisUI

        class _Sig:
            def __init__(self):
                self.calls = []

            def emit(self, *args):
                self.calls.append(args)

        class _Win:
            def __init__(self):
                self._content_sig = _Sig()
                self._notice_sig = _Sig()

        ui = object.__new__(JarvisUI)
        ui._win = _Win()
        ui.show_content("NEWS", "headline body")
        self.assertEqual(ui._win._content_sig.calls, [("NEWS", "headline body")])
        self.assertEqual(ui._win._notice_sig.calls, [])
        ui.show_content("NEWS", "headline body", announce=True)
        self.assertEqual(ui._win._notice_sig.calls, [("NEWS", "headline body", "info")])
        ui.show_notice("BACKGROUND TASK", "done", "attention")
        self.assertEqual(ui._win._notice_sig.calls[-1],
                         ("BACKGROUND TASK", "done", "attention"))

    def test_background_task_completion_passes_announce(self):
        import core.tasks.desktop as desktop

        calls = []

        class _Player:
            def write_log(self, text):
                pass

            def show_content(self, *args):
                calls.append(args)

            def request_say(self, text):
                pass

        with patch.object(desktop, "_player", _Player()):
            desktop._notify("done", {"title": "Research", "result": "Found it"}, "")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], "BACKGROUND TASK")
        self.assertEqual(calls[0][1], "Research\n\nFound it")
        self.assertEqual(calls[0][2], True)


if __name__ == "__main__":
    unittest.main()
