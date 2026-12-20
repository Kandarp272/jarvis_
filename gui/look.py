"""gui/look.py — Mark 58: how the interface looks, and the pieces that draw it.

  * LOOK: the user's appearance choices (memory/config_manager "ui_look"),
    read once and changed live from the Appearance panel;
  * HudRoot: the window's ground — one cached picture behind everything:
    light, a pattern, guide circles round the core, and the lines that tie
    each panel to the core;
  * Dock / DockButton: the flat footer bar and its square icon buttons;
  * AppearanceOverlay: the panel where all of this is chosen.

Everything here is paint only: no panel, button or signal elsewhere changes
because of it."""
from __future__ import annotations

import math

from PyQt6.QtCore import QLineF, QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import (
    QBrush, QColor, QFont, QPainter, QPen, QPixmap, QRadialGradient,
)
from PyQt6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
    QVBoxLayout, QWidget,
)

from gui.style import blend, px_font, with_alpha
from gui.theme import ACCENTS, C, qcol

try:
    from memory.config_manager import UI_LOOK_DEFAULTS, get_ui_look, save_ui_look
except Exception:                                    # pragma: no cover
    UI_LOOK_DEFAULTS = {}
    get_ui_look = lambda: {}                         # noqa: E731
    save_ui_look = lambda _d: None                   # noqa: E731


class _Look(dict):
    """The appearance choices. A dict, read everywhere at paint time, so a
    change shows on the next frame without anything being rebuilt."""

    def __init__(self):
        super().__init__()
        self._listeners = []
        self.reload()

    def reload(self) -> None:
        try:
            self.update(get_ui_look())
        except Exception:
            self.update(UI_LOOK_DEFAULTS)

    def set(self, key: str, value) -> None:
        self[key] = value
        try:
            save_ui_look(dict(self))
        except Exception as e:                       # cosmetic: never fatal
            print(f"[Look] not saved: {e}")
        for fn in list(self._listeners):
            try:
                fn(key)
            except Exception as e:
                print(f"[Look] listener failed: {e}")

    def on_change(self, fn) -> None:
        self._listeners.append(fn)

    # read helpers
    @property
    def hud(self) -> bool:
        return self.get("panels", "hud") != "classic"

    @property
    def motion(self) -> float:
        return {"full": 1.0, "calm": 0.4, "off": 0.0}.get(self.get("motion", "full"), 1.0)

    def module_on(self, name: str) -> bool:
        return bool((self.get("modules") or {}).get(name, True))


LOOK = _Look()


