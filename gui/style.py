"""gui/style.py — the Mark LVII look: type, colour mixing, shapes, button styles.

Everything visual that more than one panel needs lives here, so the HUD has
one voice instead of forty slightly different ones.

Type. No font files ship with the app, and none are downloaded: each role
names a list of families and Qt takes the first one the system has. Windows
has Bahnschrift, a DIN-style face that suits a HUD; macOS and Linux fall
through to their own sans. Numbers use a monospace so they do not jitter
while they change.

Colour. Stylesheets only ever use the palette's own hex values, because the
live re-theme (theme.retheme_all_widgets) works by replacing those exact
strings. Anything mixed or translucent is painted, and painting reads the
palette at paint time, so it re-themes for free.
"""
from __future__ import annotations

from pathlib import Path
import sys

from PyQt6.QtCore import QPointF, QRectF
from PyQt6.QtGui import QColor, QFont, QFontDatabase, QPolygonF
from PyQt6.QtWidgets import QApplication

from gui.theme import C

PRIMARY_FONT = "Veridic Sans"
DEVA_FONT = "Veridic Sans Devanagari"
GUJ_FONT = "Veridic Sans Gujarati"
DISPLAY_FAMILIES = [PRIMARY_FONT, DEVA_FONT, GUJ_FONT, "Inter", "Segoe UI Variable",
                    "Segoe UI", "SF Pro Display", "Helvetica Neue", "Noto Sans", "DejaVu Sans"]
MONO_FAMILIES = ["JetBrains Mono", "Cascadia Code", "Consolas", "SF Mono", "Menlo", "DejaVu Sans Mono",
                 "Courier New"]
SERIF_FAMILIES = ["Georgia", "Times New Roman", "DejaVu Serif"]
DISPLAY_CSS = ("'Veridic Sans', 'Veridic Sans Devanagari', 'Veridic Sans Gujarati', "
               "'Inter', 'Segoe UI Variable', 'Segoe UI', 'SF Pro Display', "
               "'Helvetica Neue', 'Noto Sans', 'DejaVu Sans', sans-serif")
MONO_CSS = "'JetBrains Mono', 'Cascadia Code', 'Consolas', 'SF Mono', 'Menlo', 'DejaVu Sans Mono', monospace"
SERIF_CSS = "'Georgia', 'Times New Roman', 'DejaVu Serif', serif"

_VERIDIC_FONT_FILES = (
    "VeridicSans-Regular.ttf",
    "VeridicSans-Medium.ttf",
    "VeridicSans-Bold.ttf",
    "VeridicSansDevanagari-Regular.ttf",
    "VeridicSansDevanagari-Medium.ttf",
    "VeridicSansDevanagari-Bold.ttf",
    "VeridicSansGujarati-Regular.ttf",
    "VeridicSansGujarati-Medium.ttf",
    "VeridicSansGujarati-Bold.ttf",
)
_FONTS_LOADED = False
_LOADED_FONT_FAMILIES: list[str] = []


def _font_search_dirs() -> list[Path]:
    dirs: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        dirs.append(Path(meipass) / "assets" / "fonts")
    if getattr(sys, "frozen", False):
        dirs.append(Path(sys.executable).resolve().parent / "assets" / "fonts")
    dirs.append(Path(__file__).resolve().parent.parent / "assets" / "fonts")
    return dirs


def ensure_app_fonts(app: QApplication | None = None) -> list[str]:
    """Register bundled Veridic Sans TTF weights once and optionally set app default font."""
    global _FONTS_LOADED
    if not _FONTS_LOADED and QApplication.instance() is not None:
        loaded: list[str] = []
        for d in _font_search_dirs():
            if not d.is_dir():
                continue
            for fname in _VERIDIC_FONT_FILES:
                fp = d / fname
                if fp.is_file():
                    fid = QFontDatabase.addApplicationFont(str(fp))
                    if fid >= 0:
                        for fam in QFontDatabase.applicationFontFamilies(fid):
                            if fam not in loaded:
                                loaded.append(fam)
            if loaded:
                break
        _LOADED_FONT_FAMILIES.clear()
        _LOADED_FONT_FAMILIES.extend(loaded)
        _FONTS_LOADED = True
    if app is not None:
        base = QFont()
        base.setFamilies(DISPLAY_FAMILIES)
        base.setPixelSize(14)
        base.setWeight(QFont.Weight.Normal)
        app.setFont(base)
    return list(_LOADED_FONT_FAMILIES)


def _apply_weight(f: QFont, weight) -> None:
    if weight is None:
        return
    try:
        if int(getattr(weight, "value", weight)) < 0:
            return
    except (TypeError, ValueError):
        return
    f.setWeight(weight)


def hud_font(size: float, weight=None, italic: bool = False) -> QFont:
    """The display face at a point size — the drop-in for the old
    QFont("Courier New", size, weight). One point larger, because Courier
    New's letters are wide and light and the same size reads bigger."""
    ensure_app_fonts()
    f = QFont()
    f.setFamilies(DISPLAY_FAMILIES)
    f.setPointSizeF(float(size) + 1.0)
    _apply_weight(f, weight)
    f.setItalic(bool(italic))
    return f


