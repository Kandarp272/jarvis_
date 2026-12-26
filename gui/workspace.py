"""Native controls for the redesigned Veridic 1.0 desktop workspace.

All colours come from `gui.theme.C`, all fonts from `gui.style`, and all icons
from `gui.icons` — zero hardcoded hex literals and zero network assets.
"""
from __future__ import annotations

import platform
import sys

from PyQt6.QtCore import QEasingCurve, QRectF, QSize, Qt, QVariantAnimation, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton,
    QScrollArea, QSizePolicy, QSplitter, QSplitterHandle, QStackedWidget,
    QVBoxLayout, QWidget,
)

from gui.animations import DUR_SIDEBAR, animate_variant
from gui.icons import paint_icon
from gui.style import btn_css, input_css, px_font, scroll_css
from gui.theme import ACCENTS, C, DEFAULT_UI_COLOR, _read_full_config, qcol


def button_style(kind: str = "choice") -> str:
    if kind == "solid":
        return btn_css("solid", align="center")
    if kind == "primary":
        return btn_css("primary", align="center")
    if kind == "ghost":
        return btn_css("ghost", align="center")
    if kind == "danger":
        return btn_css("danger", align="center")
    return (
        f"QPushButton {{ color: {C.TEXT}; background: {C.PANEL2};"
        f" border: 1px solid {C.BORDER}; border-radius: 12px; padding: 6px 12px; }}"
        f"QPushButton:hover {{ background: {C.HOVER}; border-color: {C.BORDER_A}; }}"
        f"QPushButton:focus {{ border-color: {C.PRI}; }}"
        f"QPushButton:disabled {{ color: {C.TEXT_DIM}; border-color: {C.BORDER}; }}"
    )


class PillActionButton(QPushButton):
    """Minimal rounded button with an optional crisp painted outline icon."""

    def __init__(self, text: str, slot=None, icon: str | None = None,
                 height: int = 34, radius: int = 12, ghost: bool = False,
                 compact: bool = False, parent=None):
        super().__init__(text, parent)
        self._icon = icon
        self._radius = int(radius)
        self._ghost = bool(ghost)
        self._compact = bool(compact)
        self._label = str(text or "")
        self.setFont(px_font(13, QFont.Weight.Medium))
        self.setFixedHeight(height)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setStyleSheet("QPushButton { background: transparent; border: none; }")
        if slot is not None:
            self.clicked.connect(slot)
        self._sync_size()

    def setText(self, text: str) -> None:
        self._label = str(text or "")
        super().setText(self._label)
        self._sync_size()
        self.update()

    def set_icon(self, icon: str | None) -> None:
        self._icon = icon
        self._sync_size()
        self.update()

    def set_ghost(self, ghost: bool) -> None:
        self._ghost = bool(ghost)
        self.update()

    def _sync_size(self) -> None:
        from PyQt6.QtGui import QFontMetrics
        if self._compact or not self._label:
            s = self.height()
            self.setMinimumWidth(s)
            self.setMaximumWidth(s)
            return
        self.setMaximumWidth(16777215)
        fm = QFontMetrics(self.font())
        tw = fm.horizontalAdvance(self._label)
        pad = 24 if not self._icon else 44
        self.setMinimumWidth(tw + pad)
        self.updateGeometry()

    def sizeHint(self) -> QSize:
        from PyQt6.QtGui import QFontMetrics
        if self._compact or not self._label:
            return QSize(self.height(), self.height())
        fm = QFontMetrics(self.font())
        pad = 24 if not self._icon else 44
        return QSize(fm.horizontalAdvance(self._label) + pad, self.height())

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        hot = self.underMouse() or self.isDown()
        checked = self.isChecked()
        rect = QRectF(0.5, 0.5, W - 1.0, H - 1.0)
        if self._ghost:
            if hot or checked or self.hasFocus():
                p.setBrush(QBrush(qcol(C.SELECTED if checked else C.HOVER)))
                p.setPen(QPen(qcol(C.BORDER_B), 1.0) if self.hasFocus() else Qt.PenStyle.NoPen)
                p.drawRoundedRect(rect, self._radius, self._radius)
        else:
            p.setBrush(QBrush(qcol(C.HOVER if hot else (C.SELECTED if checked else C.PANEL2))))
            p.setPen(QPen(qcol(C.PRI if self.hasFocus() else (C.BORDER_A if hot else C.BORDER)),
                          1.3 if self.hasFocus() else 1.0))
            p.drawRoundedRect(rect, self._radius, self._radius)
        col = qcol(C.TEXT if (hot or checked or not self._ghost) else C.TEXT_MED)
        if not self.isEnabled():
            col = qcol(C.TEXT_DIM)
        if self._compact or not self._label:
            if self._icon:
                paint_icon(p, self._icon, QRectF((W - 17) / 2.0, (H - 17) / 2.0, 17, 17), col)
        else:
            x = 12.0
            if self._icon:
                paint_icon(p, self._icon, QRectF(x, (H - 16) / 2.0, 16, 16), col)
                x += 23.0
            p.setFont(self.font())
            p.setPen(QPen(col))
            p.drawText(QRectF(x, 0, max(8.0, W - x - 10.0), H),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       self._label)
        p.end()


