"""gui/widgets.py — Small building blocks of the HUD: metric bars, the activity log, file drop, camera preview.

Split out of ui.py in Mark LVII; behaviour unchanged."""
from __future__ import annotations

import json
import math
import os
import platform
import random
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil

from PyQt6.QtCore import (
    QEvent,
    QEasingCurve, QLineF, QMimeData, QObject, QParallelAnimationGroup, QPointF,
    QPoint, QPropertyAnimation, QRect, QRectF, QSize, QSizeF, Qt, QTimer,
    QUrl, pyqtSignal,
)
from PyQt6.QtGui import (
    QBrush, QColor, QConicalGradient, QCursor, QDragEnterEvent, QDropEvent, QFont,
    QFontDatabase, QKeySequence, QLinearGradient, QPainter, QPainterPath,
    QPen, QPixmap, QRadialGradient, QShortcut,
)
from PyQt6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QMainWindow, QMenu, QPushButton, QScrollArea, QSizePolicy, QSplitter,
    QGraphicsScene, QGraphicsView, QGraphicsPixmapItem,
    QStackedWidget, QTextEdit, QVBoxLayout, QWidget, QProgressBar, QSlider,
)

from gui.theme import (
    C,
    _OS,
    qcol,
    rgba_css,
)

from collections import deque

from PyQt6.QtGui import QPolygonF, QTextBlockFormat, QTextCharFormat

from gui.style import (blend, chamfer, hud_font, px_font, scroll_css, serif_font, with_alpha)


class MetricBar(QWidget):

    def __init__(self, label: str, color: str = C.PRI, parent=None):
        super().__init__(parent)
        self._label = label
        self._color = color
        self._value = 0.0       # 0–100
        self._text  = "--"
        self.setFixedHeight(38)
        self.setMinimumWidth(80)

    def set_value(self, pct: float, text: str):
        v = max(0.0, min(100.0, pct))
        if v == self._value and text == self._text:
            return          # unchanged — skip the repaint
        self._value = v
        self._text  = text
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()

        p.setBrush(QBrush(qcol(C.PANEL2)))
        p.setPen(QPen(qcol(C.BORDER_A), 1))
        p.drawRoundedRect(QRectF(1, 1, W - 2, H - 2), 4, 4)

        bar_h   = 4
        bar_y   = H - bar_h - 5
        bar_w   = W - 12
        bar_x   = 6
        fill_w  = int(bar_w * self._value / 100)

        p.setBrush(QBrush(qcol(C.BAR_BG)))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(bar_x, bar_y, bar_w, bar_h), 2, 2)

        if self._value > 85:
            bar_col = qcol(C.RED)
        elif self._value > 65:
            bar_col = qcol(C.ACC)
        else:
            bar_col = qcol(self._color)

        if fill_w > 0:
            p.setBrush(QBrush(bar_col))
            p.drawRoundedRect(QRectF(bar_x, bar_y, fill_w, bar_h), 2, 2)

        p.setFont(hud_font(7, QFont.Weight.Bold))
        p.setPen(QPen(qcol(C.TEXT_DIM), 1))
        p.drawText(QRectF(8, 5, 50, 14), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._label)

        p.setFont(hud_font(9, QFont.Weight.Bold))
        p.setPen(QPen(bar_col if self._text != "--" else qcol(C.TEXT_DIM), 1))
        p.drawText(QRectF(0, 4, W - 6, 16), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, self._text)

        p.end()

class LogWidget(QTextEdit):
    """The activity log, laid out as a transcript.

    Every line still arrives as the plain "Speaker: text" string it always has
    — through append_log, from any thread — so nothing that writes to the log
    or listens to it changes. What changed is the reading: the speaker becomes
    a small label with the time beside it, and the words are typed out beneath
    in the speaker's colour."""

    _sig = pyqtSignal(str)
    # The short all-caps prefixes the app itself writes, shown as the label.
    _TAGS = {"sys": "SYS", "err": "ERR", "file": "FILE", "quiz": "QUIZ"}

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        # Cap scrollback so an hours-long session can't grow the document
        # without bound. Each line is two blocks now (label, then words), so
        # the cap is twice the old one-block-per-line figure.
        self.document().setMaximumBlockCount(1200)
        self.document().setDocumentMargin(4)
        self.setFont(px_font(13))
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setStyleSheet(f"""
            QTextEdit {{
                background: transparent;
                color: {C.TEXT};
                border: none;
                selection-background-color: {C.PRI_GHO};
            }}
        """ + scroll_css())
        self._queue: list[str] = []
        self._typing  = False
        self._text    = ""
        self._pos     = 0
        self._tag     = "sys"
        self._fmt     = QTextCharFormat()
        self._ai_name_lc = "veridic 1.0"   # updated when assistant name changes
        self._tmr = QTimer(self)
        self._tmr.timeout.connect(self._step)
        self._sig.connect(self._enqueue)

    def append_log(self, text: str):
        self._sig.emit(text)

    def _enqueue(self, text: str):
        self._queue.append(text)
        if not self._typing:
            self._next()

    def _split(self, text: str) -> tuple[str, str, str]:
        """(tag, label, words) for one log line."""
        return _classify_log_line(text, self._ai_name_lc)

    @staticmethod
    def _colours(tag: str) -> tuple[QColor, QColor]:
        """(label colour, words colour) for a tag."""
        return {
            "you":  (qcol(C.WHITE), qcol(C.WHITE)),
            "ai":   (qcol(C.PRI), qcol(C.TEXT)),
            "err":  (qcol(C.RED), qcol(C.RED)),
            "file": (qcol(C.GREEN), qcol(C.TEXT)),
            # SYS lines are the bulk of the log, so they sit back. TEXT_MED
            # follows the theme and drops the contrast to a level you read past.
            "sys":  (qcol(C.TEXT_DIM), qcol(C.TEXT_MED)),
        }.get(tag, (qcol(C.TEXT_DIM), qcol(C.TEXT)))

    def _next(self):
        if not self._queue:
            self._typing = False
            return
        self._typing = True
        tag, label, words = self._split(self._queue.pop(0))
        self._tag, self._text, self._pos = tag, words, 0
        label_col, text_col = self._colours(tag)

        cur = self.textCursor()
        cur.movePosition(cur.MoveOperation.End)
        head = QTextBlockFormat()
        if self.document().isEmpty():
            cur.setBlockFormat(head)
        else:
            head.setTopMargin(9)
            cur.insertBlock(head)
        lf = QTextCharFormat()
        lf.setFont(px_font(10, QFont.Weight.DemiBold, spacing=1.6))
        lf.setForeground(QBrush(label_col))
        cur.insertText(label, lf)
        sf = QTextCharFormat()
        sf.setFont(px_font(10, mono=True))
        sf.setForeground(QBrush(qcol(C.TEXT_DIM)))
        cur.insertText("   " + time.strftime("%H:%M:%S"), sf)
        body = QTextBlockFormat()
        body.setTopMargin(1)
        cur.insertBlock(body)
        self._fmt = QTextCharFormat()
        self._fmt.setFont(px_font(13))
        self._fmt.setForeground(QBrush(text_col))
        self.setTextCursor(cur)
        self.ensureCursorVisible()
        self._tmr.start(6)

    def _step(self):
        if self._pos < len(self._text):
            cur = self.textCursor()
            cur.movePosition(cur.MoveOperation.End)
            cur.insertText(self._text[self._pos], self._fmt)
            self.setTextCursor(cur)
            self.ensureCursorVisible()
            self._pos += 1
        else:
            self._tmr.stop()
            QTimer.singleShot(20, self._next)

def _classify_log_line(text: str, ai_name_lc: str = "veridic 1.0") -> tuple[str, str, str]:
    """(tag, label, words) for one log line — the single classification used
    by the full activity log and the docked chat mirror."""
    text = str(text or "")
    head, sep, rest = text.partition(":")
    tl = text.lower()
    if tl.startswith("you:"):
        return "you", "YOU", rest.strip()
    if sep and (tl.startswith(f"{ai_name_lc}:") or tl.startswith("jarvis:")
                or tl.startswith("veridic:") or tl.startswith("veridic 1.0:")):
        return "ai", head.strip().upper(), rest.strip()
    key = head.strip().lower()
    if sep and key in LogWidget._TAGS:
        tag = key if key in ("err", "file") else "sys"
        return tag, LogWidget._TAGS[key], rest.strip()
    # Anything else keeps the old rule: an error if it says so.
    return ("err" if "err" in tl else "sys"), "SYS", text.strip()