def mono_font(size: float, weight=None) -> QFont:
    """A monospace at a point size, for keys, codes and columns of figures."""
    ensure_app_fonts()
    f = QFont()
    f.setFamilies(MONO_FAMILIES)
    f.setPointSizeF(float(size))
    _apply_weight(f, weight)
    return f


def serif_font(size: float, weight=None, italic: bool = False) -> QFont:
    """The serif face at a point size — caption line and notice headlines."""
    ensure_app_fonts()
    f = QFont()
    f.setFamilies(SERIF_FAMILIES)
    f.setPointSizeF(float(size))
    _apply_weight(f, weight)
    f.setItalic(bool(italic))
    return f


def px_font(px: float, weight=QFont.Weight.Normal, mono: bool = False,
            spacing: float = 0.0, serif: bool = False) -> QFont:
    """A face at a pixel size, for painted widgets that lay text out by pixel."""
    ensure_app_fonts()
    f = QFont()
    f.setFamilies(SERIF_FAMILIES if serif else (
        MONO_FAMILIES if mono else DISPLAY_FAMILIES))
    f.setPixelSize(max(1, int(px)))
    _apply_weight(f, weight)
    if spacing:
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, float(spacing))
    return f


def elide_caption(text: str, max_chars: int = 110) -> str:
    """Tail-elide spoken-words caption text to at most `max_chars`.

    Keeps the most recent words: text within budget is unchanged, longer
    text becomes "…" plus its tail, trimmed back to a word boundary where
    a space falls in the first half of the tail. Never longer than
    `max_chars` (for a budget of at least 1)."""
    text = str(text or "")
    max_chars = int(max_chars)
    if len(text) <= max_chars:
        return text
    if max_chars <= 1:
        return "…"[:max(0, max_chars)]
    tail = text[-(max_chars - 1):]
    half = len(tail) // 2
    cut = tail.find(" ", 0, half) if half > 0 else -1
    if cut >= 0:
        tail = tail[cut + 1:]
    return "…" + tail.lstrip()


def blend(col, a: float, base=None) -> QColor:
    """`col` mixed onto the background (or `base`) by `a` — opaque, so it is
    drawn on the raster engine's fast path."""
    col, bg = QColor(col), QColor(base if base is not None else C.BG)
    k = max(0.0, min(1.0, float(a)))
    return QColor(int(bg.red() + (col.red() - bg.red()) * k),
                  int(bg.green() + (col.green() - bg.green()) * k),
                  int(bg.blue() + (col.blue() - bg.blue()) * k))


def with_alpha(col, a: float) -> QColor:
    c = QColor(col)
    c.setAlphaF(max(0.0, min(1.0, float(a))))
    return c


def chamfer(r: QRectF, cut: float, corners=("tl", "br")) -> QPolygonF:
    """A rectangle with the named corners cut at 45° — the HUD's panel shape."""
    x0, y0, x1, y1 = r.left(), r.top(), r.right(), r.bottom()
    pts = [QPointF(x0 + cut, y0)] if "tl" in corners else [QPointF(x0, y0)]
    pts += ([QPointF(x1 - cut, y0), QPointF(x1, y0 + cut)] if "tr" in corners
            else [QPointF(x1, y0)])
    pts += ([QPointF(x1, y1 - cut), QPointF(x1 - cut, y1)] if "br" in corners
            else [QPointF(x1, y1)])
    pts += ([QPointF(x0 + cut, y1), QPointF(x0, y1 - cut)] if "bl" in corners
            else [QPointF(x0, y1)])
    if "tl" in corners:
        pts.append(QPointF(x0, y0 + cut))
    return QPolygonF(pts)


