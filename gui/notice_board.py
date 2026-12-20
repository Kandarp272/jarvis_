"""gui/notice_board.py — the Playbill notice board.

JARVIS reaches the user here when it has something unprompted to say: a
background task finished, news arrived, a monitor push fired. Rows are
time-ordered billboard bands, newest first, capped at MAX_NOTICES (oldest
data is dropped). Unread rows hold vermilion (reserved for live/attention)
until the user clicks or acknowledges them; read rows sit ink/ivory.

The board grows with its rows (empty state compact, rows visible up to
MAX_BOARD_HEIGHT) instead of hiding notices in a one-row scroll window, and
its own frame brightens to brass while anything is unread.
"""
from __future__ import annotations

import time

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from gui.style import px_font, scroll_css, serif_font
from gui.theme import C, rgba_css

MAX_NOTICES = 50
MAX_BOARD_HEIGHT = 200
MAX_ROWS_HEIGHT = 150
MIN_BOARD_HEIGHT = 50


class NoticeRow(QFrame):
    """One notice band. Click expands the body and acknowledges the row;
    the dismiss control removes it."""

    dismissed = pyqtSignal(object)
    changed = pyqtSignal(object)

    def __init__(self, title: str, text: str, kind: str = "info", parent=None):
        super().__init__(parent)
        self.title = str(title or "").strip()
        self.text = str(text or "").strip()
        self.kind = str(kind or "info").strip() or "info"
        self.unread = True
        self.expanded = False
        self.stamp = time.strftime("%H:%M")
        self.setObjectName("NoticeRow")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 6, 6)
        lay.setSpacing(3)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(6)
        self._title_lbl = QLabel(self.title[:64] or "Notice")
        self._title_lbl.setFont(px_font(13, QFont.Weight.DemiBold))
        self._title_lbl.setStyleSheet("background: transparent; border: none;")
        head.addWidget(self._title_lbl, stretch=1)

        self._time_lbl = QLabel(self.stamp)
        self._time_lbl.setFont(px_font(11, mono=True))
        self._time_lbl.setStyleSheet(f"color: {C.MUTED}; background: transparent; border: none;")
        head.addWidget(self._time_lbl)

        close = QPushButton("×")
        close.setFixedSize(22, 22)
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        close.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        close.setFont(px_font(14))
        close.setStyleSheet(
            f"QPushButton {{ color: {C.MUTED}; background: transparent; border: none; border-radius: 6px; }}"
            f"QPushButton:hover {{ color: {C.TEXT}; background: {C.HOVER}; }}")
        close.setToolTip("Dismiss notice")
        close.clicked.connect(lambda _c=False: self.dismissed.emit(self))
        head.addWidget(close)
        lay.addLayout(head)

        self._body_lbl = QLabel(self.text[:2000])
        self._body_lbl.setWordWrap(True)
        self._body_lbl.setFont(px_font(12))
        self._body_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self._body_lbl.setStyleSheet(f"color: {C.INK}; background: transparent;")
        self._body_lbl.hide()
        lay.addWidget(self._body_lbl)
        self._apply_style()

    def _apply_style(self) -> None:
        if self.unread:
            self.setStyleSheet(
                f"#NoticeRow {{ background: {C.CARD_BG};"
                f" border: 1px solid {C.BORDER_A};"
                f" border-left: 3px solid {C.PRI}; border-radius: 14px; }}")
            self._title_lbl.setStyleSheet(f"color: {C.TEXT}; background: transparent; border: none;")
        else:
            self.setStyleSheet(
                f"#NoticeRow {{ background: {C.PANEL};"
                f" border: 1px solid {C.BORDER}; border-radius: 14px; }}")
            self._title_lbl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent; border: none;")

    def acknowledge(self) -> None:
        if self.unread:
            self.unread = False
            self._apply_style()
            self.changed.emit(self)

    def activate(self) -> None:
        """Click-equivalent: toggle the body and acknowledge the row."""
        self.expanded = not self.expanded
        self._body_lbl.setVisible(self.expanded)
        self.updateGeometry()
        if self.unread:
            self.unread = False
            self._apply_style()
        self.changed.emit(self)

    def mousePressEvent(self, event):
        self.activate()
        super().mousePressEvent(event)