class ChatLogWidget(QWidget):
    """Right-panel conversation transcript: YOU and JARVIS cards.

    YOU messages get a warm-gold left border on a slightly lighter card;
    JARVIS messages sit on the neutral surface. Only You/JARVIS lines pass,
    classified by `_classify_log_line`. Lines arrive at turn-complete and
    interrupted speech is not logged; append_line runs on the Qt thread.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._ai_name_lc = "veridic 1.0"
        self._entries: list[tuple[str, str, str]] = []
        self._cards: list[QWidget] = []
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }" + scroll_css())
        self._scroll.viewport().setStyleSheet("background: transparent;")
        self._rows = QWidget()
        self._rows.setStyleSheet("background: transparent;")
        self._rows_lay = QVBoxLayout(self._rows)
        self._rows_lay.setContentsMargins(8, 12, 8, 20)
        self._rows_lay.setSpacing(16)
        self._partial = QLabel()
        self._partial.setTextFormat(Qt.TextFormat.PlainText)
        self._partial.setWordWrap(True)
        self._partial.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._partial.setFont(px_font(15))
        self._partial.setStyleSheet(
            f"color: {C.TEXT_MED}; background: transparent; padding: 6px 4px 8px 4px;")
        self._rows_lay.addWidget(self._partial)
        self._partial.hide()
        self._rows_lay.addStretch(1)
        self._scroll.setWidget(self._rows)
        outer.addWidget(self._scroll)

        self._scroll_btn = QPushButton(self._scroll.viewport())
        self._scroll_btn.setFixedSize(34, 34)
        self._scroll_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._scroll_btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._scroll_btn.setToolTip("Jump to latest message")
        self._scroll_btn.setAccessibleName("Scroll to bottom")
        self._scroll_btn.setStyleSheet("QPushButton { background: transparent; border: none; }")
        self._scroll_btn.paintEvent = self._paint_scroll_btn
        self._scroll_btn.clicked.connect(self._scroll_bottom)
        self._scroll_btn.hide()
        self._scroll.verticalScrollBar().valueChanged.connect(self._sync_scroll_btn)
        self._scroll.verticalScrollBar().rangeChanged.connect(self._sync_scroll_btn)

        self._empty_lbl = QLabel("The conversation will appear here.", self._scroll.viewport())
        self._empty_lbl.setFont(px_font(15))
        self._empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_lbl.setWordWrap(True)
        self._empty_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._empty_lbl.setStyleSheet(f"color: {C.MUTED}; background: transparent;")
        self._sync_empty()

    def _paint_scroll_btn(self, _event) -> None:
        b = self._scroll_btn
        p = QPainter(b)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        hot = b.underMouse() or b.isDown()
        p.setBrush(QBrush(qcol(C.HOVER if hot else C.CARD_BG)))
        p.setPen(QPen(qcol(C.PRI if b.hasFocus() else C.BORDER_A), 1.2))
        p.drawEllipse(QRectF(1.0, 1.0, b.width() - 2.0, b.height() - 2.0))
        paint_icon(p, "arrow_down", QRectF(9, 9, 16, 16), qcol(C.TEXT))
        p.end()

    def _sync_scroll_btn(self, *_a) -> None:
        bar = self._scroll.verticalScrollBar()
        far = bar.maximum() > 40 and (bar.maximum() - bar.value()) > 60
        self._scroll_btn.setVisible(far and bool(self._entries))
        if self._scroll_btn.isVisible():
            vp = self._scroll.viewport()
            self._scroll_btn.move(max(8, (vp.width() - self._scroll_btn.width()) // 2),
                                  max(8, vp.height() - self._scroll_btn.height() - 12))
            self._scroll_btn.raise_()

    def set_partial(self, text):
        bar = self._scroll.verticalScrollBar()
        follow = bar.maximum() - bar.value() < 40
        txt = str(text or "")[-8000:]
        if txt != self._partial.text():
            self._partial.setText(txt)
        self._partial.setVisible(bool(txt))
        if follow and txt:
            QTimer.singleShot(0, self._scroll_bottom)

    def _sync_empty(self) -> None:
        empty = not self._entries
        self._empty_lbl.setVisible(empty)
        if empty:
            self._empty_lbl.setGeometry(
                self._scroll.viewport().rect().adjusted(10, 0, -10, 0))
            self._empty_lbl.raise_()

    def _refit_all(self) -> None:
        for card, entry in zip(self._cards, self._entries):
            self._fit_card(card, entry[0], entry[2])
        self._sync_scroll_btn()

    def showEvent(self, e):
        super().showEvent(e)
        self._sync_empty()
        self._refit_all()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._sync_empty()
        self._refit_all()

    def _fit_card(self, card, tag, words):
        vp_w = self._scroll.viewport().width()
        width = max(180, min(796, vp_w - 18))
        if tag == "you":
            from PyQt6.QtGui import QFontMetrics
            metrics = QFontMetrics(px_font(15))
            longest = max((metrics.horizontalAdvance(line[:1000]) for line in words.splitlines()),
                          default=0)
            frac = 0.88 if vp_w < 460 else 0.78
            width = min(int(width * frac), max(56, longest + 34))
        card.setFixedWidth(width)
        height = card.layout().heightForWidth(width)
        if height > 0:
            card.setMinimumHeight(height)

    def _scroll_bottom(self) -> None:
        bar = self._scroll.verticalScrollBar()
        bar.setValue(bar.maximum())
        self._sync_scroll_btn()

    def _make_card(self, tag: str, label: str, words: str) -> QFrame:
        is_you = tag == "you"
        card = QFrame()
        card.setObjectName("ChatCardYou" if is_you else "ChatCardJarvis")
        if is_you:
            card.setStyleSheet(
                f"#ChatCardYou {{ background: {C.CARD_BG}; border: 1px solid {C.BORDER};"
                " border-radius: 20px; }")
        else:
            card.setStyleSheet(
                "#ChatCardJarvis { background: transparent; border: none; border-radius: 16px; }")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 10, 16, 10) if is_you else lay.setContentsMargins(4, 2, 4, 4)
        lay.setSpacing(6)
        if not is_you:
            # Show clean configured assistant speaker name without weird title-casing.
            display_label = label if len(label) <= 4 else label.capitalize()
            if label.upper() in ("JARVIS", "VERIDIC", "VERIDIC 1.0"):
                display_label = label.upper()
            speaker = QLabel(display_label)
            speaker.setFont(px_font(12, QFont.Weight.DemiBold))
            speaker.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent; border: none;")
            lay.addWidget(speaker)
        from gui.message import add_message_text
        add_message_text(lay, words, markdown=not is_you)
        card.setMaximumWidth(796)
        return card

    def append_line(self, text: str) -> None:
        """Append one log line if it is a You/JARVIS line; ignore all else."""
        try:
            tag, label, words = _classify_log_line(text, self._ai_name_lc)
        except Exception:
            return
        if tag not in ("you", "ai") or not words:
            return
        bar = self._scroll.verticalScrollBar()
        follow = bar.maximum() - bar.value() < 40
        self._entries.append((tag, label, words))
        card = self._make_card(tag, label, words)
        self._fit_card(card, tag, words)
        self._cards.append(card)
        self._rows_lay.insertWidget(self._rows_lay.count() - 2, card, 0,
                                    Qt.AlignmentFlag.AlignRight if tag == "you" else Qt.AlignmentFlag.AlignLeft)
        while len(self._entries) > 400:
            self._entries.pop(0)
            old = self._cards.pop(0)
            try:
                old.setParent(None)
                old.deleteLater()
            except RuntimeError:
                pass
        self._sync_empty()
        if follow:
            QTimer.singleShot(0, self._scroll_bottom)
        else:
            self._sync_scroll_btn()

    def clear(self) -> None:
        self.set_partial("")
        self._entries.clear()
        for card in self._cards:
            try:
                card.setParent(None)
                card.deleteLater()
            except RuntimeError:
                pass
        self._cards.clear()
        self._sync_empty()
        self._sync_scroll_btn()

    def toPlainText(self) -> str:
        return "\n".join(words for _tag, _label, words in self._entries)


class SystemLogWidget(QTextEdit):
    """Compact single-line monospace system log for the right panel.

    Only non-conversation lines (SYS / ERR / FILE / QUIZ) pass. Each entry is
    one tight line in the muted token, so it never reads as a chat message.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.document().setMaximumBlockCount(1000)
        self.document().setDocumentMargin(4)
        self.setFont(px_font(11, mono=True))
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setStyleSheet(
            f"QTextEdit {{ background: transparent; color: {C.MUTED}; border: none;"
            f" selection-background-color: {C.CARD_BG}; }}" + scroll_css())
        self._ai_name_lc = "jarvis"

    def append_line(self, text: str) -> None:
        try:
            tag, label, words = _classify_log_line(text, self._ai_name_lc)
        except Exception:
            return
        if tag in ("you", "ai") or not words:
            return
        words = " ".join(str(words).split())
        line = f"{time.strftime('%H:%M:%S')}  {label}  {words}"
        col = qcol(C.RED_HI if tag == "err" else C.MUTED)
        cur = self.textCursor()
        cur.movePosition(cur.MoveOperation.End)
        if not self.document().isEmpty():
            cur.insertBlock()
        fmt = QTextCharFormat()
        fmt.setFont(px_font(11, mono=True))
        fmt.setForeground(QBrush(col))
        cur.insertText(line, fmt)
        self.setTextCursor(cur)
        self.ensureCursorVisible()

    append_log = append_line