def btn_css(kind: str = "dim", align: str = "left") -> str:
    """Stylesheet for a drawer/panel/action button.

    kind: "primary" (the main action), "dim" (ordinary), "on" / "off" (a switch),
    "choice" (one of equal options — neither reads as disabled), "ghost" (borderless hover),
    "danger" (restrained destructive/stop action)."""
    pad = "padding: 0 12px;" if align == "left" else "padding: 0 10px;"
    base = f"text-align: {align}; {pad} border-radius: 12px;"
    if kind == "primary":
        return f"""
            QPushButton {{ background: {C.PRI_GHO}; color: {C.PRI};
                border: 1px solid {C.BORDER_B}; {base} }}
            QPushButton:hover {{ border-color: {C.PRI}; color: {C.TEXT}; background: {C.HOVER}; }}
            QPushButton:focus {{ border-color: {C.PRI}; }}
            QPushButton:disabled {{ color: {C.TEXT_DIM}; border-color: {C.BORDER}; background: transparent; }}"""
    if kind == "solid":
        return f"""
            QPushButton {{ background: {C.PRI}; color: {C.BG};
                border: none; {base} }}
            QPushButton:hover {{ background: {C.ACC}; }}
            QPushButton:focus {{ border: 1px solid {C.TEXT}; }}
            QPushButton:disabled {{ background: {C.BORDER}; color: {C.TEXT_DIM}; }}"""
    if kind == "on":
        return f"""
            QPushButton {{ background: {C.PANEL2}; color: {C.GREEN};
                border: 1px solid {C.GREEN_D}; {base} }}
            QPushButton:hover {{ border-color: {C.GREEN}; background: {C.HOVER}; }}
            QPushButton:disabled {{ color: {C.TEXT_DIM}; border-color: {C.BORDER}; }}"""
    if kind == "danger":
        return f"""
            QPushButton {{ background: {C.PANEL2}; color: {C.RED};
                border: 1px solid {C.RED}; {base} }}
            QPushButton:hover {{ background: {C.RED}; color: {C.BG}; }}
            QPushButton:disabled {{ color: {C.TEXT_DIM}; border-color: {C.BORDER}; }}"""
    if kind == "choice":
        return f"""
            QPushButton {{ background: {C.PANEL2}; color: {C.TEXT};
                border: 1px solid {C.BORDER_A}; {base} }}
            QPushButton:hover {{ background: {C.HOVER}; border-color: {C.PRI_DIM}; }}"""
    if kind == "ghost":
        return f"""
            QPushButton {{ background: transparent; color: {C.TEXT_MED};
                border: none; {base} }}
            QPushButton:hover {{ background: {C.HOVER}; color: {C.TEXT}; }}
            QPushButton:focus {{ border: 1px solid {C.PRI}; }}
            QPushButton:disabled {{ color: {C.TEXT_DIM}; }}"""
    # "dim" and "off"
    return f"""
        QPushButton {{ background: {C.PANEL}; color: {C.TEXT_MED if kind == 'dim' else C.TEXT_DIM};
            border: 1px solid {C.BORDER}; {base} }}
        QPushButton:hover {{ color: {C.TEXT}; background: {C.HOVER}; border-color: {C.BORDER_A}; }}
        QPushButton:focus {{ border-color: {C.PRI}; }}
        QPushButton:disabled {{ color: {C.TEXT_DIM}; border-color: {C.BORDER}; }}"""


def input_css(radius: int = 12) -> str:
    return (f"QLineEdit {{ background: {C.PANEL2}; color: {C.TEXT};"
            f" border: 1px solid {C.BORDER}; border-radius: {radius}px; padding: 6px 12px; }}"
            f"QLineEdit:hover {{ border-color: {C.BORDER_A}; }}"
            f"QLineEdit:focus {{ border-color: {C.PRI}; }}")


def combo_css(radius: int = 12) -> str:
    return (f"QComboBox {{ background: {C.PANEL2}; color: {C.TEXT};"
            f" border: 1px solid {C.BORDER}; border-radius: {radius}px; padding: 5px 12px; }}"
            f"QComboBox:hover {{ border-color: {C.BORDER_A}; }}"
            f"QComboBox:focus {{ border-color: {C.PRI}; }}"
            f"QComboBox::drop-down {{ border: none; width: 20px; }}"
            f"QComboBox QAbstractItemView {{ background: {C.CARD_BG}; color: {C.TEXT};"
            f" selection-background-color: {C.SELECTED}; border: 1px solid {C.BORDER_A};"
            f" border-radius: 14px; padding: 6px; outline: 0; }}")


def slider_css(touch: bool = False) -> str:
    if touch:
        return (f"QSlider::groove:horizontal {{ background: {C.BORDER}; height: 8px; border-radius: 4px; }}"
                f"QSlider::sub-page:horizontal {{ background: {C.PRI}; border-radius: 4px; }}"
                f"QSlider::handle:horizontal {{ background: {C.TEXT}; width: 26px; height: 26px;"
                f" margin: -9px 0; border-radius: 13px; border: 2px solid {C.PRI}; }}")
    return (f"QSlider::groove:horizontal {{ background: {C.BORDER}; height: 4px; border-radius: 2px; }}"
            f"QSlider::sub-page:horizontal {{ background: {C.PRI}; border-radius: 2px; }}"
            f"QSlider::handle:horizontal {{ background: {C.TEXT}; width: 14px; height: 14px;"
            f" margin: -5px 0; border-radius: 7px; border: 1px solid {C.BORDER_A}; }}")


def scroll_css() -> str:
    return f"""
        QScrollBar:vertical {{ background: transparent; width: 6px; border: none; margin: 4px 0; }}
        QScrollBar::handle:vertical {{ background: {C.BORDER_A}; border-radius: 3px; min-height: 24px; }}
        QScrollBar::handle:vertical:hover {{ background: {C.BORDER_B}; }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; border: none; }}
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
        QScrollBar:horizontal {{ background: transparent; height: 6px; border: none; margin: 0 4px; }}
        QScrollBar::handle:horizontal {{ background: {C.BORDER_A}; border-radius: 3px; min-width: 24px; }}
        QScrollBar::handle:horizontal:hover {{ background: {C.BORDER_B}; }}
        QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; border: none; }}
        QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: transparent; }}"""
