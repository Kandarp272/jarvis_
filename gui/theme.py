"""gui/theme.py — Palette, typography and the configuration values every part of the HUD reads.

Split out of ui.py in Mark LVII; behaviour unchanged."""
from __future__ import annotations

import json
import math
import os
import platform
import re
import random
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil

if platform.system() == "Windows":
    _WIN_HIDE: dict = {"creationflags": subprocess.CREATE_NO_WINDOW}
else:
    _WIN_HIDE: dict = {}

# Qt's video backend prints the ffmpeg stream banner — codec, bitrate, the
# whole signed googlevideo URL — to the console for every stream it opens. That
# is two screenfuls per video, it looks like an error to anyone reading the log,
# and it puts a URL carrying the viewer's IP address into a terminal people
# paste into bug reports. Silenced here, before Qt initialises its logging.
# An explicit setting from the user is left alone.
os.environ.setdefault("QT_LOGGING_RULES", "qt.multimedia.*=false")

from PyQt6.QtCore import (
    QEasingCurve, QLineF, QMimeData, QObject, QParallelAnimationGroup, QPointF,
    QPoint, QPropertyAnimation, QRect, QRectF, QSize, QSizeF, Qt, QTimer,
    QUrl, pyqtSignal,
)
from PyQt6.QtGui import (
    QBrush, QColor, QConicalGradient, QDragEnterEvent, QDropEvent, QFont,
    QFontDatabase, QKeySequence, QLinearGradient, QPainter, QPainterPath,
    QPen, QPixmap, QRadialGradient, QShortcut,
)
# Video playback for the HUD. Part of PyQt6, so it costs no new dependency —
# but the multimedia plugins are a separate piece of the Qt install and can be
# absent on a stripped-down system, so a failure here disables one feature
# rather than stopping JARVIS from starting.
try:
    from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer
    from PyQt6.QtMultimediaWidgets import QGraphicsVideoItem
    HAVE_VIDEO = True
except Exception as _e:            # noqa: BLE001 - reported, never fatal
    QAudioOutput = QMediaPlayer = QGraphicsVideoItem = None
    HAVE_VIDEO = False
    print(f"[Video] playback unavailable ({_e}) — the HUD will not show video.")

from PyQt6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QMainWindow, QPushButton, QScrollArea, QSizePolicy, QSplitter,
    QGraphicsScene, QGraphicsView, QGraphicsPixmapItem,
    QStackedWidget, QTextEdit, QVBoxLayout, QWidget, QProgressBar, QSlider,
)

try:
    from core.avatar import HoloAvatar
except Exception:      # pragma: no cover — HUD must never die over cosmetics
    HoloAvatar = None


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent

BASE_DIR   = _base_dir()
CONFIG_DIR = BASE_DIR / "config"
API_FILE   = CONFIG_DIR / "api_keys.json"