_FILE_ICONS = {
    "image":   ("🖼", C.PRI), "video":   ("🎬", C.ACC2),
    "audio":   ("🎵", C.ACC2), "pdf":     ("📄", C.RED),
    "word":    ("📝", C.PRI_DIM), "excel":   ("📊", C.GREEN),
    "code":    ("💻", C.AMB), "archive": ("📦", C.ACC2),
    "pptx":    ("📊", C.ACC2), "text":    ("📃", C.TEXT_MED),
    "data":    ("🔧", C.PRI_DIM), "unknown": ("📎", C.TEXT_DIM),
    "folder":  ("📁", C.AMB),
}
_EXT_TO_CAT = {
    **dict.fromkeys(["jpg","jpeg","png","gif","webp","bmp","tiff","svg","ico"], "image"),
    **dict.fromkeys(["mp4","avi","mov","mkv","wmv","flv","webm","m4v"],         "video"),
    **dict.fromkeys(["mp3","wav","ogg","m4a","aac","flac","wma","opus"],        "audio"),
    **dict.fromkeys(["pdf"],                                                     "pdf"),
    **dict.fromkeys(["doc","docx"],                                              "word"),
    **dict.fromkeys(["xls","xlsx","ods"],                                        "excel"),
    **dict.fromkeys(["ppt","pptx"],                                              "pptx"),
    **dict.fromkeys(["py","js","ts","jsx","tsx","html","css","java","c","cpp",
                     "cs","go","rs","rb","php","swift","kt","sh","sql","lua"],   "code"),
    **dict.fromkeys(["zip","rar","tar","gz","7z","bz2","xz"],                   "archive"),
    **dict.fromkeys(["txt","md","rst","log"],                                    "text"),
    **dict.fromkeys(["csv","tsv","json","xml"],                                  "data"),
}

def _file_category(path: Path) -> str:
    if path.is_dir():
        return "folder"
    return _EXT_TO_CAT.get(path.suffix.lower().lstrip("."), "unknown")

def _fmt_size(size: int) -> str:
    if   size < 1024:    return f"{size} B"
    elif size < 1024**2: return f"{size/1024:.1f} KB"
    elif size < 1024**3: return f"{size/1024**2:.1f} MB"
    else:                return f"{size/1024**3:.1f} GB"


# Folders nobody means when they say "this project": dependencies, build output,
# version control. The same list dev_agent skips, so the count on the card is
# the count of files the coding model will actually look at.
_SKIP_DIRS = {".git", ".hg", ".svn", "node_modules", "venv", ".venv", "env",
              "__pycache__", ".mypy_cache", ".pytest_cache", "dist", "build",
              ".idea", ".vscode", ".next", "target", ".jarvis_backup"}


def _count_files(folder: Path, cap: int = 5000) -> int:
    """Files in a project folder, stopping at `cap` — a whole drive dropped by
    mistake must not freeze the window while it is counted."""
    import os
    n = 0
    for _root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS]
        n += len(files)
        if n >= cap:
            return cap
    return n


class FileDropZone(QWidget):
    file_selected = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(46)
        self._current_file: str | None = None
        self._folder_files = 0
        self._hovering  = False
        self._drag_over = False
        self._dash_offset = 0.0
        self._anim_tmr = QTimer(self)
        self._anim_tmr.timeout.connect(self._animate)
        self._anim_tmr.start(40)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self._canvas = _DropCanvas(self)
        layout.addWidget(self._canvas)

    def _animate(self):
        # The marching-ants dashed border is only meaningful while the user is
        # hovering or dragging a file over the zone. When idle, skip the repaint
        # entirely instead of redrawing the whole zone 25×/s forever — that idle
        # repaint held the GIL and stole time from the audio/response threads.
        if not (self._hovering or self._drag_over):
            return
        self._dash_offset = (self._dash_offset + 0.8) % 20
        self._canvas.update()

    def dragEnterEvent(self, e: QDragEnterEvent):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
            self._drag_over = True; self._canvas.update()

    def dragLeaveEvent(self, e):
        self._drag_over = False; self._canvas.update()

    def dropEvent(self, e: QDropEvent):
        self._drag_over = False
        urls = e.mimeData().urls()
        if urls:
            path = urls[0].toLocalFile()
            if Path(path).is_file() or Path(path).is_dir():
                self._set_file(path)
        self._canvas.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._browse()

    def enterEvent(self, e):
        self._hovering = True; self._canvas.update()

    def leaveEvent(self, e):
        self._hovering = False; self._canvas.update()

    def current_file(self) -> str | None:
        return self._current_file

    def clear_file(self):
        self._current_file = None; self._canvas.update()

    def _browse(self):
        # Qt has no single dialog that picks "a file or a folder", so the click
        # asks which — a folder is what the coding model works on.
        menu = QMenu(self)
        menu.setStyleSheet(
            f"QMenu {{ background: {C.DARK}; color: {C.TEXT}; "
            f"border: 1px solid {C.BORDER_B}; }}"
            f"QMenu::item {{ padding: 6px 18px; }}"
            f"QMenu::item:selected {{ background: {C.PRI_GHO}; }}")
        pick_file = menu.addAction("📄  Choose a file…")
        pick_dir = menu.addAction("📁  Choose a folder…  (for coding)")
        chosen = menu.exec(QCursor.pos())
        if chosen is pick_dir:
            path = QFileDialog.getExistingDirectory(
                self, "Select a project folder for Veridic 1.0", str(Path.home()))
            if path:
                self._set_file(path)
            return
        if chosen is not pick_file:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Select a file for Veridic 1.0", str(Path.home()),
            "All Files (*.*);;"
            "Images (*.jpg *.jpeg *.png *.gif *.webp *.bmp *.svg);;"
            "Documents (*.pdf *.docx *.txt *.md *.pptx);;"
            "Data (*.csv *.xlsx *.json *.xml);;"
            "Code (*.py *.js *.ts *.html *.css *.java *.cpp *.go);;"
            "Audio (*.mp3 *.wav *.ogg *.m4a *.aac *.flac);;"
            "Video (*.mp4 *.avi *.mov *.mkv *.wmv *.webm);;"
            "Archives (*.zip *.rar *.tar *.gz *.7z)",
        )
        if path:
            self._set_file(path)

    def _set_file(self, path: str):
        self._current_file = path
        self._folder_files = _count_files(Path(path)) if Path(path).is_dir() else 0
        self._canvas.update()
        self.file_selected.emit(path)