# ── the ground behind everything ─────────────────────────────────────────────
class HudRoot(QWidget):
    """The window's central widget: a flat matte ink ground in `C.BG`.

    The painted ground (grid/hex/stars, glow, guide circles and the lines
    from the panels to the core) is retired in the Playbill Desk redesign.
    `set_geometry_hints` and `picture` stay so existing callers keep working."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pm: QPixmap | None = None
        self._key = None

    def set_geometry_hints(self, lines=None, core=None) -> None:
        """Accepted for compatibility; a flat ground has no geometry to follow."""
        pass

    def picture(self) -> QPixmap:
        W, H = max(1, self.width()), max(1, self.height())
        dpr = self.devicePixelRatioF() or 1.0
        key = (W, H, dpr, C.PRI, C.BG)
        if self._pm is None or self._key != key:
            pm = QPixmap(int(W * dpr), int(H * dpr))
            pm.setDevicePixelRatio(dpr)
            pm.fill(qcol(C.BG))
            self._pm = pm
            self._key = key
        return self._pm

    def paintEvent(self, e):
        p = QPainter(self)
        if not p.isActive():
            return
        p.fillRect(e.rect(), qcol(C.BG))
        p.end()


def connector(node: QPointF, side: int, cx: float, cy: float, R: float) -> list[QPointF]:
    """The path from a panel's node to the core's outer ring: along the
    panel's header line, then a 45° run, then a short straight into the
    ring. side = -1 for a panel on the left, +1 on the right."""
    dy = max(-0.82 * R, min(0.82 * R, node.y() - cy))
    ex = cx + side * math.sqrt(max(0.0, R * R - dy * dy))
    ey = cy + dy
    p2 = QPointF(ex + side * 22, ey)
    run = abs(node.y() - ey)
    p1x = p2.x() + side * run
    if side < 0:
        p1x = max(node.x() + 6, p1x)
    else:
        p1x = min(node.x() - 6, p1x)
    return [QPointF(node), QPointF(p1x, node.y()), p2, QPointF(ex, ey)]


# ── the dock ─────────────────────────────────────────────────────────────────
class DockButton(QPushButton):
    """A square icon button with a word under it."""

    def __init__(self, kind: str, label: str, parent=None):
        super().__init__(parent)
        self._kind, self._label = kind, label
        self.setFixedSize(66, 52)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setStyleSheet("QPushButton { background: transparent; border: none; }")

    def text(self) -> str:                               # noqa: D401
        return self._label

    def enterEvent(self, e):
        super().enterEvent(e)
        self.update()

    def leaveEvent(self, e):
        super().leaveEvent(e)
        self.update()

    def paintEvent(self, _):
        from gui.widgets import paint_icon
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W = self.width()
        hot = self.underMouse()
        on = self.isChecked() or self.isDown()
        cx, cy, side = W / 2.0, 17.0, 26.0
        p.setBrush(QBrush(blend(C.PRI, 0.18 if on else 0.09 if hot else 0.03)))
        p.setPen(QPen(blend(C.PRI, 0.95 if (on or hot) else 0.35), 1))
        p.drawRect(QRectF(cx - side / 2, cy - side / 2, side, side))
        paint_icon(p, self._kind, QRectF(cx - 8, cy - 8, 16, 16),
                   qcol(C.WHITE) if (on or hot) else qcol(C.PRI))
        p.setFont(px_font(9, QFont.Weight.DemiBold, spacing=1.4))
        p.setPen(QPen(qcol(C.WHITE) if (on or hot) else qcol(C.TEXT_MED)))
        p.drawText(QRectF(0, 33, W, 16), Qt.AlignmentFlag.AlignCenter, self._label)
        p.end()


class Dock(QWidget):
    """The window's foot: status on the left, the square dock buttons in the
    middle, the shortcuts on the right, on a flat BAR_BG bar. Keeps
    StatusStrip's set_items / set_right, so code that fed the old footer
    feeds this one."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(62)
        self._items: list[tuple[str, str]] = []
        self._right = ""
        self._shortcuts: list[tuple[str, str]] = []
        self._row = QHBoxLayout(self)
        self._row.setContentsMargins(0, 8, 0, 2)
        self._row.setSpacing(2)
        self._row.addStretch(1)
        self._buttons: list[DockButton] = []

    def add_button(self, b: DockButton) -> DockButton:
        self._row.insertWidget(self._row.count(), b)
        self._buttons.append(b)
        return b

    def finish(self) -> None:
        self._row.addStretch(1)

    def set_items(self, items) -> None:
        items = [(str(a), str(b)) for a, b in items]
        if items != self._items:
            self._items = items
            self.update()

    def set_right(self, text: str) -> None:
        self._right = str(text or "")
        self.update()

    def set_shortcuts(self, shortcuts) -> None:
        """Right-side keycap shortcuts: [(key, label), ...]."""
        self._shortcuts = [(str(k), str(v)) for k, v in (shortcuts or [])]
        self.update()

    def paintEvent(self, _):
        """Flat Playbill footer: BAR_BG ground with one brass hairline on top.
        Status items sit at the left, the dock buttons in the middle, and the
        shortcut hint at the right — no plate, no glow."""
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        p.fillRect(self.rect(), qcol(C.BAR_BG))
        p.setPen(QPen(qcol(C.BORDER), 1))
        p.drawLine(QLineF(0, 0.5, W, 0.5))
        if self._buttons:
            x0 = min(b.x() for b in self._buttons)
            x1 = max(b.x() + b.width() for b in self._buttons)
        else:
            x0 = x1 = W / 2
        p.setFont(px_font(9, QFont.Weight.DemiBold, spacing=1.3))
        fm = p.fontMetrics()
        ty = H / 2.0
        x = 16.0
        for label, colour in self._items:
            w = fm.horizontalAdvance(label)
            if x + w + 12 > x0 - 16:
                break
            c = getattr(C, colour, None) if not colour.startswith("#") else colour
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(qcol(c or C.PRI)))
            p.drawEllipse(QPointF(x + 3, ty), 2.6, 2.6)
            p.setPen(QPen(qcol(C.TEXT_MED)))
            p.drawText(QRectF(x + 11, ty - 8, w + 4, 16), Qt.AlignmentFlag.AlignVCenter, label)
            x += w + 30
        room = W - (x1 + 16) - 16
        if room > 40:
            if self._shortcuts:
                self._paint_shortcuts(p, x1 + 16, W - 16, ty)
            else:
                hint = self._right
                for short in ("F4 MUTE  ·  ESC INTERRUPT", "F4  ·  ESC"):
                    if fm.horizontalAdvance(hint) <= room:
                        break
                    hint = short
                p.setPen(QPen(qcol(C.MUTED)))
                p.drawText(QRectF(x1 + 16, ty - 8, room, 16),
                           Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                           fm.elidedText(hint, Qt.TextElideMode.ElideLeft, int(room)))
        p.end()

    def _paint_shortcuts(self, p: QPainter, left: float, right: float, ty: float) -> None:
        """Draw bordered keycaps like [F4] MUTE on the right of the footer."""
        key_font = px_font(9, QFont.Weight.DemiBold, mono=True)
        lbl_font = px_font(9, QFont.Weight.DemiBold, spacing=0.6)
        pad_x, gap, sep = 5.0, 4.0, 16.0
        candidates = [list(self._shortcuts)]
        if len(self._shortcuts) > 2:
            candidates.append([(k, v) for k, v in self._shortcuts if k != "F11"])
        candidates.append([(k, "") for k, _v in self._shortcuts])

        chosen = None
        for cand in candidates:
            total = 0.0
            for i, (k, v) in enumerate(cand):
                if i:
                    total += sep
                p.setFont(key_font)
                kfm = p.fontMetrics()
                total += kfm.horizontalAdvance(k) + pad_x * 2
                if v:
                    p.setFont(lbl_font)
                    total += gap + p.fontMetrics().horizontalAdvance(v)
            if total <= right - left:
                chosen = (cand, total)
                break
        if chosen is None:
            last = candidates[-1]
            total = 0.0
            for i, (k, _v) in enumerate(last):
                if i:
                    total += sep
                p.setFont(key_font)
                total += p.fontMetrics().horizontalAdvance(k) + pad_x * 2
            chosen = (last, total)
        cand, total = chosen
        x = right - total
        p.setFont(key_font)
        kfm = p.fontMetrics()
        p.setFont(lbl_font)
        lfm = p.fontMetrics()
        for i, (k, v) in enumerate(cand):
            if i:
                p.setFont(lbl_font)
                p.setPen(QPen(qcol(C.MUTED)))
                p.drawText(QRectF(x, ty - 8, sep, 16), Qt.AlignmentFlag.AlignCenter, "·")
                x += sep
            p.setFont(key_font)
            kfm = p.fontMetrics()
            kw = kfm.horizontalAdvance(k) + pad_x * 2
            kh = kfm.height() + 2.0
            rect = QRectF(x, ty - kh / 2.0, kw, kh)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(with_alpha(C.KEYCAP_BORDER, 0.16), 1))
            p.drawRoundedRect(rect, 4, 4)
            p.setPen(QPen(qcol(C.INK)))
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, k)
            x += kw
            if v:
                p.setFont(lbl_font)
                lfm = p.fontMetrics()
                lw = lfm.horizontalAdvance(v)
                p.setPen(QPen(qcol(C.MUTED)))
                p.drawText(QRectF(x + gap, ty - 8, lw + 4, 16),
                           Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, v)
                x += gap + lw