class NoticeBoard(QWidget):
    """Notice board panel: header, scrolling rows, empty state. Used inside
    the header bell popover; `framed=False` lets the popover own the border."""

    changed = pyqtSignal(int)      # active notice count after any change

    def __init__(self, parent=None, framed: bool = True):
        super().__init__(parent)
        self.setObjectName("NoticeBoard")
        self._framed = bool(framed)
        self.setMaximumHeight(MAX_BOARD_HEIGHT)
        self._rows: list[NoticeRow] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 6, 8, 8)
        root.setSpacing(6)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(6)
        self._title_lbl = QLabel("Notices")
        self._title_lbl.setFont(px_font(13, QFont.Weight.DemiBold))
        self._title_lbl.setStyleSheet(f"color: {C.TEXT}; background: transparent;")
        head.addWidget(self._title_lbl)
        head.addStretch(1)
        self._count_lbl = QLabel("")
        self._count_lbl.setFont(px_font(11, QFont.Weight.Medium))
        self._count_lbl.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        head.addWidget(self._count_lbl)
        root.addLayout(head)

        self._rule = QFrame()
        self._rule.setObjectName("NoticeRule")
        self._rule.setFixedHeight(1)
        self._rule.setStyleSheet(
            f"#NoticeRule {{ background: {C.BORDER}; border: none; }}")
        root.addWidget(self._rule)

        self._rows_box = QWidget()
        self._rows_box.setStyleSheet("background: transparent;")
        self._rows_lay = QVBoxLayout(self._rows_box)
        self._rows_lay.setContentsMargins(0, 0, 0, 0)
        self._rows_lay.setSpacing(4)
        self._rows_lay.addStretch(1)

        self._scroll = QScrollArea()
        self._scroll.setWidget(self._rows_box)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }" + scroll_css())
        self._scroll.viewport().setStyleSheet("background: transparent;")
        self._scroll.setMaximumHeight(MAX_ROWS_HEIGHT)
        root.addWidget(self._scroll)

        self._empty = QLabel("Nothing needs you right now")
        self._empty.setFont(px_font(13))
        self._empty.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self._empty.setWordWrap(True)
        self._empty.setStyleSheet(f"color: {C.MUTED}; background: transparent;")
        root.addWidget(self._empty)
        self._sync()

    # ── data API ─────────────────────────────────────────────────────────────
    def post(self, title: str, text: str, kind: str = "info") -> None:
        """Post a notice; newest first; oldest dropped past MAX_NOTICES."""
        row = NoticeRow(title, text, kind)
        row.dismissed.connect(self._remove_row)
        row.changed.connect(self._on_row_changed)
        self._rows.insert(0, row)
        self._rows_lay.insertWidget(0, row)
        while len(self._rows) > MAX_NOTICES:
            old = self._rows.pop()
            try:
                old.setParent(None)
                old.deleteLater()
            except RuntimeError:
                pass
        self._sync()

    def count(self) -> int:
        return len(self._rows)

    def rows(self) -> list[NoticeRow]:
        return list(self._rows)

    def unread_count(self) -> int:
        return sum(1 for r in self._rows if r.unread)

    def acknowledge_all(self) -> None:
        for row in self._rows:
            row.acknowledge()
        self._sync()

    def acknowledge_title(self, title: str) -> None:
        """Acknowledge live notices matching a content card the user opened."""
        key = str(title or "").strip().casefold()
        if not key:
            return
        for row in self._rows:
            if row.title.strip().casefold() == key:
                row.acknowledge()
        self._sync()

    def _on_row_changed(self, _row) -> None:
        self._sync()

    def _remove_row(self, row) -> None:
        try:
            self._rows.remove(row)
        except ValueError:
            return
        try:
            row.setParent(None)
            row.deleteLater()
        except RuntimeError:
            pass
        self._sync()

    # ── layout / look sync ───────────────────────────────────────────────────
    def _sync(self) -> None:
        """Show rows at their natural height (up to the caps), keep the empty
        line when there is nothing, and light the frame while anything is
        unread."""
        rows = self._rows
        unread = self.unread_count()
        self._empty.setVisible(not rows)
        self._scroll.setVisible(bool(rows))
        if rows:
            rows_h = sum(r.sizeHint().height() for r in rows) + 4 * (len(rows) - 1)
            self._scroll.setFixedHeight(max(32, min(MAX_ROWS_HEIGHT, rows_h + 2)))
        else:
            self._scroll.setFixedHeight(0)
        self._count_lbl.setText(f"{unread} NEW" if unread else "")
        if self._framed:
            edge = C.BORDER_A if unread else C.BORDER
            self.setStyleSheet(
                f"#NoticeBoard {{ background: {C.PANEL2}; border: 1px solid {edge}; border-radius: 20px; }}")
        else:
            self.setStyleSheet("#NoticeBoard { background: transparent; border: none; }")
        lay = self.layout()
        if lay is not None:
            lay.invalidate()
            lay.activate()
            h = lay.sizeHint().height()
            self.setFixedHeight(max(MIN_BOARD_HEIGHT, min(MAX_BOARD_HEIGHT, h)))
        self.changed.emit(len(rows))