class _DropCanvas(QWidget):
    """The drop zone as one slim row: an icon and a line of text — or, once a
    file is loaded, its name and size with a ✕ at the right end to clear it."""

    def __init__(self, zone: FileDropZone):
        super().__init__(zone)
        self._z = zone

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        z = self._z
        W, H = self.width(), self.height()

        if z._current_file:
            edge, fill = qcol(C.GREEN), blend(C.GREEN, 0.07)
        elif z._drag_over:
            edge, fill = qcol(C.PRI), blend(C.PRI, 0.14)
        elif z._hovering:
            edge, fill = blend(C.PRI, 0.75), blend(C.PRI, 0.08)
        else:
            edge, fill = blend(C.PRI, 0.38), blend(C.PRI, 0.04)
        p.setBrush(QBrush(fill))
        pen = QPen(edge, 1, Qt.PenStyle.SolidLine if z._current_file else Qt.PenStyle.DashLine)
        pen.setDashOffset(z._dash_offset)
        p.setPen(pen)
        p.setBrush(QBrush(fill))
        p.drawRect(QRectF(0.5, 0.5, W - 1, H - 1))

        if z._current_file:
            self._paint_file(p, W, H)
        elif z._drag_over:
            self._paint_drag_over(p, W, H)
        else:
            self._paint_idle(p, W, H, z._hovering)
        p.end()

    def _paint_idle(self, p, W, H, hover):
        cy = H / 2
        p.setPen(QPen(qcol(C.PRI) if hover else blend(C.PRI, 0.8), 1.6))
        p.drawLine(QLineF(14, cy, 26, cy))
        p.drawLine(QLineF(20, cy - 6, 20, cy + 6))
        p.setFont(px_font(11, QFont.Weight.DemiBold, spacing=1.4))
        p.setPen(QPen(qcol(C.TEXT) if hover else qcol(C.TEXT_MED)))
        fm = p.fontMetrics()
        room = int(W - 44)
        text = "DROP A FILE OR FOLDER  ·  OR CLICK"
        if fm.horizontalAdvance(text) > room:
            text = "DROP A FILE OR FOLDER"
        p.drawText(QRectF(36, 0, W - 44, H), Qt.AlignmentFlag.AlignVCenter,
                   fm.elidedText(text, Qt.TextElideMode.ElideRight, room))

    def _paint_drag_over(self, p, W, H):
        p.setFont(px_font(12, QFont.Weight.DemiBold, spacing=2))
        p.setPen(QPen(qcol(C.PRI)))
        p.drawText(QRectF(0, 0, W, H), Qt.AlignmentFlag.AlignCenter, "RELEASE TO LOAD")

    def _paint_file(self, p, W, H):
        path = Path(self._z._current_file)
        cat = _file_category(path)
        icon, icon_col = _FILE_ICONS.get(cat, _FILE_ICONS["unknown"])
        try:
            size_str = _fmt_size(path.stat().st_size)
        except OSError:
            size_str = "?"
        ext_str = path.suffix.upper().lstrip(".") or "FILE"
        if cat == "folder":
            n = self._z._folder_files
            ext_str, size_str = "FOLDER", f"{n}{'+' if n >= 5000 else ''} files"

        p.setFont(QFont("Segoe UI Emoji", 13) if _OS == "Windows" else QFont("Arial", 13))
        p.setPen(QPen(qcol(icon_col)))
        p.drawText(QRectF(8, 0, 26, H), Qt.AlignmentFlag.AlignCenter, icon)

        tw = W - 40 - 34
        p.setFont(px_font(12, QFont.Weight.DemiBold))
        p.setPen(QPen(qcol(C.WHITE)))
        name = p.fontMetrics().elidedText(path.name, Qt.TextElideMode.ElideMiddle, int(tw))
        p.drawText(QRectF(40, 2, tw, H / 2 - 1),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom, name)
        p.setFont(px_font(10, mono=True))
        p.setPen(QPen(qcol(C.TEXT_DIM)))
        p.drawText(QRectF(40, H / 2 + 1, tw, H / 2 - 3),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, f"{ext_str}  ·  {size_str}")

        # the ✕ that clears it (mousePressEvent treats the last 34 px as this)
        p.setPen(QPen(with_alpha(C.RED, 0.8), 1.6))
        xc, yc = W - 17, H / 2
        p.drawLine(QLineF(xc - 5, yc - 5, xc + 5, yc + 5))
        p.drawLine(QLineF(xc + 5, yc - 5, xc - 5, yc + 5))

    def mousePressEvent(self, e):
        z = self._z
        if z._current_file and e.pos().x() > self.width() - 34:
            z.clear_file()
        else:
            z.mousePressEvent(e)