# ── the Appearance panel ─────────────────────────────────────────────────────


class _Seg(QWidget):
    """A row of equal buttons, one of them chosen."""
    picked = pyqtSignal(str)

    def __init__(self, options, current: str, parent=None):
        super().__init__(parent)
        self._btns = {}
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        for value, label in options:
            b = QPushButton(label)
            b.setCheckable(True)
            b.setFixedHeight(32)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            b.setFont(px_font(13, QFont.Weight.Medium))
            b.clicked.connect(lambda _c=False, v=value: self.choose(v, emit=True))
            row.addWidget(b, 1)
            self._btns[value] = b
        self.choose(current)

    def choose(self, value: str, emit: bool = False) -> None:
        for v, b in self._btns.items():
            on = v == value
            b.setChecked(on)
            b.setStyleSheet(
                f"QPushButton {{ background: {C.SELECTED if on else C.PANEL2};"
                f" color: {C.TEXT if on else C.TEXT_MED};"
                f" border: 1px solid {C.PRI if on else C.BORDER}; border-radius: 12px; }}"
                f"QPushButton:hover {{ color: {C.TEXT}; background: {C.HOVER}; border-color: {C.BORDER_A}; }}")
        if emit:
            self.picked.emit(value)


class _Swatch(QPushButton):
    def __init__(self, name: str, hex_: str, parent=None):
        super().__init__(parent)
        self.hex, self.name = hex_, name
        self.setFixedSize(30, 30)
        self.setToolTip(name.title())
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setStyleSheet("QPushButton { background: transparent; border: none; }")
        self.on = False

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = QColor(self.hex)
        g = QRadialGradient(15, 15, 13)
        g.setColorAt(0.0, c)
        g.setColorAt(1.0, QColor(c.red(), c.green(), c.blue(), 60))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(g))
        p.drawEllipse(QPointF(15, 15), 9, 9)
        if self.on or self.underMouse():
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(C.WHITE) if self.on else c, 1.5))
            p.drawEllipse(QPointF(15, 15), 13, 13)
        p.end()