class ModeSwitch(QWidget):
    """Tactile sliding segmented pill to switch instantly between Avatar and Orb."""

    picked = pyqtSignal(str)

    def __init__(self, options=None, current: str = "face", parent=None):
        super().__init__(parent)
        self._options = list(options or [("face", "Avatar", "face"), ("orb", "Orb", "orb")])
        self._compact = False
        self._current = str(current or "face").lower()
        self._pos = float(self._index_of(self._current))
        self._hover_idx = -1
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(200)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFixedHeight(32)
        self.setToolTip("Switch between animated Avatar and Living Orb")
        self.setAccessibleName("Centrepiece style switcher")
        self._sync_width()

    def _index_of(self, value: str) -> int:
        for i, (k, _lbl, _ic) in enumerate(self._options):
            if k == value:
                return i
        return 0

    def _on_anim(self, v) -> None:
        self._pos = float(v)
        self.update()

    def _sync_width(self) -> None:
        from PyQt6.QtGui import QFontMetrics
        if self._compact:
            self.setFixedWidth(len(self._options) * 32 + 6)
            return
        fm = QFontMetrics(px_font(12, QFont.Weight.Medium))
        seg_w = max((fm.horizontalAdvance(lbl) + 36 for _k, lbl, _ic in self._options), default=68)
        self.setFixedWidth(int(seg_w * len(self._options) + 6))

    def set_compact(self, compact: bool) -> None:
        c = bool(compact)
        if c != self._compact:
            self._compact = c
            self._sync_width()
            self.update()

    def set_current(self, value: str, animate: bool = True) -> None:
        v = str(value or "face").lower()
        if v == self._current:
            return
        self._current = v
        idx = self._index_of(v)
        target = float(idx)
        self._anim.stop()
        if animate and self.isVisible():
            self._anim.setStartValue(self._pos)
            self._anim.setEndValue(target)
            self._anim.start()
        else:
            self._pos = target
            self.update()

    def mouseMoveEvent(self, ev) -> None:
        n = max(1, len(self._options))
        seg_w = (self.width() - 6.0) / n
        idx = int(max(0, min(n - 1, (ev.position().x() - 3.0) // max(1.0, seg_w))))
        if idx != self._hover_idx:
            self._hover_idx = idx
            self.update()

    def leaveEvent(self, _ev) -> None:
        if self._hover_idx != -1:
            self._hover_idx = -1
            self.update()

    def mousePressEvent(self, ev) -> None:
        if ev.button() != Qt.MouseButton.LeftButton:
            return
        n = max(1, len(self._options))
        seg_w = (self.width() - 6.0) / n
        idx = int(max(0, min(n - 1, (ev.position().x() - 3.0) // max(1.0, seg_w))))
        key = self._options[idx][0]
        self.set_current(key, animate=True)
        self.picked.emit(key)

    def keyPressEvent(self, ev) -> None:
        if ev.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Space, Qt.Key.Key_Return):
            n = len(self._options)
            cur = self._index_of(self._current)
            nxt = (cur + (-1 if ev.key() == Qt.Key.Key_Left else 1)) % n
            key = self._options[nxt][0]
            self.set_current(key, animate=True)
            self.picked.emit(key)
            ev.accept()
            return
        super().keyPressEvent(ev)

    def paintEvent(self, _ev) -> None:
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        W, H = self.width(), self.height()
        n = max(1, len(self._options))
        outer = QRectF(0.5, 0.5, W - 1.0, H - 1.0)
        p.setBrush(QBrush(qcol(C.PANEL2)))
        p.setPen(QPen(qcol(C.PRI if self.hasFocus() else C.BORDER), 1.0))
        p.drawRoundedRect(outer, H / 2.0, H / 2.0)

        seg_w = (W - 6.0) / n
        if any(k == self._current for k, _lbl, _ic in self._options):
            tx = 3.0 + self._pos * seg_w
            thumb = QRectF(tx + 0.5, 3.0, seg_w - 1.0, H - 6.0)
            p.setBrush(QBrush(qcol(C.SELECTED)))
            p.setPen(QPen(qcol(C.BORDER_A), 0.9))
            p.drawRoundedRect(thumb, (H - 6.0) / 2.0, (H - 6.0) / 2.0)

        font = px_font(12, QFont.Weight.Medium)
        p.setFont(font)
        fm = p.fontMetrics()
        for i, (key, label, icon) in enumerate(self._options):
            sx = 3.0 + i * seg_w
            active = (key == self._current)
            hot = (i == self._hover_idx)
            col = qcol(C.TEXT if (active or hot) else C.TEXT_MED)
            if self._compact:
                paint_icon(p, icon, QRectF(sx + (seg_w - 15.0) / 2.0, (H - 15.0) / 2.0, 15.0, 15.0), col)
            else:
                iw = 14.0
                tw = fm.horizontalAdvance(label)
                total = iw + 5.0 + tw
                ox = sx + (seg_w - total) / 2.0
                paint_icon(p, icon, QRectF(ox, (H - iw) / 2.0, iw, iw), col)
                p.setPen(QPen(col))
                p.drawText(QRectF(ox + iw + 5.0, 0.0, tw + 2.0, H),
                           Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label)
        p.end()


def action(text: str, slot, kind: str = "secondary", icon: str | None = None,
           height: int = 34, radius: int = 12) -> QPushButton:
    if icon is not None or kind == "ghost":
        b = PillActionButton(text, slot, icon=icon, height=height, radius=radius,
                             ghost=(kind == "ghost"))
        return b
    button = QPushButton(text)
    button.setFont(px_font(13, QFont.Weight.Medium))
    button.setStyleSheet(button_style(kind))
    button.setMinimumHeight(height)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    button.clicked.connect(slot)
    return button


class ComposerInput(QPlainTextEdit):
    """Auto-expanding multiline composer input (1–6 lines), IME-safe Enter to send."""
    returnPressed = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setTabChangesFocus(True)
        self.setAccessibleName("Message")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.document().setDocumentMargin(4)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.document().documentLayout().documentSizeChanged.connect(self._fit)
        self.textChanged.connect(self._fit)
        self._fit()

    def _fit(self, *_):
        lines = max(1, self.document().lineCount())
        lh = max(20, self.fontMetrics().lineSpacing())
        self.setFixedHeight(min(6, lines) * lh + 14)

    def setText(self, text: str) -> None:
        self.setPlainText(text)

    def text(self) -> str:
        return self.toPlainText()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not event.modifiers():
            self.returnPressed.emit()
            return
        super().keyPressEvent(event)


class ComposerFrame(QFrame):
    """Rounded floating-style composer container that lights its border on focus."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ChatDock")
        self._focused = False
        app = QApplication.instance()
        if app is not None:
            app.focusChanged.connect(self._on_focus_changed)
        self._apply_style()

    def _on_focus_changed(self, _old, new) -> None:
        try:
            focused = new is not None and (new is self or self.isAncestorOf(new))
            if focused != self._focused:
                self._focused = focused
                self._apply_style()
        except RuntimeError:
            pass

    def _apply_style(self) -> None:
        border = C.PRI if self._focused else C.BORDER_A
        self.setStyleSheet(
            f"#ChatDock {{ background: {C.BAR_BG}; border: 1px solid {border};"
            " border-radius: 26px; }"
        )


class RailItem(QPushButton):
    """Sidebar navigation item with rounded hover/selection pill and outline icon."""

    def __init__(self, page: str, text: str, icon: str):
        super().__init__(text)
        self.page = page
        self.icon_kind = icon
        self.setProperty("data-page", page)
        self.setToolTip(text)
        self.setAccessibleName(text)
        self.setFont(px_font(14, QFont.Weight.Medium))
        self.setFixedHeight(36)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCheckable(True)
        self._hover_t = 0.0
        self._hover_anim = QVariantAnimation(self)
        self._hover_anim.setDuration(150)
        self._hover_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._hover_anim.valueChanged.connect(self._on_hover_t)

    def _on_hover_t(self, val) -> None:
        self._hover_t = float(val)
        self.update()

    def enterEvent(self, ev) -> None:
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover_t)
        self._hover_anim.setEndValue(1.0)
        self._hover_anim.start()
        super().enterEvent(ev)

    def leaveEvent(self, ev) -> None:
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover_t)
        self._hover_anim.setEndValue(0.0)
        self._hover_anim.start()
        super().leaveEvent(ev)

    def paintEvent(self, _event):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        selected = self.isChecked()
        hot = self.underMouse() or self.isDown()
        if selected or self._hover_t > 0.01 or self.hasFocus():
            if selected:
                fill_c = qcol(C.SELECTED)
            else:
                fc = qcol(C.HOVER)
                fc.setAlphaF(max(0.0, min(1.0, self._hover_t)))
                fill_c = fc
            p.setBrush(QBrush(fill_c))
            p.setPen(QPen(qcol(C.BORDER_B), 1.0) if self.hasFocus() else Qt.PenStyle.NoPen)
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 12, 12)
        icon_col = qcol(C.TEXT if (selected or hot) else C.TEXT_MED)
        text_col = qcol(C.TEXT if (selected or hot) else C.TEXT_MED)
        collapsed = self.width() <= 92
        ix = (self.width() - 18) / 2.0 if collapsed else 12.0
        paint_icon(p, self.icon_kind, QRectF(ix, (self.height() - 18) / 2.0, 18, 18), icon_col)
        if not collapsed:
            p.setFont(self.font())
            p.setPen(text_col)
            p.drawText(self.rect().adjusted(40, 0, -8, 0),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       p.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight,
                                                  max(10, self.width() - 48)))
        p.end()


class _FluidHandle(QSplitterHandle):
    """Subtle rounded pill resize handle: invisible at rest, crisp on hover/drag."""

    def __init__(self, orientation, parent):
        super().__init__(orientation, parent)
        self._hot = False
        self._drag = False
        self.setMouseTracking(True)
        self.setCursor(
            Qt.CursorShape.SplitHCursor
            if orientation == Qt.Orientation.Horizontal
            else Qt.CursorShape.SplitVCursor
        )

    def enterEvent(self, ev) -> None:
        self._hot = True
        self.update()
        super().enterEvent(ev)

    def leaveEvent(self, ev) -> None:
        self._hot = False
        self.update()
        super().leaveEvent(ev)

    def mousePressEvent(self, ev) -> None:
        self._drag = True
        self.update()
        super().mousePressEvent(ev)

    def mouseReleaseEvent(self, ev) -> None:
        self._drag = False
        self.update()
        super().mouseReleaseEvent(ev)

    def paintEvent(self, _ev) -> None:
        if not (self._hot or self._drag):
            return
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(qcol(C.PRI if self._drag else C.BORDER_A)))
        W, H = self.width(), self.height()
        if self.orientation() == Qt.Orientation.Horizontal:
            pw, ph = 3.5, min(56.0, max(28.0, H * 0.14))
            p.drawRoundedRect(QRectF((W - pw) / 2.0, (H - ph) / 2.0, pw, ph), pw / 2.0, pw / 2.0)
        else:
            pw, ph = min(56.0, max(28.0, W * 0.14)), 3.5
            p.drawRoundedRect(QRectF((W - pw) / 2.0, (H - ph) / 2.0, pw, ph), ph / 2.0, ph / 2.0)
        p.end()


class FluidSplitter(QSplitter):
    """Live-resizing horizontal/vertical splitter with floating matte pill handles."""

    def __init__(self, orientation=Qt.Orientation.Horizontal, handle_width: int = 12, parent=None):
        super().__init__(orientation, parent)
        self.setChildrenCollapsible(False)
        self.setOpaqueResize(True)
        self.setHandleWidth(handle_width)
        self.setStyleSheet("QSplitter { background: transparent; } QSplitter::handle { background: transparent; }")

    def createHandle(self) -> QSplitterHandle:
        return _FluidHandle(self.orientation(), self)


class Sidebar(QWidget):
    """Collapsible ChatGPT Desktop–style navigation sidebar.

    Preserves the exact `self.buttons` key set expected by existing shell tests:
    toggle, new, chat, history, tasks, memory, plugins, diagnostics, systems,
    windows, network, status, activity, recent, appearance, setup.
    """
    destination = pyqtSignal(str)

    def __init__(self, brand: str, user_name: str = "", engine_label: str = ""):
        super().__init__()
        self.setObjectName("Sidebar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(
            f"#Sidebar {{ background: {C.PANEL}; border: 1px solid {C.BORDER};"
            " border-radius: 22px; }"
        )
        self._expanded_width = 248
        self.setMinimumWidth(184)
        self.setMaximumWidth(420)
        self.resize(248, 680)
        self.collapsed = False
        self.buttons: dict[str, RailItem] = {}
        self.labels: list[QLabel] = []
        self._user_name = str(user_name or "").strip()
        self._engine_label = str(engine_label or "Gemini Live").strip()

        self.layout_box = QVBoxLayout(self)
        self.layout_box.setContentsMargins(12, 14, 12, 14)
        self.layout_box.setSpacing(3)

        # Header: brand mark (`toggle` key retained for compatibility) + collapse button
        hdr_row = QHBoxLayout()
        hdr_row.setContentsMargins(0, 0, 0, 0)
        hdr_row.setSpacing(4)
        self.brand = RailItem("toggle", brand, "brand")
        self.brand.setCheckable(False)
        self.brand.setToolTip(f"{brand}  •  Toggle sidebar (Ctrl+B)")
        self.brand.setFont(px_font(15, QFont.Weight.DemiBold))
        self.brand.clicked.connect(lambda: self.destination.emit("toggle"))
        self.buttons["toggle"] = self.brand
        hdr_row.addWidget(self.brand, 1)

        self._collapse_btn = QPushButton()
        self._collapse_btn.setFixedSize(34, 34)
        self._collapse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._collapse_btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._collapse_btn.setToolTip("Collapse sidebar  •  Ctrl+B")
        self._collapse_btn.setAccessibleName("Collapse sidebar")
        self._collapse_btn.setStyleSheet("QPushButton { background: transparent; border: none; }")
        self._collapse_btn.clicked.connect(lambda: self.destination.emit("toggle"))
        self._collapse_btn.paintEvent = self._paint_collapse_btn
        hdr_row.addWidget(self._collapse_btn, 0)
        self.layout_box.addLayout(hdr_row)
        self.layout_box.addSpacing(8)

        # Primary action: New conversation
        new_btn = self._item("new", "New conversation", "plus", False)
        new_btn.setToolTip("New conversation  •  Ctrl+N")
        self.layout_box.addSpacing(4)

        self._section("Workspace")
        for page, title, icon in (
            ("chat", "Assistant", "chat"),
            ("history", "Conversations", "history"),
            ("tasks", "Tasks", "tasks"),
            ("memory", "Memory", "chip"),
            ("plugins", "Integrations", "plug"),
        ):
            self._item(page, title, icon)

        self.diagnostics = self._item("diagnostics", "Diagnostics", "systems", False)
        self.diagnostic_group = QWidget()
        self.diagnostic_group.setStyleSheet("background: transparent;")
        root = self.layout_box
        root.addWidget(self.diagnostic_group)
        self.layout_box = QVBoxLayout(self.diagnostic_group)
        self.layout_box.setContentsMargins(10, 2, 0, 2)
        self.layout_box.setSpacing(2)
        for page, title in (
            ("systems", "System"),
            ("windows", "Windows"),
            ("network", "Network"),
            ("status", "Status"),
            ("activity", "Activity log"),
        ):
            self._item(page, title, "terminal" if page == "activity" else page)
        self.layout_box = root
        self.diagnostic_group.hide()

        self._recent_lbl = QLabel("Recent")
        self._recent_lbl.setFont(px_font(12, QFont.Weight.Medium))
        self._recent_lbl.setStyleSheet(f"color: {C.MUTED}; padding: 12px 12px 2px;")
        self._recent_lbl.hide()
        self.labels.append(self._recent_lbl)
        self.layout_box.addWidget(self._recent_lbl)

        self.recent = self._item("recent", "Last conversation", "history", False)
        self.recent.hide()

        self.layout_box.addStretch(1)

        # Subtle footer divider
        self._divider = QFrame()
        self._divider.setFixedHeight(1)
        self._divider.setStyleSheet(f"background: {C.BORDER}; border: none;")
        self.layout_box.addWidget(self._divider)
        self.layout_box.addSpacing(4)

        self._item("appearance", "Appearance", "look", False)
        self._item("setup", "Settings", "gear", False)

        # Dynamic profile / engine status row (never hardcodes a user's name)
        self._profile = QFrame()
        self._profile.setObjectName("SidebarProfile")
        self._profile.setStyleSheet("background: transparent; border: none;")
        self._profile.setFixedHeight(44)
        pl = QHBoxLayout(self._profile)
        pl.setContentsMargins(8, 4, 8, 2)
        pl.setSpacing(10)
        self._avatar_dot = QLabel()
        self._avatar_dot.setFixedSize(26, 26)
        self._avatar_dot.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._avatar_dot.setFont(px_font(12, QFont.Weight.DemiBold))
        self._avatar_dot.setStyleSheet(
            f"background: {C.CARD_BG}; color: {C.PRI}; border: 1px solid {C.BORDER};"
            " border-radius: 13px;"
        )
        pl.addWidget(self._avatar_dot, 0)
        self._profile_meta = QWidget()
        self._profile_meta.setStyleSheet("background: transparent;")
        pml = QVBoxLayout(self._profile_meta)
        pml.setContentsMargins(0, 0, 0, 0)
        pml.setSpacing(0)
        self._profile_name = QLabel()
        self._profile_name.setFont(px_font(13, QFont.Weight.Medium))
        self._profile_name.setStyleSheet(f"color: {C.TEXT}; background: transparent;")
        self._profile_sub = QLabel()
        self._profile_sub.setFont(px_font(11))
        self._profile_sub.setStyleSheet(f"color: {C.MUTED}; background: transparent;")
        pml.addWidget(self._profile_name)
        pml.addWidget(self._profile_sub)
        pl.addWidget(self._profile_meta, 1)
        self.layout_box.addWidget(self._profile)
        self.set_profile(self._user_name, self._engine_label)

        self.anim = QVariantAnimation(self)
        self.anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.anim.valueChanged.connect(self._apply_anim_width)
        self.anim.finished.connect(self._finish_fold)

    def _apply_anim_width(self, width) -> None:
        w = int(width)
        self.setMinimumWidth(w)
        self.setMaximumWidth(w)

    def _finish_fold(self) -> None:
        if self.collapsed:
            self.setMinimumWidth(68)
            self.setMaximumWidth(68)
        else:
            self.setMinimumWidth(184)
            self.setMaximumWidth(420)

    def set_expanded_width(self, width: int) -> None:
        w = max(184, min(420, int(width)))
        self._expanded_width = w
        if not self.collapsed:
            self.setMinimumWidth(184)
            self.setMaximumWidth(420)
            self.resize(w, self.height())

    def _paint_collapse_btn(self, _event) -> None:
        b = self._collapse_btn
        p = QPainter(b)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if b.underMouse() or b.hasFocus():
            p.setBrush(QBrush(qcol(C.HOVER)))
            p.setPen(QPen(qcol(C.PRI), 1.3) if b.hasFocus() else Qt.PenStyle.NoPen)
            p.drawRoundedRect(QRectF(b.rect()).adjusted(1, 1, -1, -1), 12, 12)
        paint_icon(p, "sidebar", QRectF(8, 8, 18, 18),
                   qcol(C.TEXT if b.underMouse() else C.TEXT_MED))
        p.end()

    def set_profile(self, user_name: str, engine_label: str = "") -> None:
        self._user_name = str(user_name or "").strip()
        if engine_label:
            self._engine_label = str(engine_label).strip()
        shown = self._user_name or "Workspace"
        self._avatar_dot.setText(shown[0].upper())
        self._profile_name.setText(shown)
        self._profile_sub.setText(self._engine_label)
        self._profile.setToolTip(f"{shown}  •  {self._engine_label}")

    def _section(self, title: str) -> None:
        label = QLabel(title)
        label.setFont(px_font(12, QFont.Weight.Medium))
        label.setStyleSheet(f"color: {C.MUTED}; padding: 10px 12px 2px;")
        self.labels.append(label)
        self.layout_box.addWidget(label)

    def _item(self, page: str, title: str, icon: str, selectable: bool = True) -> RailItem:
        item = RailItem(page, title, icon)
        item.setCheckable(selectable)
        item.clicked.connect(lambda _, key=page: self.destination.emit(key))
        self.layout_box.addWidget(item)
        self.buttons[page] = item
        return item

    def set_selected(self, page: str) -> None:
        for key, button in self.buttons.items():
            button.setChecked(page == key)

    def fold(self, collapsed: bool, animate: bool = True) -> None:
        was_collapsed = self.collapsed
        self.collapsed = bool(collapsed)
        if self.collapsed and not was_collapsed and self.width() >= 184:
            self._expanded_width = max(184, min(420, self.width()))
        if self.collapsed:
            self.diagnostic_group.hide()
        for label in self.labels:
            if label is self._recent_lbl:
                label.setVisible((not self.collapsed) and self.recent.isVisible())
            else:
                label.setVisible(not self.collapsed)
        self._collapse_btn.setVisible(not self.collapsed)
        self._profile_meta.setVisible(not self.collapsed)
        width = 68 if self.collapsed else self._expanded_width
        if not animate_variant(self.anim, self.width(), width, DUR_SIDEBAR,
                               QEasingCurve.Type.OutCubic, animate=animate):
            self._finish_fold()
            if self.collapsed:
                self.setFixedWidth(68)
            else:
                parent = self.parentWidget()
                if isinstance(parent, QSplitter):
                    idx = parent.indexOf(self)
                    if idx >= 0:
                        sizes = parent.sizes()
                        total = sum(sizes)
                        sizes[idx] = width
                        if idx + 1 < len(sizes):
                            sizes[idx + 1] = max(240, total - sum(s for i, s in enumerate(sizes) if i != idx + 1))
                        parent.setSizes(sizes)


class ModernPanel(QFrame):
    """Minimal rounded card panel for briefings, task timelines, reviews, and quizzes."""

    HEADER = 40

    def __init__(self, title: str = "", code: str = "", parent=None, pad: int = 16):
        super().__init__(parent)
        self._title = str(title or "")
        self._code = str(code or "")
        self.setObjectName("ModernPanel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setStyleSheet("ModernPanel { background: transparent; border: none; }")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(pad, 12, pad, 14)
        outer.setSpacing(8)

        hdr = QHBoxLayout()
        hdr.setContentsMargins(0, 0, 0, 0)
        hdr.setSpacing(8)
        self._title_w = QLabel(self._pretty_title(self._title))
        self._title_w.setFont(px_font(14, QFont.Weight.DemiBold))
        self._title_w.setStyleSheet(f"color: {C.TEXT}; background: transparent; border: none;")
        hdr.addWidget(self._title_w, 1)

        self._code_w = QLabel(self._code)
        self._code_w.setFont(px_font(12, mono=True))
        self._code_w.setStyleSheet(f"color: {C.MUTED}; background: transparent; border: none;")
        self._code_w.setVisible(bool(self._code))
        hdr.addWidget(self._code_w)

        self._hdr_row = hdr
        outer.addLayout(hdr)

        self._rule = QFrame()
        self._rule.setFixedHeight(1)
        self._rule.setStyleSheet(f"background: {C.BORDER}; border: none;")
        outer.addWidget(self._rule)

        self.body = QVBoxLayout()
        self.body.setContentsMargins(0, 2, 0, 0)
        self.body.setSpacing(6)
        outer.addLayout(self.body, 1)

        self._footer = QHBoxLayout()
        self._footer.setContentsMargins(0, 4, 0, 0)
        self._footer.setSpacing(8)
        outer.addLayout(self._footer)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(0.5, 0.5, max(0.0, self.width() - 1.0), max(0.0, self.height() - 1.0))
        p.setBrush(QBrush(qcol(C.PANEL)))
        p.setPen(QPen(qcol(C.BORDER), 1.0))
        p.drawRoundedRect(rect, 22.0, 22.0)
        p.end()

    @staticmethod
    def _pretty_title(raw: str) -> str:
        s = str(raw or "").strip()
        if not s:
            return ""
        # Keep dynamic suffix untouched after " — " (preserves user-language casing).
        head, dash, rest = s.partition(" — ")
        if head.isupper() and len(head) > 4:
            head = head.capitalize()
        return head + dash + rest

    def set_title(self, text: str) -> None:
        self._title = str(text or "")
        self._title_w.setText(self._pretty_title(self._title))

    def set_code(self, text: str) -> None:
        self._code = str(text or "")
        self._code_w.setText(self._code)
        self._code_w.setVisible(bool(self._code))

    def add_header_widget(self, w: QWidget) -> None:
        self._hdr_row.addWidget(w)

    def set_actions(self, buttons: list[QWidget]) -> None:
        while self._footer.count():
            item = self._footer.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        if not buttons:
            return
        for b in buttons:
            self._footer.addWidget(b)
        self._footer.addStretch(1)

    def start_reveal(self, _delay_ms: int = 0) -> None:
        pass


class _DockCircleButton(QPushButton):
    def __init__(self, icon: str, tooltip: str, size: int = 40, parent=None):
        super().__init__(parent)
        self._icon = icon
        self._tone = "TEXT"
        self._filled = False
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setToolTip(tooltip)
        self.setAccessibleName(tooltip)
        self.setStyleSheet("QPushButton { background: transparent; border: none; }")

    def set_appearance(self, icon: str | None = None, tone: str = "TEXT",
                       filled: bool = False, tooltip: str | None = None) -> None:
        if icon is not None:
            self._icon = icon
        self._tone = tone
        self._filled = bool(filled)
        if tooltip is not None:
            self.setToolTip(tooltip)
            self.setAccessibleName(tooltip)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        hot = self.underMouse() or self.isDown()
        col = qcol(getattr(C, self._tone, C.TEXT))
        rect = QRectF(1.0, 1.0, W - 2.0, H - 2.0)
        if self._filled:
            p.setBrush(QBrush(qcol(C.RED if self._tone == "RED" else (C.ACC if hot else C.PRI))))
            p.setPen(QPen(qcol(C.TEXT), 1.4) if self.hasFocus() else Qt.PenStyle.NoPen)
            p.drawEllipse(rect)
            fg = qcol(C.BG)
        else:
            p.setBrush(QBrush(qcol(C.HOVER if hot else C.CARD_BG)))
            p.setPen(QPen(qcol(C.PRI if self.hasFocus() else (C.BORDER_A if hot else C.BORDER)),
                          1.3 if self.hasFocus() else 1.0))
            p.drawEllipse(rect)
            fg = col
        paint_icon(p, self._icon, QRectF((W - 18) / 2.0, (H - 18) / 2.0, 18, 18), fg)
        p.end()


class VoiceControlDock(QFrame):
    """Compact floating pill dock for immersive Voice mode and Floating assistant."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("VoiceControlDock")
        self.setStyleSheet("QFrame#VoiceControlDock { background: transparent; border: none; }")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(8)

        self.mute_btn = _DockCircleButton("mic", "Mute or unmute microphone  [F4]")
        self.interrupt_btn = _DockCircleButton("stop", "Stop speaking  [Esc]")
        self.camera_btn = _DockCircleButton("camera", "Toggle camera preview")
        self.screen_btn = _DockCircleButton("screen", "Ask about my screen")
        self.chat_btn = _DockCircleButton("chat", "Return to text conversation")
        self.end_btn = _DockCircleButton("close", "Exit voice mode")
        self.end_btn.set_appearance("close", "RED", filled=False, tooltip="Exit voice mode")

        for b in (self.mute_btn, self.interrupt_btn, self.camera_btn,
                  self.screen_btn, self.chat_btn, self.end_btn):
            lay.addWidget(b)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0.5, 0.5, max(0.0, self.width() - 1.0), max(0.0, self.height() - 1.0))
        rad = min(rect.width(), rect.height()) / 2.0
        p.setBrush(QBrush(qcol(C.PANEL2)))
        p.setPen(QPen(qcol(C.BORDER_A), 1.0))
        p.drawRoundedRect(rect, rad, rad)
        p.end()

    def set_compact(self, compact: bool) -> None:
        self.screen_btn.setVisible(not compact)
        self.chat_btn.setVisible(not compact)

    def sync_state(self, muted: bool, busy: bool) -> None:
        if muted:
            self.mute_btn.set_appearance("mic_off", "RED", filled=True,
                                         tooltip="Unmute microphone  [F4]")
        else:
            self.mute_btn.set_appearance("mic", "GREEN", filled=False,
                                         tooltip="Mute microphone  [F4]")
        self.interrupt_btn.setVisible(bool(busy))


class CommandPalette(QDialog):
    """Raycast-style searchable command palette (Ctrl+K)."""

    def __init__(self, items: list[tuple[str, str, str, object]], parent=None):
        """`items`: list of `(label, subtitle, icon_kind, callback)`."""
        super().__init__(parent)
        self._items = items
        self._chosen = None
        self.setWindowTitle("Command Palette")
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setModal(True)
        self.resize(540, 380)
        self.setStyleSheet(
            f"QDialog {{ background: {C.PANEL2}; border: 1px solid {C.BORDER_A};"
            " border-radius: 22px; }"
        )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(8)

        search_row = QHBoxLayout()
        search_row.setContentsMargins(6, 2, 6, 2)
        search_row.setSpacing(8)
        self._search = QLineEdit()
        self._search.setPlaceholderText("Search destinations and actions...")
        self._search.setFont(px_font(15))
        self._search.setFixedHeight(38)
        self._search.setStyleSheet(input_css(10))
        self._search.textChanged.connect(self._filter)
        self._search.installEventFilter(self)
        search_row.addWidget(self._search, 1)
        lay.addLayout(search_row)

        self._list = QListWidget()
        self._list.setFont(px_font(14))
        self._list.setFrameShape(QFrame.Shape.NoFrame)
        self._list.setStyleSheet(
            f"QListWidget {{ background: transparent; color: {C.TEXT}; border: none; outline: 0; }}"
            f"QListWidget::item {{ padding: 9px 12px; border-radius: 12px; }}"
            f"QListWidget::item:hover {{ background: {C.HOVER}; }}"
            f"QListWidget::item:selected {{ background: {C.SELECTED}; color: {C.TEXT}; }}"
            + scroll_css()
        )
        self._list.itemActivated.connect(self._run_selected)
        lay.addWidget(self._list, 1)

        hint = QLabel("Enter to run  •  Esc to close")
        hint.setFont(px_font(12))
        hint.setAlignment(Qt.AlignmentFlag.AlignRight)
        hint.setStyleSheet(f"color: {C.MUTED}; background: transparent;")
        lay.addWidget(hint)

        self._filter("")
        self._search.setFocus()

    def _filter(self, query: str) -> None:
        q = (query or "").strip().lower()
        self._list.clear()
        for label, subtitle, _icon, callback in self._items:
            hay = f"{label} {subtitle}".lower()
            if q and q not in hay:
                continue
            text = f"{label}    {subtitle}" if subtitle else label
            it = QListWidgetItem(text)
            it.setData(Qt.ItemDataRole.UserRole, callback)
            self._list.addItem(it)
        if self._list.count() > 0:
            self._list.setCurrentRow(0)

    def eventFilter(self, obj, event):
        from PyQt6.QtCore import QEvent
        if obj is self._search and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key == Qt.Key.Key_Down:
                row = min(self._list.count() - 1, self._list.currentRow() + 1)
                self._list.setCurrentRow(max(0, row))
                return True
            if key == Qt.Key.Key_Up:
                row = max(0, self._list.currentRow() - 1)
                self._list.setCurrentRow(row)
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self._run_selected()
                return True
        return super().eventFilter(obj, event)

    def _run_selected(self, *_a) -> None:
        it = self._list.currentItem()
        if it is not None:
            self._chosen = it.data(Qt.ItemDataRole.UserRole)
            self.accept()
        else:
            self.reject()

    def run(self) -> None:
        if self.exec() == QDialog.DialogCode.Accepted and callable(self._chosen):
            self._chosen()


def _settings_card(title: str = "", desc: str = "") -> tuple[QFrame, QVBoxLayout]:
    card = QFrame()
    card.setObjectName("SettingsCard")
    card.setStyleSheet(
        f"#SettingsCard {{ background: {C.PANEL}; border: 1px solid {C.BORDER};"
        " border-radius: 18px; }"
    )
    lay = QVBoxLayout(card)
    lay.setContentsMargins(16, 14, 16, 14)
    lay.setSpacing(10)
    if title:
        tl = QLabel(title)
        tl.setFont(px_font(14, QFont.Weight.DemiBold))
        tl.setStyleSheet(f"color: {C.TEXT}; background: transparent; border: none;")
        lay.addWidget(tl)
    if desc:
        dl = QLabel(desc)
        dl.setWordWrap(True)
        dl.setFont(px_font(12))
        dl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent; border: none;")
        lay.addWidget(dl)
    return card, lay


def _seg_row(options: list[tuple[str, str]], current: str, on_pick) -> QWidget:
    box = QWidget()
    box.setStyleSheet("background: transparent;")
    row = QHBoxLayout(box)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(6)
    btns: dict[str, QPushButton] = {}

    def refresh(val: str):
        for k, b in btns.items():
            on = k == val
            b.setChecked(on)
            b.setStyleSheet(
                f"QPushButton {{ background: {C.SELECTED if on else C.PANEL2};"
                f" color: {C.TEXT if on else C.TEXT_MED};"
                f" border: 1px solid {C.PRI if on else C.BORDER};"
                " border-radius: 12px; padding: 6px 12px; }}"
                f"QPushButton:hover {{ background: {C.HOVER}; color: {C.TEXT}; }}"
            )

    for value, label in options:
        b = QPushButton(label)
        b.setCheckable(True)
        b.setFont(px_font(13, QFont.Weight.Medium))
        b.setMinimumHeight(34)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.clicked.connect(lambda _=False, v=value: (refresh(v), on_pick(v)))
        btns[value] = b
        row.addWidget(b, 1)
    refresh(current)
    return box


class SettingsDialog(QDialog):
    """macOS System Settings–style dialog with live inline controls backed by config_manager."""

    def __init__(self, window):
        super().__init__(window)
        self._win = window
        self.setWindowTitle("Settings")
        self.resize(840, 620)
        self.setMinimumSize(680, 480)
        self.setStyleSheet(f"QDialog {{ background: {C.BG}; }}")

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Left navigation rail
        nav_wrap = QFrame()
        nav_wrap.setFixedWidth(216)
        nav_wrap.setStyleSheet(
            f"QFrame {{ background: {C.PANEL}; border-right: 1px solid {C.BORDER}; }}"
        )
        nl = QVBoxLayout(nav_wrap)
        nl.setContentsMargins(12, 18, 12, 18)
        nl.setSpacing(4)
        hdr = QLabel("Settings")
        hdr.setFont(px_font(17, QFont.Weight.DemiBold))
        hdr.setStyleSheet(f"color: {C.TEXT}; background: transparent; border: none;"
                          " padding: 0 10px 10px;")
        nl.addWidget(hdr)

        self._nav_btns: list[RailItem] = []
        self._stack = QStackedWidget()
        self._stack.setStyleSheet(f"QStackedWidget {{ background: {C.BG}; }}")

        pages = [
            ("General", "sliders", self._build_general),
            ("Classroom", "board", self._build_classroom),
            ("Appearance", "look", self._build_appearance),
            ("Voice & Audio", "sound", self._build_voice),
            ("AI Providers", "network", self._build_providers),
            ("Memory", "chip", self._build_memory),
            ("Integrations", "plug", self._build_integrations),
            ("Privacy", "shield", self._build_privacy),
            ("Advanced", "terminal", self._build_advanced),
        ]
        for idx, (label, icon, builder) in enumerate(pages):
            btn = RailItem(label.lower(), label, icon)
            btn.clicked.connect(lambda _=False, i=idx: self._select(i))
            nl.addWidget(btn)
            self._nav_btns.append(btn)
            sc = QScrollArea()
            sc.setWidgetResizable(True)
            sc.setFrameShape(QFrame.Shape.NoFrame)
            sc.setStyleSheet("QScrollArea { background: transparent; border: none; }"
                             + scroll_css())
            page = QWidget()
            page.setStyleSheet(f"background: {C.BG};")
            pl = QVBoxLayout(page)
            pl.setContentsMargins(28, 24, 28, 24)
            pl.setSpacing(14)
            title_lbl = QLabel(label)
            title_lbl.setFont(px_font(22, QFont.Weight.DemiBold))
            title_lbl.setStyleSheet(f"color: {C.TEXT}; background: transparent;")
            pl.addWidget(title_lbl)
            builder(pl)
            pl.addStretch(1)
            sc.setWidget(page)
            self._stack.addWidget(sc)

        nl.addStretch(1)
        close_btn = action("Done", self.accept, kind="solid", height=34)
        nl.addWidget(close_btn)

        root.addWidget(nav_wrap)
        root.addWidget(self._stack, 1)
        self._select(0)

    def _select(self, idx: int) -> None:
        self._stack.setCurrentIndex(idx)
        for i, b in enumerate(self._nav_btns):
            b.setChecked(i == idx)

    def _open_overlay(self, callback) -> None:
        self.accept()
        callback()

    def _check_style(self) -> str:
        return (
            f"QCheckBox {{ color: {C.TEXT}; spacing: 10px; background: transparent; }}"
            f"QCheckBox::indicator {{ width: 18px; height: 18px; border-radius: 6px;"
            f" border: 1px solid {C.BORDER_A}; background: {C.PANEL2}; }}"
            f"QCheckBox::indicator:checked {{ background: {C.PRI}; border-color: {C.PRI}; }}"
        )

    def _build_general(self, lay: QVBoxLayout) -> None:
        cfg = _read_full_config()
        card, cl = _settings_card("Identity", "Customize how your assistant names itself and greets you.")
        name_lbl = QLabel("Assistant name")
        name_lbl.setFont(px_font(12))
        name_lbl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent; border: none;")
        name_in = QLineEdit(str(cfg.get("assistant_name") or self._win._assistant_name))
        name_in.setFont(px_font(14))
        name_in.setStyleSheet(input_css(8))
        user_lbl = QLabel("Your name (optional)")
        user_lbl.setFont(px_font(12))
        user_lbl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent; border: none;")
        user_in = QLineEdit(str(cfg.get("user_name") or ""))
        user_in.setPlaceholderText("Used for local-time greetings")
        user_in.setFont(px_font(14))
        user_in.setStyleSheet(input_css(8))
        save_btn = action(
            "Save identity",
            lambda: self._win._apply_name_update(name_in.text(), user_in.text()),
            kind="primary",
            height=34,
        )
        cl.addWidget(name_lbl)
        cl.addWidget(name_in)
        cl.addWidget(user_lbl)
        cl.addWidget(user_in)
        cl.addWidget(save_btn, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(card)

        card2, cl2 = _settings_card("Startup & workspace")
        try:
            from memory.config_manager import get_brief_enabled
            brief_on = get_brief_enabled()
        except Exception:
            brief_on = True
        brief_cb = QCheckBox("Morning briefing on startup")
        brief_cb.setFont(px_font(14))
        brief_cb.setStyleSheet(self._check_style())
        brief_cb.setChecked(brief_on)
        brief_cb.toggled.connect(lambda _=False: self._win._toggle_brief())
        cl2.addWidget(brief_cb)

        auto_cb = QCheckBox("Launch automatically at sign-in")
        auto_cb.setFont(px_font(14))
        auto_cb.setStyleSheet(self._check_style())
        auto_cb.setChecked(self._win._check_autostart())
        auto_cb.toggled.connect(lambda _=False: self._win._toggle_autostart())
        cl2.addWidget(auto_cb)

        shortcut_btn = action("Create desktop shortcut", self._win._create_desktop_shortcut, height=34)
        cl2.addWidget(shortcut_btn, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(card2)

    def _build_classroom(self, lay: QVBoxLayout) -> None:
        from memory.config_manager import (
            get_classroom_intro_on_start,
            get_edge_rail_side,
            get_setting,
            get_touch_board_mode,
            save_classroom_intro_on_start,
            save_edge_rail_side,
            save_setting,
            save_touch_board_mode,
        )
        from core.ambient_stage import get_ambient
        from core.telegram_n8n import get_bot_token

        board = getattr(self._win, "_board", None)

        # Card 1: Touch Smart Board (IFP) ergonomics
        tcard, tl = _settings_card(
            "Touch smart board (IFP)",
            "Optimize controls and the chest-height Edge Rail for classroom panels.",
        )
        tcard.layout().setContentsMargins(16, 11, 16, 11)
        tcard.layout().setSpacing(7)
        touch_cb = QCheckBox("Touch IFP Mode (large controls and palm rejection)")
        touch_cb.setFont(px_font(14))
        touch_cb.setMinimumHeight(32)
        touch_cb.setStyleSheet(self._check_style())
        touch_cb.setChecked(get_touch_board_mode())

        def _on_touch_toggle(on: bool) -> None:
            flag = bool(on)
            save_touch_board_mode(flag)
            if board is not None and hasattr(board, "set_touch_mode"):
                board.set_touch_mode(flag, persist=False)

        touch_cb.toggled.connect(_on_touch_toggle)
        tl.addWidget(touch_cb)

        side_lbl = QLabel("Floating Edge Rail side")
        side_lbl.setFont(px_font(12))
        side_lbl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent; border: none;")
        tl.addWidget(side_lbl)

        def _on_side_pick(val: str) -> None:
            side = "left" if str(val).lower() == "left" else "right"
            save_edge_rail_side(side)
            if board is not None and hasattr(board, "_edge_rail_side"):
                board._edge_rail_side = side
                if hasattr(board, "_position_edge_rail"):
                    board._position_edge_rail()

        tl.addWidget(_seg_row(
            [("left", "Left edge"), ("right", "Right edge")],
            get_edge_rail_side(),
            _on_side_pick,
        ))
        lay.addWidget(tcard)

        # Card 2: Co-teacher startup & ambient listening
        ccard, cl = _settings_card(
            "Co-teacher behaviour",
            "Day-1 classroom intro and private deliberate-mistake protection.",
        )
        ccard.layout().setContentsMargins(16, 11, 16, 11)
        ccard.layout().setSpacing(6)
        intro_cb = QCheckBox("Day-1 classroom introduction on startup")
        intro_cb.setFont(px_font(14))
        intro_cb.setMinimumHeight(32)
        intro_cb.setStyleSheet(self._check_style())
        intro_cb.setChecked(get_classroom_intro_on_start())
        intro_cb.toggled.connect(lambda on: save_classroom_intro_on_start(bool(on)))
        cl.addWidget(intro_cb)

        amb = get_ambient()
        amb_cb = QCheckBox("Ambient Visual Stage Partner (hold possible mistakes privately)")
        amb_cb.setFont(px_font(14))
        amb_cb.setMinimumHeight(32)
        amb_cb.setStyleSheet(self._check_style())
        amb_cb.setChecked(amb.is_enabled())

        def _on_ambient_toggle(on: bool) -> None:
            amb.set_enabled(bool(on))
            if board is not None and hasattr(board, "update_ambient_badge"):
                board.update_ambient_badge(amb.snapshot())

        amb_cb.toggled.connect(_on_ambient_toggle)
        cl.addWidget(amb_cb)
        lay.addWidget(ccard)

        # Card 3: Telegram class chat distribution
        tgcard, tgl = _settings_card(
            "Telegram class delivery",
            "Chat ID for exact-board PDFs and Exit Quiz polls (bot token stays hidden).",
        )
        tgcard.layout().setContentsMargins(16, 11, 16, 11)
        tgcard.layout().setSpacing(7)
        chat_lbl = QLabel("Telegram class chat ID")
        chat_lbl.setFont(px_font(12))
        chat_lbl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent; border: none;")
        chat_in = QLineEdit(str(get_setting("telegram_chat_id", "") or ""))
        chat_in.setPlaceholderText("e.g. -1001234567890")
        chat_in.setFont(px_font(14))
        chat_in.setMinimumHeight(36)
        chat_in.setStyleSheet(input_css(8))

        tg_status = QLabel()
        tg_status.setFont(px_font(12))
        has_token = bool(get_bot_token())
        tg_status.setText(
            "Bot token: Configured (ready for PDFs & quiz polls)"
            if has_token
            else "Bot token: Not set (add telegram_bot_token in config/api_keys.json for polls & direct PDFs)"
        )
        tg_status.setWordWrap(True)
        tg_status.setStyleSheet(
            f"color: {C.GREEN if has_token else C.TEXT_MED}; background: transparent; border: none;"
        )

        save_status = QLabel("")
        save_status.setFont(px_font(12))
        save_status.setStyleSheet(f"color: {C.PRI}; background: transparent; border: none;")

        def _save_chat_id() -> None:
            val = chat_in.text().strip()
            save_setting("telegram_chat_id", val)
            save_status.setText("Saved class chat ID." if val else "Cleared class chat ID.")

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        btn_row.addWidget(action("Save class chat ID", _save_chat_id, kind="primary", height=36))
        btn_row.addWidget(save_status)
        btn_row.addStretch(1)

        tgl.addWidget(chat_lbl)
        tgl.addWidget(chat_in)
        tgl.addWidget(tg_status)
        tgl.addLayout(btn_row)
        lay.addWidget(tgcard)

    def _build_appearance(self, lay: QVBoxLayout) -> None:
        from gui.look import LOOK
        cfg = _read_full_config()

        tcard, tl = _settings_card("Theme", "Choose dark, light, or follow your operating system.")
        tl.addWidget(_seg_row(
            [("dark", "Dark"), ("light", "Light"), ("system", "System")],
            LOOK.get("appearance", "dark"),
            lambda v: (LOOK.set("appearance", v), self.setStyleSheet(f"QDialog {{ background: {C.BG}; }}")),
        ))
        lay.addWidget(tcard)

        acard, al = _settings_card("Accent colour", "Retints primary controls and the holographic avatar.")
        sw_row = QHBoxLayout()
        sw_row.setSpacing(8)
        cur_accent = str(cfg.get("ui_color") or DEFAULT_UI_COLOR).lower()
        for name, hx in ACCENTS:
            b = QPushButton()
            b.setFixedSize(28, 28)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setToolTip(name.title())
            b.setStyleSheet(
                f"QPushButton {{ background: {hx}; border-radius: 14px;"
                f" border: 2px solid {C.TEXT if hx.lower() == cur_accent else C.BORDER}; }}"
            )
            b.clicked.connect(lambda _=False, h=hx: self._win._set_accent(h))
            sw_row.addWidget(b)
        sw_row.addStretch(1)
        sw_row.addWidget(action("Custom colour wheel...",
                                lambda: self._open_overlay(self._win._open_customize), height=32))
        al.addLayout(sw_row)
        lay.addWidget(acard)

        hcard, hl = _settings_card("Centrepiece & motion", "Interchange instantly between the animated Avatar, Living Orb, or classic styles.")
        hl.addWidget(_seg_row(
            [("face", "Avatar"), ("orb", "Living orb"), ("core", "Reactor core"), ("deck", "Deck core")],
            self._win.hud.hud_style,
            self._win._set_hud_style,
        ))
        hl.addWidget(_seg_row(
            [("full", "Full motion"), ("calm", "Calm"), ("off", "Reduced motion")],
            LOOK.get("motion", "full"),
            lambda v: LOOK.set("motion", v),
        ))
        lay.addWidget(hcard)

    def _build_voice(self, lay: QVBoxLayout) -> None:
        from memory.config_manager import (
            AVAILABLE_VOICES, get_push_to_talk_enabled, get_voice,
        )
        vcard, vl = _settings_card("Assistant voice", "Changing the voice reconnects the active Live session.")
        vl.addWidget(_seg_row(
            [(v, v) for v in AVAILABLE_VOICES],
            get_voice(),
            lambda v: self._win._apply_name_update(self._win._assistant_name, self._win._user_name, "", v),
        ))
        lay.addWidget(vcard)

        acard, al = _settings_card("Microphone & wake behaviour")
        ptt_cb = QCheckBox("Push-to-talk mode")
        ptt_cb.setFont(px_font(14))
        ptt_cb.setStyleSheet(self._check_style())
        ptt_cb.setChecked(get_push_to_talk_enabled())
        ptt_cb.toggled.connect(lambda _=False: self._win._toggle_ptt())
        al.addWidget(ptt_cb)

        st = self._win._wake_state()
        wake_text = "Wake word active" if st["enabled"] else ("Wake word ready (off)" if st["ready"] else "Wake word not downloaded")
        wlbl = QLabel(wake_text)
        wlbl.setFont(px_font(13))
        wlbl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent; border: none;")
        al.addWidget(wlbl)

        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(action("Audio devices & mic test",
                             lambda: self._open_overlay(self._win._open_audio_devices),
                             kind="primary", height=34))
        row.addWidget(action("Wake word controls",
                             lambda: self._open_overlay(lambda: self._win._toggle_controls(True)),
                             height=34))
        row.addStretch(1)
        al.addLayout(row)
        lay.addWidget(acard)

    def _build_providers(self, lay: QVBoxLayout) -> None:
        from memory.config_manager import get_gemini_key, get_provider_mode
        mode = get_provider_mode()
        has_key = bool(get_gemini_key())
        pcard, pl = _settings_card(
            "Active engine",
            "Credentials are never displayed in plaintext. Use the editors below to update them.",
        )
        summary = QLabel(f"Conversation mode: {'Gemini Live' if mode == 'gemini' else 'Local / Custom Pipeline'}")
        summary.setFont(px_font(14, QFont.Weight.Medium))
        summary.setStyleSheet(f"color: {C.TEXT}; background: transparent; border: none;")
        key_lbl = QLabel("Gemini API key: Configured" if has_key else "Gemini API key: Not set")
        key_lbl.setFont(px_font(13))
        key_lbl.setStyleSheet(
            f"color: {C.GREEN if has_key else C.TEXT_MED}; background: transparent; border: none;")
        pl.addWidget(summary)
        pl.addWidget(key_lbl)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(action("Configure engine & providers",
                             lambda: self._open_overlay(self._win._open_providers),
                             kind="primary", height=34))
        row.addWidget(action("Update API key",
                             lambda: self._open_overlay(self._win._show_setup),
                             height=34))
        row.addStretch(1)
        pl.addLayout(row)
        lay.addWidget(pcard)

    def _build_memory(self, lay: QVBoxLayout) -> None:
        try:
            from memory.memory_manager import all_entries_for_ui
            count = len(all_entries_for_ui())
        except Exception:
            count = 0
        mcard, ml = _settings_card(
            "Long-term memory",
            "Stored locally in memory/long_term.json. Inspect or forget individual items anytime.",
        )
        cl = QLabel(f"{count} stored fact{'s' if count != 1 else ''}")
        cl.setFont(px_font(14, QFont.Weight.Medium))
        cl.setStyleSheet(f"color: {C.TEXT}; background: transparent; border: none;")
        ml.addWidget(cl)
        ml.addWidget(action("Manage memories",
                            lambda: self._open_overlay(self._win._open_memory_panel),
                            kind="primary", height=34), 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(mcard)

    def _build_integrations(self, lay: QVBoxLayout) -> None:
        plugins = self._win.get_plugins() if self._win.get_plugins else []
        enabled = sum(1 for p in plugins if p.get("enabled"))
        icard, il = _settings_card(
            "Plugins & extensions",
            "Drop Python plugins into plugins/ to register tools automatically.",
        )
        info = QLabel(f"{len(plugins)} discovered  •  {enabled} enabled" if plugins else "No plugins loaded yet.")
        info.setFont(px_font(14, QFont.Weight.Medium))
        info.setStyleSheet(f"color: {C.TEXT}; background: transparent; border: none;")
        il.addWidget(info)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(action("Manage plugins",
                             lambda: self._open_overlay(self._win._open_plugin_manager),
                             kind="primary", height=34))
        row.addWidget(action("Plugin settings",
                             lambda: self._open_overlay(self._win._open_plugin_settings),
                             height=34))
        row.addStretch(1)
        il.addLayout(row)
        lay.addWidget(icard)

    def _build_privacy(self, lay: QVBoxLayout) -> None:
        from memory.config_manager import get_screen_agent_settings, save_screen_agent_settings
        sa = get_screen_agent_settings()
        scard, sl = _settings_card(
            "Screen & desktop permissions",
            "Capture features only run when explicitly started. Sensitive actions still require confirmation.",
        )
        drive_cb = QCheckBox("Allow desktop screen-agent drive mode")
        drive_cb.setFont(px_font(14))
        drive_cb.setStyleSheet(self._check_style())
        drive_cb.setChecked(bool(sa.get("drive_mode")))
        drive_cb.toggled.connect(lambda on: save_screen_agent_settings({"drive_mode": bool(on)}))
        sl.addWidget(drive_cb)

        whole_cb = QCheckBox("Allow whole-screen capture")
        whole_cb.setFont(px_font(14))
        whole_cb.setStyleSheet(self._check_style())
        whole_cb.setChecked(bool(sa.get("whole_screen_capture")))
        whole_cb.toggled.connect(lambda on: save_screen_agent_settings({"whole_screen_capture": bool(on)}))
        sl.addWidget(whole_cb)

        pin_btn = action("Configure Face Lock fallback PIN",
                         lambda: self._open_overlay(self._win._set_unlock_pin), height=34)
        sl.addWidget(pin_btn, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(scard)

    def _build_advanced(self, lay: QVBoxLayout) -> None:
        from PyQt6.QtCore import PYQT_VERSION_STR
        acard, al = _settings_card("Diagnostics & environment")
        avatar_ok = self._win.hud._avatar is not None
        rows = [
            ("Platform", f"{platform.system()} {platform.release()}"),
            ("Python", sys.version.split()[0]),
            ("PyQt6", PYQT_VERSION_STR),
            ("Avatar renderer", "HoloAvatar (software QPainter)" if avatar_ok else "Fallback core"),
        ]
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(6)
        for i, (k, v) in enumerate(rows):
            kl = QLabel(k)
            kl.setFont(px_font(13))
            kl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent; border: none;")
            vl = QLabel(v)
            vl.setFont(px_font(13))
            vl.setStyleSheet(f"color: {C.TEXT}; background: transparent; border: none;")
            grid.addWidget(kl, i, 0)
            grid.addWidget(vl, i, 1)
        al.addLayout(grid)
        al.addWidget(action("Open activity log",
                            lambda: self._open_overlay(lambda: self._win._on_nav("activity")),
                            height=34), 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(acard)

        scard, sl = _settings_card("Keyboard shortcuts")
        shortcuts = [
            ("New conversation", "Ctrl + N"),
            ("Toggle sidebar", "Ctrl + B"),
            ("Command palette", "Ctrl + K"),
            ("Settings", "Ctrl + ,"),
            ("Toggle floating assistant", "Ctrl + Shift + Space"),
            ("Mute / unmute microphone", "Ctrl + M  or  F4"),
            ("Fullscreen", "F11"),
            ("Dismiss / interrupt", "Escape"),
        ]
        sgrid = QGridLayout()
        sgrid.setHorizontalSpacing(18)
        sgrid.setVerticalSpacing(6)
        for i, (desc, keys) in enumerate(shortcuts):
            dl = QLabel(desc)
            dl.setFont(px_font(13))
            dl.setStyleSheet(f"color: {C.TEXT}; background: transparent; border: none;")
            kl = QLabel(keys)
            kl.setFont(px_font(12))
            kl.setStyleSheet(
                f"color: {C.TEXT_MED}; background: {C.PANEL2}; border: 1px solid {C.BORDER};"
                " border-radius: 6px; padding: 2px 8px;"
            )
            sgrid.addWidget(dl, i, 0)
            sgrid.addWidget(kl, i, 1, Qt.AlignmentFlag.AlignRight)
        sl.addLayout(sgrid)
        lay.addWidget(scard)