class _CameraPreview(QWidget):
    """Floating overlay that briefly shows what the camera captured."""

    _W, _H = 244, 188

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            _CameraPreview {{
                background: {C.PANEL2};
                border: 1px solid {C.BORDER_A};
                border-radius: 14px;
            }}
        """)
        self.setFixedWidth(self._W)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 10)
        lay.setSpacing(6)

        hdr = QHBoxLayout()
        title = QLabel("Camera capture")
        title.setFont(px_font(12, QFont.Weight.DemiBold))
        title.setStyleSheet(f"color: {C.TEXT}; background: transparent;")
        hdr.addWidget(title)
        hdr.addStretch()
        close_btn = IconButton("close", 24, colour="TEXT_MED", radius=6)
        close_btn.setToolTip("Dismiss preview")
        close_btn.clicked.connect(self.hide)
        hdr.addWidget(close_btn)
        lay.addLayout(hdr)

        self._img_lbl = QLabel()
        self._img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._img_lbl.setStyleSheet("background: transparent;")
        lay.addWidget(self._img_lbl)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

        self.hide()

    def show_frame(self, img_bytes: bytes) -> None:
        px = QPixmap()
        px.loadFromData(img_bytes)
        if not px.isNull():
            max_w = self._W - 12
            scaled = px.scaled(
                max_w, 160,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self._img_lbl.setPixmap(scaled)
            self._img_lbl.setFixedSize(scaled.width(), scaled.height())
            self.adjustSize()
        self.show()
        self.raise_()
        self._timer.start(6_000)   # auto-dismiss after 6 s


# ═════════════════════════════════════════════════════════════════════════════
#  Mark LVII building blocks
# ═════════════════════════════════════════════════════════════════════════════
# All painted rather than styled: a stylesheet cannot cut a corner or light an
# edge, and painting reads the palette at paint time, so every one of these
# re-themes live with the accent picker at no cost.

class HoloPanel(QWidget):
    """A glass "screen": a translucent panel with two cut corners, lit edges and
    a header strip carrying a title and a short code. Children go in `body`;
    small buttons can sit at the right of the header (add_header_widget)."""

    HEADER = 30

    def __init__(self, title: str = "", code: str = "", parent=None, pad: int = 10,
                 lean: str = ""):
        super().__init__(parent)
        self._title, self._code = str(title or ""), str(code or "")
        self._lean = ""          # accepted for older callers; panels are square
        self._header_widgets: list[QWidget] = []
        self._side, self._index = "", 0
        self._reveal, self._flash, self._hover = 1.0, 0.0, False
        self._mask = None
        self.body = QVBoxLayout(self)
        top = self.HEADER + 5 if title else pad
        self.body.setContentsMargins(pad + 2, top, pad + 2, pad + 2)
        self.body.setSpacing(6)

    def set_title(self, text: str) -> None:
        self._title = str(text or "")
        self.update()

    def set_code(self, text: str) -> None:
        text = str(text or "")
        if text != self._code and self._code:
            self._flash_code()
        self._code = text
        self.update()

    def add_header_widget(self, w: QWidget) -> None:
        w.setParent(self)
        self._header_widgets.append(w)
        w.show()
        self._place_header()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_header()
        if self._mask is not None:
            self._mask.setGeometry(self.rect())

    def _header_right(self) -> float:
        x = self.width() - 14
        for w in self._header_widgets:
            if not w.isHidden():
                x -= w.width() + 6
        return x

    def _place_header(self) -> None:
        x = self.width() - 14
        for w in reversed(self._header_widgets):
            if w.isHidden():
                continue
            x -= w.width()
            w.move(int(x), int((self.HEADER - w.height()) / 2 + 2))
            x -= 6

    def paintEvent(self, _):
        """Mark 58: dark glass with a faint scanline texture, a hairline frame
        and bright L-shaped brackets on the four corners - the panel reads as a
        projected display, not a box. The header: a lit marker, the title, the
        code in amber, and a segmented line under them that is brightest where
        the title starts."""
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        from gui.look import LOOK
        if LOOK.hud:
            self._paint_hud(p, W, H)
            p.end()
            return
        r = QRectF(0.5, 0.5, W - 1, H - 1)

        g = QLinearGradient(0, 0, 0, H)
        g.setColorAt(0.0, blend(C.PRI, 0.075))
        g.setColorAt(0.35, blend(C.PRI, 0.035))
        g.setColorAt(1.0, blend(C.PRI, 0.018))
        p.fillRect(r, QBrush(g))
        # scanlines: one faint line every 3 px
        p.setPen(QPen(with_alpha(C.PRI, 0.035), 1))
        y = 2.0
        while y < H:
            p.drawLine(QLineF(1, y, W - 1, y))
            y += 3.0
        # the hairline frame
        p.setPen(QPen(with_alpha(C.PRI, 0.22), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(r)
        # corner brackets
        k = min(16.0, W / 5, H / 5)
        p.setPen(QPen(qcol(C.PRI), 2))
        for (x, y, dx, dy) in ((1, 1, 1, 1), (W - 1, 1, -1, 1), (1, H - 1, 1, -1), (W - 1, H - 1, -1, -1)):
            p.drawLine(QLineF(x, y, x + dx * k, y))
            p.drawLine(QLineF(x, y, x, y + dy * k))
        if self._title:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(qcol(C.PRI)))
            p.drawPolygon(QPolygonF([QPointF(12, 11), QPointF(17, 16), QPointF(12, 21)]))
            right = self._header_right()
            code_w = 0.0
            if self._code:
                p.setFont(px_font(10, mono=True))
                code_w = p.fontMetrics().horizontalAdvance(self._code) + 8
                p.setPen(QPen(qcol(C.AMB)))
                p.drawText(QRectF(right - code_w, 6, code_w, 20),
                           Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, self._code)
            p.setFont(px_font(11, QFont.Weight.DemiBold, spacing=2.2))
            p.setPen(QPen(qcol(C.PRI)))
            room = max(10.0, right - code_w - 26)
            p.drawText(QRectF(23, 6, room, 20), Qt.AlignmentFlag.AlignVCenter,
                       p.fontMetrics().elidedText(self._title, Qt.TextElideMode.ElideRight, int(room)))
            # the segmented line under the header
            yh = float(self.HEADER)
            x, i = 12.0, 0
            while x < W - 12:
                seg = 10.0 if i % 4 else 22.0
                bright = max(0.10, 0.75 - i * 0.05)
                p.setPen(QPen(with_alpha(C.PRI, bright), 1.4 if i == 0 else 1.0))
                p.drawLine(QLineF(x, yh, min(W - 12, x + seg), yh))
                x += seg + 4
                i += 1
        p.end()

    # ── Mark 58 HUD modules ─────────────────────────────────────────────────
    def set_side(self, side: str, index: int = 0) -> None:
        """Where the panel stands ("left" / "right"), and its number in the
        header. A panel without a side floats (drawers)."""
        self._side, self._index = side, int(index)
        self.update()

    def node_point(self) -> QPointF:
        """Where the line from the core meets this panel, in its own space."""
        x = self.width() - 4 if self._side != "right" else 4
        return QPointF(x, self.HEADER)

    def start_reveal(self, delay_ms: int = 0) -> None:
        """Start-up wipe retired with the flat-matte cull; kept for callers."""
        self._reveal = 1.0

    def _on_reveal(self, v) -> None:
        self._reveal = float(v)
        if self._mask is not None:
            if self._reveal >= 0.999:
                self._mask.hide()
            else:
                self._mask.update()
        self.update()

    def _flash_code(self) -> None:
        from gui.look import LOOK
        if not LOOK.hud or LOOK.motion <= 0 or self._reveal < 1.0:
            return
        from PyQt6.QtCore import QVariantAnimation
        a = QVariantAnimation(self)
        a.setStartValue(0.0)
        a.setEndValue(1.0)
        a.setDuration(650)

        def step(v):
            self._flash = float(v)
            self.update()
        a.valueChanged.connect(step)
        a.finished.connect(lambda: setattr(self, "_flash", 0.0))
        self._flash_anim = a
        a.start()

    def enterEvent(self, e):
        super().enterEvent(e)
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        super().leaveEvent(e)
        self._hover = False
        self.update()

    def _paint_hud(self, p: QPainter, W: int, H: int) -> None:
        """Rounded minimalist panel: C.PANEL fill, subtle C.BORDER outline,
        clean sentence-case header and hairline divider."""
        floating = not self._side
        hdr = float(self.HEADER)
        rect = QRectF(0.5, 0.5, max(0.0, W - 1.0), max(0.0, H - 1.0))

        p.setBrush(QBrush(qcol(C.PANEL2 if floating else C.PANEL)))
        p.setPen(QPen(qcol(C.BORDER_A if floating else C.BORDER), 1))
        p.drawRoundedRect(rect, 20.0, 20.0)

        if self._title:
            right = float(W - 14)
            for wdg in self._header_widgets:
                if not wdg.isHidden():
                    right = min(right, float(wdg.x()) - 8.0)
            code_w = 0.0
            if self._code:
                p.setFont(px_font(11, QFont.Weight.Medium, mono=True))
                code_w = p.fontMetrics().horizontalAdvance(self._code)
                p.setPen(QPen(qcol(C.TEXT_DIM)))
                p.drawText(QRectF(right - code_w, 6, code_w, 20),
                           Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                           self._code)
                right -= code_w + 10.0
            title = self._title if (not self._title.isupper() or len(self._title) <= 4) else self._title.capitalize()
            p.setFont(px_font(13, QFont.Weight.DemiBold))
            fm = p.fontMetrics()
            room = max(10.0, right - 14.0)
            p.setPen(QPen(qcol(C.TEXT)))
            p.drawText(QRectF(14, 6, room, 20), Qt.AlignmentFlag.AlignVCenter,
                       fm.elidedText(title, Qt.TextElideMode.ElideRight, int(room)))

            p.setPen(QPen(qcol(C.BORDER), 1))
            p.drawLine(QLineF(14, hdr + 2, W - 14, hdr + 2))


class _RevealMask(QWidget):
    """Covers a panel's contents during its start-up build and wipes away
    from the top, a bright scan line at the edge."""

    def __init__(self, panel):
        super().__init__(panel)
        self._panel = panel
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        W, H = self.width(), self.height()
        top = float(self._panel.HEADER) + 2
        y = top + (H - top) * max(0.0, min(1.0, self._panel._reveal))
        p.fillRect(QRectF(0, y, W, H - y), qcol(C.BG))
        g = QLinearGradient(0, y - 18, 0, y)
        g.setColorAt(0.0, with_alpha(C.PRI, 0.0))
        g.setColorAt(1.0, with_alpha(C.PRI, 0.22))
        p.fillRect(QRectF(0, y - 18, W, 18), QBrush(g))
        p.setPen(QPen(with_alpha(C.WHITE, 0.8), 1.2))
        p.drawLine(QLineF(0, y, W, y))
        p.end()


class PanelText:
    """Stands in for a QLabel whose words a HoloPanel now paints in its header,
    so code written against the label — setText, text — keeps working."""

    def __init__(self, panel: HoloPanel, which: str = "title"):
        self._panel, self._which = panel, which

    def setText(self, text) -> None:
        (self._panel.set_title if self._which == "title" else self._panel.set_code)(text)

    def text(self) -> str:
        return self._panel._title if self._which == "title" else self._panel._code

    def setStyleSheet(self, *_a) -> None:
        pass

    def setFont(self, *_a) -> None:
        pass


class RingGauge(QWidget):
    """A 270° dial: graduations, a track, the value arc with a soft glow, the
    figure in the middle and the label in the gauge's open mouth."""

    def __init__(self, label: str, parent=None):
        super().__init__(parent)
        self._label = label
        self._v, self._text = 0.0, "--"
        self.setMinimumSize(70, 74)

    def set_value(self, pct: float, text: str) -> None:
        v = max(0.0, min(100.0, float(pct)))
        if v == self._v and text == self._text:
            return
        self._v, self._text = v, text
        self.update()

    def paintEvent(self, _):
        """Playbill: a flat 270° dial of 27 segments, lit up to the value, an
        inner hairline ring, the figure in the middle and the name in the open
        mouth. Amber from 85 %, where a reading wants a look."""
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        r = min(W - 6, H - 6) / 2
        cx, cy = W / 2, H / 2 - 2
        na = self._text in ("N/A", "--")
        col = blend(C.PRI, 0.45) if na else (qcol(C.AMB) if self._v >= 85 else qcol(C.PRI))
        n, start, sweep = 27, 225.0, 270.0
        step = sweep / n
        lit = 0 if na else round(n * self._v / 100.0)
        box = QRectF(cx - r * 0.82, cy - r * 0.82, r * 1.64, r * 1.64)
        for i in range(n):
            a0 = start - i * step
            on = i < lit
            pen = QPen(col if on else with_alpha(C.PRI, 0.14), max(3.0, r * 0.13))
            pen.setCapStyle(Qt.PenCapStyle.FlatCap)
            p.setPen(pen)
            p.drawArc(box, int((a0 - 1.2) * 16), int(-(step - 2.4) * 16))
        # inner hairline and an outer tick at each quarter
        p.setPen(QPen(with_alpha(C.PRI, 0.30), 1))
        ir = r * 0.58
        p.drawEllipse(QPointF(cx, cy), ir, ir)
        for deg in (225, 135, 45, -45):
            a = math.radians(deg)
            p.drawLine(QLineF(cx + math.cos(a) * r * 0.97, cy - math.sin(a) * r * 0.97,
                              cx + math.cos(a) * r * 1.03, cy - math.sin(a) * r * 1.03))
        p.setFont(px_font(max(9, int(r * 0.34)), QFont.Weight.DemiBold, mono=True))
        p.setPen(QPen(qcol(C.WHITE) if not na else blend(C.PRI, 0.5)))
        p.drawText(QRectF(cx - r, cy - r * 0.32, r * 2, r * 0.64), Qt.AlignmentFlag.AlignCenter, self._text)
        p.setFont(px_font(8, QFont.Weight.DemiBold, spacing=1.5))
        p.setPen(QPen(qcol(C.TEXT_MED)))
        p.drawText(QRectF(0, cy + r * 0.55, W, 14), Qt.AlignmentFlag.AlignCenter, self._label)
        p.end()

class Sparkline(QWidget):
    """A scrolling line graph over a faint grid. The scale follows the largest
    recent value but never drops below `floor`, so an idle line stays low
    instead of magnifying noise to full height."""

    def __init__(self, samples: int = 60, floor: float = 0.25, parent=None):
        super().__init__(parent)
        self._vals: deque = deque(maxlen=samples)
        self._floor = floor
        self.setMinimumHeight(48)

    def push(self, value: float) -> None:
        self._vals.append(max(0.0, float(value)))
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        p.setPen(QPen(blend(C.PRI, 0.10), 1))
        for i in range(1, 4):
            p.drawLine(QLineF(0, H * i / 4, W, H * i / 4))
        for i in range(1, 8):
            p.drawLine(QLineF(W * i / 8, 0, W * i / 8, H))
        vals = list(self._vals)
        if len(vals) < 2:
            p.end()
            return
        top = max(self._floor, max(vals)) * 1.15
        n = self._vals.maxlen or len(vals)
        x0 = W * (n - len(vals)) / max(1, n - 1)
        pts = [QPointF(x0 + W * i / max(1, n - 1), H - 3 - (H - 8) * (v / top)) for i, v in enumerate(vals)]
        path = QPainterPath(pts[0])
        for pt in pts[1:]:
            path.lineTo(pt)
        area = QPainterPath(path)
        area.lineTo(pts[-1].x(), H)
        area.lineTo(pts[0].x(), H)
        area.closeSubpath()
        g = QLinearGradient(0, 0, 0, H)
        g.setColorAt(0, with_alpha(C.PRI, 0.35))
        g.setColorAt(1, with_alpha(C.PRI, 0.0))
        p.fillPath(area, QBrush(g))
        p.setPen(QPen(qcol(C.PRI), 1.5))
        p.drawPath(path)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(qcol(C.WHITE)))
        p.drawEllipse(pts[-1], 2.5, 2.5)
        p.end()