class AppearanceOverlay(QFrame):
    """Every choice about the look, applied as it is made and saved."""
    look_changed = pyqtSignal(str)        # a LOOK key
    centre_picked = pyqtSignal(str)       # hud_style
    accent_picked = pyqtSignal(str)       # "#rrggbb"
    custom_colour = pyqtSignal()          # open the colour wheel
    closed = pyqtSignal()

    def __init__(self, centre: str, accent: str, parent=None):
        super().__init__(parent)
        self.setObjectName("AppearanceOverlay")
        self.setStyleSheet(f"#AppearanceOverlay {{ background: {C.PANEL2}; border: 1px solid {C.BORDER_A};"
                           f" border-radius: 24px; }}")
        self.setFixedWidth(520)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 20)
        lay.setSpacing(12)

        head = QHBoxLayout()
        t = QLabel("Appearance")
        t.setFont(px_font(18, QFont.Weight.DemiBold))
        t.setStyleSheet(f"color: {C.TEXT}; background: transparent;")
        head.addWidget(t)
        head.addStretch()
        x = QPushButton("Done")
        x.setFixedSize(76, 32)
        x.setCursor(Qt.CursorShape.PointingHandCursor)
        x.setFont(px_font(13, QFont.Weight.Medium))
        x.setStyleSheet(f"QPushButton {{ color: {C.BG}; background: {C.PRI}; border: none; border-radius: 12px; }}"
                        f"QPushButton:hover {{ background: {C.ACC}; }}")
        x.clicked.connect(self._close)
        head.addWidget(x)
        lay.addLayout(head)
        sub = QLabel("Changes apply immediately and are saved locally.")
        sub.setFont(px_font(13))
        sub.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
        lay.addWidget(sub)

        # Everything below the title scrolls, so the panel fits any window.
        from PyQt6.QtWidgets import QScrollArea
        from gui.style import scroll_css
        body = QWidget()
        body.setStyleSheet("background: transparent;")
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 0, 8, 0)
        bl.setSpacing(10)
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(10)
        grid.setColumnStretch(1, 1)
        rowi = [0]

        def row(label: str, w: QWidget):
            lb = QLabel(label)
            lb.setFont(px_font(13, QFont.Weight.Medium))
            lb.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
            grid.addWidget(lb, rowi[0], 0, Qt.AlignmentFlag.AlignVCenter)
            grid.addWidget(w, rowi[0], 1)
            rowi[0] += 1

        appearance = _Seg((("dark", "Dark"), ("light", "Light"), ("system", "System")), LOOK.get("appearance", "dark"))
        appearance.picked.connect(lambda value: LOOK.set("appearance", value))
        row("Theme", appearance)

        self._centre = _Seg((("face", "Face"), ("orb", "Orb"), ("core", "Reactor"), ("deck", "Deck")), centre)
        self._centre.picked.connect(self.centre_picked.emit)
        row("Avatar style", self._centre)

        sw_box = QWidget()
        sw = QHBoxLayout(sw_box)
        sw.setContentsMargins(0, 0, 0, 0)
        sw.setSpacing(2)
        self._swatches = []
        for name, hx in ACCENTS:
            s = _Swatch(name, hx)
            s.clicked.connect(lambda _c=False, h=hx: self._pick_accent(h))
            sw.addWidget(s)
            self._swatches.append(s)
        more = QPushButton("Custom...")
        more.setFixedHeight(30)
        more.setCursor(Qt.CursorShape.PointingHandCursor)
        more.setFont(px_font(12, QFont.Weight.Medium))
        more.setStyleSheet(f"QPushButton {{ color: {C.TEXT_MED}; background: {C.PANEL};"
                           f" border: 1px solid {C.BORDER}; border-radius: 12px; padding: 0 10px; }}"
                           f"QPushButton:hover {{ color: {C.TEXT}; background: {C.HOVER}; border-color: {C.BORDER_A}; }}")
        more.clicked.connect(self.custom_colour.emit)
        sw.addStretch()
        sw.addWidget(more)
        row("Accent", sw_box)
        self._mark_accent(accent)

        def seg(key, options, label):
            s = _Seg(options, LOOK.get(key))
            s.picked.connect(lambda v, k=key: self._set(k, v))
            row(label, s)
            return s

        seg("panels", (("hud", "Minimal"), ("classic", "Classic")), "Panels")
        seg("motion", (("full", "Full"), ("calm", "Calm"), ("off", "Reduced")), "Motion")

        def toggles(pairs, label, getter, setter):
            box = QWidget()
            h = QHBoxLayout(box)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(4)
            for key, text in pairs:
                b = QPushButton(text)
                b.setCheckable(True)
                b.setChecked(getter(key))
                b.setFixedHeight(28)
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                b.setFont(px_font(9, QFont.Weight.DemiBold, spacing=1.0))

                def paint(btn=b):
                    on = btn.isChecked()
                    btn.setStyleSheet(
                        f"QPushButton {{ background: {C.SELECTED if on else C.PANEL2};"
                        f" color: {C.TEXT if on else C.TEXT_DIM};"
                        f" border: 1px solid {C.PRI if on else C.BORDER}; border-radius: 12px; }}"
                        f"QPushButton:hover {{ background: {C.HOVER}; border-color: {C.BORDER_A}; }}")
                paint()
                b.toggled.connect(lambda on, k=key, fn=paint: (fn(), setter(k, on)))
                h.addWidget(b, 1)
            row(label, box)

        toggles((("systems", "System"), ("windows", "Apps"), ("network", "Network"),
                 ("status", "Status"), ("tasks", "Tasks")),
                "Utility views", LOOK.module_on, self._set_module)
        bl.addLayout(grid)

        foot = QHBoxLayout()
        reset = QPushButton("Reset to defaults")
        reset.setFixedHeight(28)
        reset.setCursor(Qt.CursorShape.PointingHandCursor)
        reset.setFont(px_font(12, QFont.Weight.Medium))
        reset.setStyleSheet(f"QPushButton {{ color: {C.TEXT_MED}; background: transparent;"
                            f" border: none; text-align: left; }}"
                            f"QPushButton:hover {{ color: {C.TEXT}; }}")
        reset.clicked.connect(self._reset)
        foot.addWidget(reset)
        foot.addStretch()
        bl.addLayout(foot)
        bl.addStretch()
        sc = QScrollArea()
        sc.setWidget(body)
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.Shape.NoFrame)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sc.setStyleSheet("QScrollArea { background: transparent; border: none; }" + scroll_css())
        sc.viewport().setStyleSheet("background: transparent;")
        lay.addWidget(sc, 1)

    def sizeHint(self):
        from PyQt6.QtCore import QSize
        return QSize(520, 640)

    def _set(self, key: str, value, save: bool = True) -> None:
        if save:
            LOOK.set(key, value)
        else:
            LOOK[key] = value
            for fn in list(LOOK._listeners):
                try:
                    fn(key)
                except Exception:
                    pass
        self.look_changed.emit(key)

    def _set_module(self, name: str, on: bool) -> None:
        mods = dict(LOOK.get("modules") or {})
        mods[name] = bool(on)
        self._set("modules", mods)

    def _pick_accent(self, hx: str) -> None:
        self._mark_accent(hx)
        self.accent_picked.emit(hx)

    def _mark_accent(self, hx: str) -> None:
        for s in self._swatches:
            s.on = s.hex.lower() == str(hx or "").lower()
            s.update()

    def _reset(self) -> None:
        for k, v in UI_LOOK_DEFAULTS.items():
            LOOK[k] = dict(v) if isinstance(v, dict) else v
        LOOK.set("panels", LOOK["panels"])
        self.centre_picked.emit("face")
        self.accent_picked.emit(ACCENTS[0][1])
        self.look_changed.emit("*")
        self._close(rebuild=True)

    def _close(self, rebuild: bool = False) -> None:
        self.setProperty("reopen", bool(rebuild))
        self.hide()
        self.closed.emit()
        self.deleteLater()