def _read_full_config() -> dict:
    """Read api_keys.json config dict. Returns {} on any error."""
    try:
        return json.loads(API_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


# Single source of truth for the release name — the window title, the header
# badge and the readme must never disagree again.
APP_VERSION  = "VERIDIC 1.0"
APP_PROTOCOL = APP_VERSION.split()[-1]

_DEFAULT_W, _DEFAULT_H = 1280, 820
_MIN_W,     _MIN_H     = 820, 580
_LEFT_W  = 148
_RIGHT_W = 340

_OS = platform.system()  # "Windows" | "Darwin" | "Linux"


class C:
    """Shared paint and stylesheet tokens. Legacy names are part of the UI API."""


# Spacing & corner-radius scale (4 px grid)
SPACE = (4, 8, 12, 16, 20, 24, 32, 40, 48, 64)
RADIUS_SM = 10
RADIUS_NAV = 12
RADIUS_CARD = 20
RADIUS_DIALOG = 24
RADIUS_COMPOSER = 26
RADIUS_FLOAT = 28

# Each row contains the dark and light value of one semantic token.
_TONES = {
    "BG": ("#101012", "#fafafa"), "PANEL": ("#171719", "#f1f1f3"),
    "PANEL2": ("#1c1c1f", "#ffffff"), "BORDER": ("#303034", "#e4e4e7"),
    "BORDER_A": ("#414147", "#d4d4d8"), "BORDER_B": ("#60646d", "#828791"),
    "HOVER": ("#2b2b2f", "#ebebee"), "SELECTED": ("#303034", "#e5e5e9"),
    "PRI": ("#b7c9e8", "#42689d"), "PRI_DIM": ("#91a9cf", "#587bad"),
    "PRI_GHO": ("#29303b", "#e1e8f2"), "ACC": ("#dde9ff", "#355f99"),
    "AVATAR_HI": ("#dde9ff", "#355f99"), "AVATAR_SEC": ("#91a9cf", "#587bad"),
    "ACC2": ("#d4bfdc", "#795781"), "AMB": ("#e6b96d", "#885b10"),
    "GREEN": ("#63c99a", "#22714c"), "GREEN_D": ("#408866", "#3d785c"),
    "RED": ("#f17d83", "#a53c44"), "MUTED_C": ("#f17d83", "#a53c44"),
    "TEXT": ("#f5f5f7", "#171719"), "TEXT_DIM": ("#92929c", "#666670"),
    "TEXT_MED": ("#a1a1aa", "#52525b"), "WHITE": ("#f5f5f7", "#171719"),
    "DARK": ("#0d0d10", "#eaeaec"), "BAR_BG": ("#222225", "#ffffff"),
    "CODE_BG": ("#141417", "#f4f4f6"), "SHADOW": ("#070709", "#d4d4d8"),
    "SURFACE": ("#101012", "#fafafa"), "CARD_BG": ("#242427", "#f7f7f8"),
    "GOLD": ("#b7c9e8", "#42689d"), "INK": ("#f5f5f7", "#171719"),
    "MUTED": ("#92929c", "#666670"), "GREEN_HI": ("#63c99a", "#22714c"),
    "AMBER_HI": ("#e6b96d", "#885b10"), "RED_HI": ("#f17d83", "#a53c44"),
    "KEYCAP_BORDER": ("#c9c9cf", "#555560"),
}
_HUE_LINKED = tuple(_TONES)
DEFAULT_UI_COLOR = _TONES["PRI"][0]


def is_light() -> bool:
    return str(getattr(C, "BG", "#101012")).lower() == "#fafafa"


def set_appearance(mode, accent=""):
    app = QApplication.instance()
    system_light = app and app.styleHints().colorScheme() == Qt.ColorScheme.Light
    light = mode == "light" or (mode == "system" and system_light)
    for name, pair in _TONES.items():
        setattr(C, name, pair[int(bool(light))])
    if accent and str(accent).strip().lower() not in (DEFAULT_UI_COLOR, _TONES["PRI"][1]):
        apply_ui_accent(accent)


def apply_ui_accent(accent_hex: str) -> bool:
    if not re.fullmatch(r"#[a-fA-F0-9]{6}", accent_hex or ""):
        return False
    C.PRI = C.GOLD = accent_hex.lower()
    return True


set_appearance("dark")


def current_palette() -> dict[str, str]:
    return {key: getattr(C, key) for key in _TONES}


def retheme_all_widgets(old: dict[str, str], new: dict[str, str]) -> None:
    """
    LIVE full theme change. Replaces the old palette colours with the new ones
    in EVERY widget's stylesheet across the app and repaints them.
    """
    mapping = {old[k].lower(): new[k].lower()
               for k in old if old[k].lower() != new.get(k, old[k]).lower()}
    if not mapping:
        return
    app = QApplication.instance()
    if app is None:
        return
    source = tuple(old.items())
    target = tuple(new.items())
    for w in app.allWidgets():
        try:
            ss = w.styleSheet()
            if ss:
                previous = getattr(w, "_last_theme_style", None)
                if previous and previous[:3] == (target, source, ss):
                    s2 = previous[3]
                else:
                    s2 = re.sub(r"#[0-9a-fA-F]{6}\b",
                                lambda m: mapping.get(m.group().lower(), m.group()), ss)
                w._last_theme_style = (source, target, s2, ss)
                if s2 != ss:
                    w.setStyleSheet(s2)
            w.update()
        except Exception:
            pass


# Accent choices offered by the Appearance panel (user-picked, not theme tokens).
ACCENTS = (("SILVER", "#b7c9e8"), ("CYAN", "#5ec4e8"), ("ICE", "#8fe3ff"),
           ("EMERALD", "#63c99a"), ("AMBER", "#e6b96d"), ("CORAL", "#f17d83"),
           ("LAVENDER", "#c2a8e8"))


def qcol(h: str, a: int = 255) -> QColor:
    c = QColor(h); c.setAlpha(a); return c


def rgba_css(col, alpha: float) -> str:
    """An `rgba(r, g, b, a)` string for Qt stylesheets, from a hex or QColor."""
    c = col if isinstance(col, QColor) else QColor(str(col))
    a = int(round(max(0.0, min(1.0, float(alpha))) * 255))
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {a})"