class DataRow(QWidget):
    """KEY ........ value — one fact per row."""

    def __init__(self, key: str, value: str = "--", colour: str | None = None, parent=None):
        super().__init__(parent)
        self._key, self._value, self._colour = key, value, colour
        self.setFixedHeight(20)

    def set_value(self, value: str, colour: str | None = None) -> None:
        if value == self._value and colour == self._colour:
            return
        self._value, self._colour = value, colour
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        W, H = self.width(), self.height()
        p.setFont(px_font(10, QFont.Weight.DemiBold, spacing=1.2))
        p.setPen(QPen(qcol(C.TEXT_DIM)))
        kw = p.fontMetrics().horizontalAdvance(self._key) + 6
        p.drawText(QRectF(0, 0, W, H), Qt.AlignmentFlag.AlignVCenter, self._key)
        p.setFont(px_font(11, QFont.Weight.Medium, mono=True))
        room = max(10, int(W - kw - 12))
        value = p.fontMetrics().elidedText(self._value, Qt.TextElideMode.ElideRight, room)
        vw = p.fontMetrics().horizontalAdvance(value) + 6
        p.setPen(QPen(qcol(_pal(self._colour) or C.TEXT)))
        p.drawText(QRectF(0, 0, W, H), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, value)
        p.setPen(QPen(blend(C.PRI, 0.22), 1, Qt.PenStyle.DotLine))
        if W - vw > kw:
            p.drawLine(QLineF(kw, H / 2 + 3, W - vw, H / 2 + 3))
        p.end()


def paint_icon(p: QPainter, kind: str, r: QRectF, col: QColor, stroke: float = 1.6) -> None:
    """Delegate to the unified local outline icon library (gui/icons.py)."""
    from gui.icons import paint_icon as _draw_icon
    _draw_icon(p, kind, r, col, stroke)


class IconButton(QPushButton):
    """A clean painted button: rounded hover surface, outline icon, optional label."""

    def __init__(self, kind: str, size: int = 34, text: str = "", colour: str | None = None,
                 radius: int = 10, filled: bool = False, parent=None):
        super().__init__(parent)
        self._kind, self._label, self._colour = kind, str(text or ""), colour
        self._radius = int(radius)
        self._filled = bool(filled)
        self._compact = not text
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        if self._compact:
            self.setFixedSize(size, size)
        else:
            self.setFixedHeight(size)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setStyleSheet("QPushButton { background: transparent; border: none; }")

    def set_look(self, kind: str | None = None, text: str | None = None,
                 colour: str | None = None, filled: bool | None = None) -> None:
        if kind is not None:
            self._kind = kind
        if text is not None:
            self._label = str(text)
        if filled is not None:
            self._filled = bool(filled)
        self._colour = colour
        self.update()

    def setText(self, text) -> None:          # noqa: N802 - Qt naming
        self._label = str(text or "")
        self.update()

    def text(self) -> str:
        return self._label

    def enterEvent(self, e):
        super().enterEvent(e)
        self.update()

    def leaveEvent(self, e):
        super().leaveEvent(e)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        enabled = self.isEnabled()
        col = qcol(_pal(self._colour) or C.TEXT_MED)
        if not enabled:
            col = qcol(C.TEXT_DIM)
        hot = self.underMouse() or self.isDown()
        checked = self.isChecked()
        is_send_solid = (self._kind == "send" and enabled and self._filled) or (
            self._kind == "send" and enabled and self._colour is None)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)

        if is_send_solid:
            bg_col = qcol(C.ACC if hot else C.PRI)
            p.setBrush(QBrush(bg_col))
            p.setPen(QPen(qcol(C.TEXT), 1.5) if self.hasFocus() else Qt.PenStyle.NoPen)
            p.drawRoundedRect(rect, self._radius, self._radius)
            fg_col = qcol(C.BG)
        elif self._filled and enabled:
            p.setBrush(QBrush(blend(col, 0.22 if hot else 0.14, C.PANEL2)))
            p.setPen(QPen(qcol(C.PRI), 1.4) if self.hasFocus() else QPen(blend(col, 0.35, C.PANEL2), 1))
            p.drawRoundedRect(rect, self._radius, self._radius)
            fg_col = col
        elif hot or checked or self.hasFocus():
            p.setBrush(QBrush(qcol(C.SELECTED if checked else C.HOVER)))
            p.setPen(QPen(qcol(C.PRI), 1.4) if self.hasFocus() else Qt.PenStyle.NoPen)
            p.drawRoundedRect(rect, self._radius, self._radius)
            fg_col = qcol(C.TEXT) if (enabled and self._colour is None) else col
        else:
            fg_col = col

        if self._compact:
            icon_s = min(W, H) * 0.50
            paint_icon(p, self._kind, QRectF((W - icon_s) / 2.0, (H - icon_s) / 2.0,
                                             icon_s, icon_s), fg_col)
        else:
            paint_icon(p, self._kind, QRectF(12, (H - 16) / 2.0, 16, 16), fg_col)
            p.setFont(px_font(13, QFont.Weight.Medium))
            p.setPen(QPen(fg_col))
            room = max(10, W - 44)
            p.drawText(QRectF(36, 0, room, H), Qt.AlignmentFlag.AlignVCenter,
                       p.fontMetrics().elidedText(self._label, Qt.TextElideMode.ElideRight, room))
        p.end()


class NoticeBellButton(QPushButton):
    """Header bell button: a quiet icon with a restrained count badge when active."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._count = 0
        self.setFixedSize(36, 36)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setStyleSheet("QPushButton { background: transparent; border: none; }")
        self.set_count(0)

    def set_count(self, n: int) -> None:
        try:
            self._count = max(0, int(n))
        except (TypeError, ValueError):
            self._count = 0
        self.setToolTip(
            f"{self._count} notice{'s' if self._count != 1 else ''}"
            if self._count else "Notices")
        self.update()

    def enterEvent(self, e):
        super().enterEvent(e)
        self.update()

    def leaveEvent(self, e):
        super().leaveEvent(e)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        hot = self.underMouse() or self.isDown() or self.hasFocus()
        if hot:
            p.setPen(QPen(qcol(C.PRI), 1.4) if self.hasFocus() else Qt.PenStyle.NoPen)
            p.setBrush(QBrush(qcol(C.HOVER)))
            p.drawRoundedRect(QRectF(1, 1, W - 2, H - 2), 12, 12)
        col = qcol(C.TEXT if (self._count or hot) else C.TEXT_MED)
        paint_icon(p, "bell", QRectF((W - 18) / 2.0, (H - 18) / 2.0, 18, 18), col)
        if self._count > 0:
            text = str(self._count) if self._count < 100 else "99+"
            p.setFont(px_font(9, QFont.Weight.DemiBold, mono=True))
            tw = max(14, p.fontMetrics().horizontalAdvance(text) + 7)
            badge = QRectF(W - tw - 1, 2, tw, 14)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(qcol(C.PRI)))
            p.drawRoundedRect(badge, 7, 7)
            p.setPen(QPen(qcol(C.BG)))
            p.drawText(badge, Qt.AlignmentFlag.AlignCenter, text)
        p.end()


class ArcLogo(QWidget):
    """The small arc-reactor mark at the left of the header."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(34, 34)

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        cx = cy = 17
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(qcol(C.PRI), 1.6))
        p.drawEllipse(QPointF(cx, cy), 13, 13)
        p.setPen(QPen(blend(C.PRI, 0.7), 2.2))
        for i in range(10):
            a = math.radians(i * 36 + 90)
            p.drawLine(QLineF(cx + math.cos(a) * 7.5, cy + math.sin(a) * 7.5,
                              cx + math.cos(a) * 10.5, cy + math.sin(a) * 10.5))
        p.setBrush(QBrush(qcol(C.WHITE)))
        p.setPen(QPen(qcol(C.PRI), 1))
        p.drawEllipse(QPointF(cx, cy), 4, 4)
        p.end()


class StateChip(QWidget):
    """What the assistant is doing, in the middle of the header."""

    _COLOURS = {"LISTENING": "GREEN", "SPEAKING": "ACC", "THINKING": "ACC2",
                "PROCESSING": "ACC2", "MUTED": "MUTED_C"}

    def __init__(self, parent=None):
        super().__init__(parent)
        self._state = "INITIALISING"
        self.setFixedSize(196, 34)

    def set_state(self, state: str) -> None:
        state = str(state or "").upper()
        if state != self._state:
            self._state = state
            self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        col = qcol(getattr(C, self._COLOURS.get(self._state, "PRI")))
        from gui.look import LOOK
        if LOOK.hud:
            p.setBrush(QBrush(with_alpha(col, 0.07)))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRect(QRectF(4, 4, W - 8, H - 8))
            p.setPen(QPen(with_alpha(col, 0.85), 1.4))
            for x, d in ((1.5, 1), (W - 1.5, -1)):
                p.drawLine(QLineF(x, 3, x, H - 3))
                p.drawLine(QLineF(x, 3, x + d * 7, 3))
                p.drawLine(QLineF(x, H - 3, x + d * 7, H - 3))
        else:
            p.setBrush(QBrush(blend(col, 0.10)))
            p.setPen(QPen(blend(col, 0.55), 1))
            p.drawPolygon(chamfer(QRectF(0.5, 0.5, W - 1, H - 1), 9, ("tl", "tr", "br", "bl")))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(col))
        p.drawEllipse(QPointF(22, H / 2), 3.5, 3.5)
        p.setFont(px_font(12, QFont.Weight.DemiBold, spacing=2.6))
        p.setPen(QPen(col))
        p.drawText(QRectF(38, 0, W - 44, H), Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(self._state.capitalize(), Qt.TextElideMode.ElideRight, int(W - 44)))
        p.end()


class StatusPill(QPushButton):
    """Dynamic content-fitted state pill under the avatar: shows what JARVIS is
    doing and toggles the microphone when clicked."""

    _COLOURS = {"LISTENING": "GREEN", "SPEAKING": "ACC", "THINKING": "ACC2",
                "PROCESSING": "ACC2", "MUTED": "MUTED_C", "OFFLINE": "RED"}
    _LABELS = {"INITIALISING": "Initialising", "IDLE": "Idle", "LISTENING": "Listening",
               "THINKING": "Thinking", "PROCESSING": "Processing", "SPEAKING": "Speaking",
               "MUTED": "Muted", "OFFLINE": "Offline", "STANDBY": "Standby", "SLEEPING": "Sleeping"}

    def __init__(self, parent=None):
        super().__init__(parent)
        self._state = "INITIALISING"
        self.setFixedHeight(28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setStyleSheet("QPushButton { background: transparent; border: none; }")
        self._sync_width()

    def _label(self) -> str:
        return self._LABELS.get(self._state, self._state.capitalize() or "Idle")

    def _sync_width(self) -> None:
        from PyQt6.QtGui import QFontMetrics
        fm = QFontMetrics(px_font(12, QFont.Weight.Medium))
        tw = fm.horizontalAdvance(self._label())
        self.setFixedWidth(max(72, tw + 38))
        self.updateGeometry()

    def sizeHint(self) -> QSize:
        from PyQt6.QtGui import QFontMetrics
        fm = QFontMetrics(px_font(12, QFont.Weight.Medium))
        return QSize(max(72, fm.horizontalAdvance(self._label()) + 38), 28)

    def set_state(self, state: str) -> None:
        state = str(state or "").upper()
        if state != self._state:
            self._state = state
            self._sync_width()
            self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        col_name = self._COLOURS.get(self._state, "TEXT_MED")
        col = qcol(getattr(C, col_name))
        hot = self.underMouse() or self.isDown()
        neutral = self._state in ("IDLE", "INITIALISING", "STANDBY", "SLEEPING")
        fill = qcol(C.HOVER if hot else C.PANEL2) if neutral else blend(col, 0.18 if hot else 0.10, C.BG)
        edge = qcol(C.PRI if self.hasFocus() else (C.BORDER_A if hot else C.BORDER)) if neutral else (
            qcol(C.PRI) if self.hasFocus() else blend(col, 0.65 if hot else 0.38, C.BG))
        p.setBrush(QBrush(fill))
        p.setPen(QPen(edge, 1.3 if self.hasFocus() else 1.0))
        rad = (H - 1.0) / 2.0
        p.drawRoundedRect(QRectF(0.5, 0.5, W - 1.0, H - 1.0), rad, rad)
        label = self._label()
        p.setFont(px_font(12, QFont.Weight.Medium))
        tw = p.fontMetrics().horizontalAdvance(label)
        content_w = 6.0 + 7.0 + tw
        x0 = (W - content_w) / 2.0
        dot_col = qcol(C.TEXT_DIM) if neutral else col
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(dot_col))
        p.drawEllipse(QPointF(x0 + 3.0, H / 2.0), 3.0, 3.0)
        p.setPen(QPen(qcol(C.TEXT_MED) if neutral else col))
        p.drawText(QRectF(x0 + 13.0, 0, tw + 4.0, H), Qt.AlignmentFlag.AlignVCenter, label)
        p.end()


class HeaderBar(QWidget):
    """Playbill masthead ground: flat matte ink with a brass hairline."""

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        W, H = self.width(), self.height()
        p.fillRect(self.rect(), qcol(C.BG))
        p.setPen(QPen(qcol(C.BORDER_B), 1))
        p.drawLine(QLineF(0, H - 0.5, W, H - 0.5))
        p.end()


class StatusStrip(QWidget):
    """The footer: status dots with labels on the left, one line on the right."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(26)
        self._items: list[tuple[str, str]] = []
        self._right = ""

    def set_items(self, items) -> None:
        items = [(str(a), str(b)) for a, b in items]
        if items != self._items:
            self._items = items
            self.update()

    def set_right(self, text: str) -> None:
        self._right = str(text or "")
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        p.fillRect(self.rect(), blend(C.PRI, 0.03))
        p.setPen(QPen(blend(C.PRI, 0.2), 1))
        p.drawLine(QLineF(0, 0.5, W, 0.5))
        p.setFont(px_font(9.5, QFont.Weight.DemiBold, spacing=1.4))
        fm = p.fontMetrics()
        right_w = fm.horizontalAdvance(self._right) + 14
        x = 14.0
        for label, colour in self._items:
            w = fm.horizontalAdvance(label)
            if x + w + 11 > W - right_w - 10:
                break
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(qcol(_pal(colour) or C.PRI)))
            p.drawEllipse(QPointF(x + 3, H / 2), 2.6, 2.6)
            p.setPen(QPen(qcol(C.TEXT_MED)))
            p.drawText(QRectF(x + 11, 0, w + 4, H), Qt.AlignmentFlag.AlignVCenter, label)
            x += w + 34
        p.setPen(QPen(qcol(C.TEXT_DIM)))
        p.drawText(QRectF(0, 0, W - 14, H), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                   self._right)
        p.end()


def _pal(colour):
    """A palette name ("GREEN") or a hex value ("#rrggbb") -> a hex value.
    Names are resolved at paint time, so they follow a live re-theme."""
    if isinstance(colour, str) and colour and not colour.startswith("#"):
        return getattr(C, colour, None)
    return colour


class CommandFrame(QWidget):
    """The frame the command line sits in; it lights up while the line has focus."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(40)
        app = QApplication.instance()
        if app is not None:
            app.focusChanged.connect(self._on_focus)

    def _on_focus(self, *_a):
        try:
            self.update()
        except RuntimeError:        # the C++ object is already gone at shutdown
            pass

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        fw = QApplication.focusWidget()
        focus = fw is not None and self.isAncestorOf(fw)
        p.setBrush(QBrush(blend(C.PRI, 0.10 if focus else 0.06)))
        p.setPen(QPen(blend(C.PRI, 0.95 if focus else 0.5), 1))
        p.drawRect(QRectF(0.5, 0.5, W - 1, H - 1))
        p.end()


class RoutineRow(QWidget):
    """One routine in the ROUTINES list: the name, when it next happens, and an
    on/off switch at the right. The switch turns it on or off; anywhere else on
    the row shows the routine in the content panel."""

    clicked = pyqtSignal(str)
    toggled = pyqtSignal(str, bool)
    SWITCH_W = 30

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(40)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._routine: dict | None = None

    def set_routine(self, routine: dict | None) -> None:
        self._routine = routine
        self.update()

    def mousePressEvent(self, e):
        r = self._routine
        if not r or e.button() != Qt.MouseButton.LeftButton:
            return
        if e.position().x() >= self.width() - self.SWITCH_W - 6:
            self.toggled.emit(r["id"], not r.get("enabled"))
        else:
            self.clicked.emit(r["id"])

    def enterEvent(self, e):
        super().enterEvent(e)
        self.update()

    def leaveEvent(self, e):
        super().leaveEvent(e)
        self.update()

    def paintEvent(self, _):
        r = self._routine
        p = QPainter(self)
        if not p.isActive() or not r:
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W = self.width()
        on = bool(r.get("enabled"))
        col = qcol(C.GREEN if on else C.TEXT_DIM)
        if self.underMouse():
            p.fillRect(self.rect(), blend(C.PRI, 0.08))

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(col))
        p.drawEllipse(QPointF(5, 11), 3, 3)

        sx = W - self.SWITCH_W
        p.setPen(QPen(blend(col, 0.75 if on else 0.45), 1))
        p.setBrush(QBrush(blend(col, 0.22 if on else 0.05)))
        p.drawRoundedRect(QRectF(sx + 0.5, 4.5, self.SWITCH_W - 1, 13), 6.5, 6.5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(col))
        p.drawEllipse(QRectF(sx + self.SWITCH_W - 12 if on else sx + 3, 7, 9, 8))

        p.setFont(px_font(11, QFont.Weight.DemiBold))
        p.setPen(QPen(qcol(C.WHITE if on else C.TEXT_DIM)))
        room = max(10, int(W - 14 - self.SWITCH_W - 8))
        p.drawText(QRectF(14, 1, room, 20), Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(r.get("name") or "", Qt.TextElideMode.ElideRight, room))

        p.setFont(px_font(10))
        p.setPen(QPen(qcol(C.TEXT_DIM)))
        p.drawText(QRectF(14, 21, W - 14, 16), Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(r.get("_when") or "", Qt.TextElideMode.ElideRight, int(W - 14)))
        p.end()


class TaskRow(QWidget):
    """One background task in the TASKS panel: a status dot, the title, how much
    of its budget it has used, and the last thing it reported. Click to see it."""

    clicked = pyqtSignal(str)
    stop_clicked = pyqtSignal(str)
    _COLOURS = {"running": "PRI", "queued": "TEXT_DIM", "scheduled": "ACC2",
                "waiting_quota": "ACC", "done": "GREEN", "failed": "RED", "cancelled": "TEXT_DIM"}

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(46)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._task: dict | None = None
        self._stop_btn = QPushButton("STOP", self)
        self._stop_btn.setFixedSize(42, 18)
        self._stop_btn.setFont(px_font(8, QFont.Weight.DemiBold))
        self._stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._stop_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._stop_btn.setStyleSheet(
            f"QPushButton {{ color: {C.RED}; background: transparent; "
            f"border: 1px solid {C.RED}; border-radius: 6px; padding: 0px; }}"
            f"QPushButton:hover {{ background: {C.RED}; color: {C.BG}; }}"
        )
        self._stop_btn.clicked.connect(self._on_stop)
        self._stop_btn.hide()

    def _on_stop(self) -> None:
        if self._task:
            self.stop_clicked.emit(self._task["id"])

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._stop_btn.move(max(0, self.width() - self._stop_btn.width() - 2), 2)

    def set_task(self, task: dict | None) -> None:
        self._task = task
        show_stop = bool(task and task.get("stop_supported") and task.get("status") == "running")
        self._stop_btn.setVisible(show_stop)
        self.update()

    def mousePressEvent(self, e):
        if self._task and e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self._task["id"])

    def enterEvent(self, e):
        super().enterEvent(e)
        self.update()

    def leaveEvent(self, e):
        super().leaveEvent(e)
        self.update()

    def _state_text(self, t: dict) -> str:
        s = t["status"]
        used = t["used"]["seconds"] / 60
        if s == "running":
            return f"{used:.0f}/{t['budget']['minutes']}m"
        if s == "scheduled":
            return time.strftime("%H:%M", time.localtime(t.get("not_before") or 0))
        return {"waiting_quota": "WAIT", "queued": "QUEUED", "done": "DONE",
                "failed": "FAILED", "cancelled": "STOPPED"}.get(s, s.upper())

    def paintEvent(self, _):
        t = self._task
        p = QPainter(self)
        if not p.isActive() or not t:
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        col = qcol(getattr(C, self._COLOURS.get(t["status"], "PRI")))
        if self.underMouse():
            p.fillRect(self.rect(), blend(C.PRI, 0.08))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(col))
        p.drawEllipse(QPointF(5, 10), 3, 3)

        p.setFont(px_font(10, mono=True))
        state = self._state_text(t)
        sw = p.fontMetrics().horizontalAdvance(state) + 4
        right_pad = (self._stop_btn.width() + 6) if self._stop_btn.isVisible() else 0
        p.setPen(QPen(col))
        p.drawText(QRectF(W - sw - right_pad, 1, sw, 18), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, state)

        p.setFont(px_font(11, QFont.Weight.DemiBold))
        p.setPen(QPen(qcol(C.WHITE)))
        room = max(10, int(W - 16 - sw - right_pad - 6))
        p.drawText(QRectF(14, 1, room, 18), Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(t.get("title") or "", Qt.TextElideMode.ElideRight, room))

        budget = max(1.0, t["budget"]["minutes"] * 60.0)
        frac = 1.0 if t["status"] == "done" else min(1.0, t["used"]["seconds"] / budget)
        p.fillRect(QRectF(14, 22, W - 14, 3), blend(C.PRI, 0.12))
        if frac > 0:
            p.fillRect(QRectF(14, 22, (W - 14) * frac, 3), col)

        last = ""
        for ev in reversed(t.get("events") or []):
            if ev.get("kind") in ("progress", "tool", "note", "finding") or t["status"] in ("failed", "waiting_quota"):
                last = ev.get("text") or ""
                break
        p.setFont(px_font(10))
        p.setPen(QPen(qcol(C.TEXT_DIM)))
        p.drawText(QRectF(14, 27, W - 14, 16), Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(last, Qt.TextElideMode.ElideRight, int(W - 14)))
        p.end()


# ── Mark 58 Deck ──────────────────────────────────────────────────────────────

class AppTiles(QWidget):
    """The open apps as tiles (Windows: the taskbar's own list, never the
    assistant's). A click asks for that app: `picked` carries its name."""

    picked = pyqtSignal(str)
    COLS, MOST = 2, 6

    def __init__(self, parent=None):
        super().__init__(parent)
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(6)
        self._tiles: list[QPushButton] = []
        for i in range(self.MOST):
            b = QPushButton()
            b.setFixedHeight(30)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFont(px_font(9, QFont.Weight.DemiBold, spacing=1.2))
            b.clicked.connect(lambda _=False, i=i: self._click(i))
            b.hide()
            self._grid.addWidget(b, i // self.COLS, i % self.COLS)
            self._tiles.append(b)
        self._names: list[str] = []
        self._empty = QLabel("No other apps are open.")
        self._empty.setFont(px_font(10))
        self._empty.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
        self._grid.addWidget(self._empty, self.MOST, 0, 1, self.COLS)

    def _click(self, i: int) -> None:
        if i < len(self._names):
            self.picked.emit(self._names[i])

    def set_apps(self, apps: list) -> None:
        """apps: [(name, minimized)], front to back."""
        apps = list(apps)[:self.MOST]
        self._names = [a[0] for a in apps]
        for i, b in enumerate(self._tiles):
            if i < len(apps):
                name, minimized = apps[i]
                # Shortened to what the tile can show, with an ellipsis -
                # never cut at both ends.
                room = max(40, (self.width() - self._grid.spacing()) // self.COLS - 18)
                b.setText(b.fontMetrics().elidedText(name.upper(), Qt.TextElideMode.ElideRight, room))
                b.setToolTip(f"{name}{' (minimized)' if minimized else ''} - click to bring it to the front")
                edge = C.TEXT_DIM if minimized else C.BORDER_B
                b.setStyleSheet(
                    f"QPushButton {{ color: {C.WHITE if not minimized else C.TEXT_DIM}; "
                    f"background: {C.PANEL2}; border-radius: 8px; "
                    f"border: 1px solid {edge}; padding: 0 8px; }}"
                    f"QPushButton:hover {{ background: {C.HOVER}; border-color: {C.PRI}; color: {C.TEXT}; }}")
                b.show()
            else:
                b.hide()
        self._empty.setVisible(not apps)


class FrameDecor(QWidget):
    """Subtle rounded hairline frame overlay for floating pop-ups.
    Replaces legacy scanlines/corner brackets while keeping the FrameDecor API."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        parent.installEventFilter(self)
        self.setGeometry(parent.rect())
        self.raise_()

    def eventFilter(self, obj, event):
        if obj is self.parent() and event.type() in (QEvent.Type.Resize, QEvent.Type.Show,
                                                     QEvent.Type.ChildAdded, QEvent.Type.LayoutRequest):
            self.setGeometry(obj.rect())
            self.raise_()
        return False

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        p.setPen(QPen(qcol(C.BORDER_A), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(0.5, 0.5, max(0.0, W - 1.0), max(0.0, H - 1.0)), 18.0, 18.0)
        p.end()
