"""gui/blackboard.py — Ultra-responsive Note3 & SenseEDGE 2.0–inspired Smart Blackboard.

Key upgrades for real classroom touchscreen panels (zero hardcoded hex literals):
- **Zero-lag cached rendering**: Static background (``_bg_pm``) and committed page
  layer (``_layer_pm``) are cached as offscreen pixmaps. Active strokes paint only
  the incremental dirty rectangle with velocity-tapered ink — sub-millisecond feel
  even on low-power CPUs.
- **Veridic's live animated handwriting**: AI notes/solutions are written live
  character-by-character in an authentic installed handwriting font (Ink Free /
  Segoe Print / Segoe Script) with a gliding stylus nib and soft glow.
- **Note3 classroom toolkit**: Multi-touch pinch/pan, 11+ backgrounds + custom color
  & image, in-app Web Image Browser, PDF slide import/annotation, draggable Screen
  Cover / Reveal Shade, movable Spotlight, live Navigation Minimap, Subject Toolkits
  (Math, Physics, Chemistry, English), Magic Pen shape snapping, Laser pointer,
  Period Timer, Back-row Big mode, 60 s autosave, PNG/PDF export & AI context.
"""
from __future__ import annotations

import copy
import json
import math
import os
import random
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QBuffer, QEvent, QIODevice, QPointF, QRect, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontDatabase,
    QFontMetricsF,
    QImage,
    QPageLayout,
    QPageSize,
    QPainter,
    QPainterPath,
    QPdfWriter,
    QPen,
    QPixmap,
    QPointingDevice,
    QPolygonF,
    QRegion,
    QTabletEvent,
)
from PyQt6.QtWidgets import (
    QApplication,
    QColorDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from core.board_store import (
    delete_lesson,
    lesson_folder,
    list_lessons,
    load_lesson,
    new_lesson_id,
    pdf_filename,
    save_lesson,
    update_lesson_summary,
)
from gui.board_browser import BoardImageBrowser
from gui.board_instruments import BoardInstruments, PX_PER_CM
from gui.math_text import (
    draw_math_line,
    find_substring_rect,
    layout_math_line,
    split_math_wrap_tokens,
)
from gui.period_card import (
    PeriodOpeningCard,
    WarmupTimerBar,
    build_period_greeting,
    pick_warmup_for_brief,
)
from gui.board_templates import BOARD_BACKGROUNDS, build_template, subject_kits
from gui.icons import paint_icon
from gui.style import btn_css, input_css, px_font, scroll_css, slider_css
from gui.theme import C, qcol
from gui.workspace import PillActionButton

_CANVAS_W = 1600.0
_CANVAS_H = 900.0
_MIN_ZOOM = 0.15
_MAX_ZOOM = 5.0

_PREFERRED_HW_FONTS = (
    "Ink Free",
    "Segoe Print",
    "Lucida Handwriting",
    "Segoe Script",
    "Bradley Hand ITC",
    "Comic Sans MS",
)


_HW_FONT_FILES = (
    ("Ink Free", "Inkfree.ttf"),
    ("Segoe Print", "segoepr.ttf"),
    ("Lucida Handwriting", "LHANDW.TTF"),
    ("Segoe Script", "segoesc.ttf"),
)


def pick_handwriting_font(preferred: str = "") -> str:
    """Choose (and register if needed) the best natural handwriting font on this PC."""
    fams = set(QFontDatabase.families())
    if preferred and preferred in fams:
        return preferred
    for name in _PREFERRED_HW_FONTS:
        if name in fams:
            return name
    win_fonts = Path("C:/Windows/Fonts")
    if win_fonts.is_dir():
        for name, fname in _HW_FONT_FILES:
            fp = win_fonts / fname
            if fp.is_file():
                fid = QFontDatabase.addApplicationFont(str(fp))
                if fid >= 0:
                    loaded = QFontDatabase.applicationFontFamilies(fid)
                    if loaded:
                        return loaded[0]
    return QFont().defaultFamily() or QFont().family() or "Ink Free"


def available_handwriting_fonts() -> list[str]:
    fams = set(QFontDatabase.families())
    found = [n for n in _PREFERRED_HW_FONTS if n in fams]
    return found or [QFont().defaultFamily()]


def _clean_board_text(raw: str) -> tuple[str, set[str]]:
    """Strip markdown/HTML/emojis so board handwriting never prints raw ### or **.

    Returns ``(clean_text, heading_lines)`` where ``heading_lines`` holds exact
    lowercased strings that should be drawn as highlighted chalk subheadings.
    """
    headings: set[str] = set()
    out: list[str] = []
    prev_blank = False
    repl = (
        ("→", "->"), ("➔", "->"), ("±", "+/-"), ("≠", "!="),
        ("≥", ">="), ("≤", "<="), ("×", "x"), ("÷", "/"), ("√", "sqrt"),
        ("²", "^2"), ("³", "^3"), ("·", "*"), ("–", "-"), ("—", "-"),
    )
    for raw_ln in str(raw or "").replace("\r\n", "\n").splitlines():
        s = raw_ln.strip()
        if not s:
            if out and not prev_blank:
                out.append("")
                prev_blank = True
            continue
        prev_blank = False
        is_hdr = False
        if re.match(r"^#{1,6}\s+", s):
            is_hdr = True
            s = re.sub(r"^#{1,6}\s+", "", s).strip()
        if re.match(r"^\*{2}.+\*{2}:?$", s) and len(s) <= 68:
            is_hdr = True
        s = re.sub(r"</?[a-zA-Z][a-zA-Z0-9]*\b[^>]*>", "", s)
        s = re.sub(r"\*{1,3}([^*]+)\*{1,3}", r"\1", s)
        s = re.sub(r"__([^_]+)__", r"\1", s)
        s = s.replace("`", "")
        s = re.sub(r"^\s*\*\s+", "- ", s)
        s = re.sub(r"^\s*•\s+", "- ", s)
        for src, dst in repl:
            s = s.replace(src, dst)
        s = "".join(ch for ch in s if ord(ch) <= 0xFFFF and ch != "\ufe0f").strip()
        if not s:
            continue
        if not is_hdr and s.endswith(":") and len(s) <= 28 and "=" not in s and not s.lower().endswith(("as:", "is:", "are:", "by:")):
            is_hdr = True
        if is_hdr:
            headings.add(s.lower())
        out.append(s)
    while out and not out[-1]:
        out.pop()
    return "\n".join(out), headings


_SUP_RUN_RE = re.compile(
    r"(?<=\S)\^(?:\{([^}]+)\}|\(([^)]+)\)|([-+]?(?:\d+|[A-Za-z])))"
)
_SUP_SCALE = 0.64
_SUP_LIFT = 0.42


def _parse_math_runs(text: str) -> list[tuple[int, int, str, bool]]:
    """Split text into ``(raw_start, raw_end, display_text, is_sup)`` runs.

    Preserves ``^`` in stored strings (for laser cues, tests, and quiz grounding)
    while letting layout and painting draw exponents cleanly above the base.
    """
    s = str(text or "")
    if "^" not in s:
        return [(0, len(s), s, False)] if s else []
    runs: list[tuple[int, int, str, bool]] = []
    pos = 0
    for m in _SUP_RUN_RE.finditer(s):
        start, end = m.span()
        if start > pos:
            runs.append((pos, start, s[pos:start], False))
        exp_txt = next(g for g in m.groups() if g is not None)
        runs.append((start, end, exp_txt, True))
        pos = end
    if pos < len(s):
        runs.append((pos, len(s), s[pos:], False))
    return runs


def _sup_font(base_font: QFont) -> QFont:
    f = QFont(base_font)
    base_px = base_font.pixelSize()
    if base_px <= 0:
        base_px = max(12, int(round(base_font.pointSizeF() * 1.33)))
    f.setPixelSize(max(10, int(round(base_px * _SUP_SCALE))))
    return f


def _measure_math_text(text: str, base_font: QFont) -> float:
    runs = _parse_math_runs(text)
    if not runs:
        return 0.0
    fm = QFontMetricsF(base_font)
    if not any(is_sup for _, _, _, is_sup in runs):
        return fm.horizontalAdvance(text)
    sfm = QFontMetricsF(_sup_font(base_font))
    return sum((sfm if is_sup else fm).horizontalAdvance(chunk) for _, _, chunk, is_sup in runs)


def _math_char_x(text: str, char_idx: int, base_font: QFont) -> float:
    """Exact horizontal advance inside ``text`` up to raw string index ``char_idx``."""
    if char_idx <= 0 or not text:
        return 0.0
    runs = _parse_math_runs(text)
    if not any(is_sup for _, _, _, is_sup in runs):
        return QFontMetricsF(base_font).horizontalAdvance(text[:char_idx])
    fm = QFontMetricsF(base_font)
    sfm = QFontMetricsF(_sup_font(base_font))
    x = 0.0
    for r_start, r_end, chunk, is_sup in runs:
        use_fm = sfm if is_sup else fm
        if char_idx >= r_end:
            x += use_fm.horizontalAdvance(chunk)
        elif char_idx <= r_start:
            break
        else:
            if is_sup:
                inner_offset = 2 if (r_end - r_start) > 1 and text[r_start + 1] in "{(" else 1
                sub_len = max(0, min(len(chunk), char_idx - (r_start + inner_offset)))
                x += use_fm.horizontalAdvance(chunk[:sub_len])
            else:
                x += use_fm.horizontalAdvance(chunk[:char_idx - r_start])
            break
    return x


def _draw_math_text(p: QPainter, x: float, baseline_y: float, text: str,
                    base_font: QFont, reveal_px: float | None = None) -> tuple[float, float]:
    """Paint ``text`` with lifted ``^`` superscripts; return ``(end_x, nib_y)``."""
    runs = _parse_math_runs(text)
    if not runs:
        return x, baseline_y
    base_px = base_font.pixelSize()
    if base_px <= 0:
        base_px = max(12, int(round(base_font.pointSizeF() * 1.33)))
    fm = QFontMetricsF(base_font)
    lift = base_px * _SUP_LIFT
    sup_f: QFont | None = None
    sfm: QFontMetricsF | None = None
    cx = x
    nib_y = baseline_y - fm.ascent() * 0.25
    for _, _, chunk, is_sup in runs:
        if is_sup:
            if sup_f is None:
                sup_f = _sup_font(base_font)
                sfm = QFontMetricsF(sup_f)
            p.setFont(sup_f)
            use_fm = sfm
            cy = baseline_y - lift
        else:
            p.setFont(base_font)
            use_fm = fm
            cy = baseline_y
        p.drawText(QPointF(cx, cy), chunk)
        w = use_fm.horizontalAdvance(chunk)
        if reveal_px is not None and (cx - x) <= reveal_px <= (cx - x + w):
            nib_y = cy - use_fm.ascent() * 0.26
        cx += w
    p.setFont(base_font)
    return cx, nib_y


def _wrap_board_lines(text: str, font_family: str, size: int, max_w: float,
                      headings: set[str] | None = None,
                      is_ai: bool = False) -> tuple[list[dict[str, Any]], float]:
    """Wrap clean text to ``max_w`` with organic wobble & dynamic math height; return ``(lines, total_h)``."""
    font = QFont(font_family)
    font.setPixelSize(max(16, int(size)))
    fm = QFontMetricsF(font)
    lh = fm.lineSpacing() * 1.18
    base_pad = max(4.0, lh - (fm.ascent() + fm.descent()))
    hdrs = headings or set()
    lines: list[dict[str, Any]] = []
    cur_y = 0.0
    paras = str(text or "").split("\n")

    def _push_line(txt: str, use_font: QFont, use_fm: QFontMetricsF,
                   is_t: bool, is_h: bool, is_title_para: bool) -> float:
        lay = layout_math_line(txt, use_font)
        asc = max(use_fm.ascent(), lay.ascent)
        desc = max(use_fm.descent(), lay.descent)
        seed = len(lines) * 1.73 + (ord(txt[0]) % 7) * 0.31
        lines.append({
            "text": txt,
            "y": cur_y + asc,
            "asc": asc,
            "desc": desc,
            "dx": math.sin(seed) * 1.4,
            "dy": math.cos(seed * 1.3) * 0.65,
            "adv": lay.width,
            "layout": lay,
            "is_title": is_t,
            "is_heading": is_h,
        })
        natural_h = asc + desc + base_pad
        min_h = lh * (1.30 if (is_t or is_h) else (1.12 if is_title_para else 1.0))
        return max(min_h, natural_h * (1.14 if (is_t or is_h) else 1.04))

    for p_idx, para in enumerate(paras):
        stripped = para.strip()
        if not stripped:
            cur_y += lh * 0.56
            continue
        is_title = bool(is_ai and p_idx == 0 and len(paras) > 1)
        is_heading = (not is_title) and (stripped.lower() in hdrs)
        words = split_math_wrap_tokens(stripped)
        line = ""
        first_chunk = True
        use_font = font
        use_fm = fm
        if is_title:
            tf = QFont(font)
            tf.setPixelSize(max(18, int(size * 1.12)))
            use_font = tf
            use_fm = QFontMetricsF(tf)
        for word in words:
            cand = word if not line else line + " " + word
            if line and layout_math_line(cand, use_font).width > max_w:
                cur_y += _push_line(line, use_font, use_fm, is_title and first_chunk, is_heading and first_chunk, is_title)
                line = word
                first_chunk = False
            else:
                line = cand
        if line:
            cur_y += _push_line(line, use_font, use_fm, is_title and first_chunk, is_heading and first_chunk, is_title)
    return lines, cur_y


def _smooth_stroke_points(pts: list[tuple[float, float]] | list[list[float]],
                          min_dist: float = 5.0, passes: int = 3) -> list[list[float]]:
    """Remove hand/mouse jitter while keeping sharp intentional corners (e.g. `{`, `7`, `>`)."""
    if len(pts) <= 2:
        return [[round(float(x), 2), round(float(y), 2)] for x, y in pts]

    # 1) Distance decimation to strip sub-pixel & tremor spikes
    clean: list[list[float]] = [[float(pts[0][0]), float(pts[0][1])]]
    for x, y in pts[1:-1]:
        fx, fy = float(x), float(y)
        if math.hypot(fx - clean[-1][0], fy - clean[-1][1]) >= min_dist:
            clean.append([fx, fy])
    clean.append([float(pts[-1][0]), float(pts[-1][1])])
    if len(clean) <= 2:
        return [[round(x, 2), round(y, 2)] for x, y in clean]

    # 2) Corner-preserving Laplacian smoothing (anchors genuine sharp cusps >= 82 deg!)
    cur = clean
    cos_corner = math.cos(math.radians(82.0))
    for _ in range(max(0, passes)):
        nxt = [cur[0]]
        for i in range(1, len(cur) - 1):
            ax, ay = cur[i][0] - cur[i - 1][0], cur[i][1] - cur[i - 1][1]
            bx, by = cur[i + 1][0] - cur[i][0], cur[i + 1][1] - cur[i][1]
            la, lb = math.hypot(ax, ay), math.hypot(bx, by)
            if la < 1e-4 or lb < 1e-4:
                nxt.append(cur[i])
                continue
            dot = max(-1.0, min(1.0, (ax * bx + ay * by) / (la * lb)))
            if dot < cos_corner:
                nxt.append(cur[i])
            else:
                nxt.append([
                    cur[i - 1][0] * 0.25 + cur[i][0] * 0.50 + cur[i + 1][0] * 0.25,
                    cur[i - 1][1] * 0.25 + cur[i][1] * 0.50 + cur[i + 1][1] * 0.25,
                ])
        nxt.append(cur[-1])
        cur = nxt
    return [[round(x, 2), round(y, 2)] for x, y in cur]


def _empty_page(title: str = "") -> dict[str, Any]:
    return {
        "title": title,
        "strokes": [],
        "shapes": [],
        "texts": [],
        "images": [],
        "ai_text": "",
        "bg_image": "",
        "is_detour": False,
    }


def _ink_palette() -> list[tuple[str, str]]:
    return [
        ("chalk", "TEXT"),
        ("blue", "PRI"),
        ("green", "GREEN"),
        ("amber", "AMB"),
        ("red", "RED"),
        ("accent", "ACC2"),
    ]


def _resolve_ink(token_or_name: str, bg_is_light: bool) -> QColor:
    key = str(token_or_name or "TEXT")
    mapping = {
        "chalk": C.TEXT,
        "blue": C.PRI,
        "green": C.GREEN,
        "amber": C.AMB,
        "red": C.RED,
        "accent": C.ACC2,
    }
    raw = mapping.get(key, getattr(C, key, C.TEXT))
    col = qcol(raw)
    if bg_is_light:
        if col.lightness() > 130:
            h, s, _v, a = col.getHsvF()
            col = QColor.fromHsvF(
                max(0.0, h),
                max(0.35, min(0.90, s * 1.35)) if s > 0.08 else 0.0,
                0.34 if s <= 0.08 else 0.46,
                a,
            )
        return col
    if col.lightness() < 55:
        return QColor.fromRgb(242, 244, 248)
    return col


def _bg_colors(mode: str, custom_rgb: tuple[int, int, int] | None = None) -> tuple[QColor, QColor, bool]:
    """Return (surface_color, guide_line_color, is_light) — zero hex literals."""
    m = str(mode or "chalk_green").lower()
    if m == "custom" and custom_rgb is not None:
        base = QColor.fromRgb(*custom_rgb)
        is_light = base.lightness() > 140
        delta = -26 if is_light else 26
        line = QColor.fromRgb(
            max(0, min(255, base.red() + delta)),
            max(0, min(255, base.green() + delta)),
            max(0, min(255, base.blue() + delta)),
        )
        return base, line, is_light
    if m == "chalk_green":
        return QColor.fromRgb(28, 62, 48), QColor.fromRgb(46, 86, 69), False
    if m == "slate":
        return QColor.fromRgb(32, 40, 52), QColor.fromRgb(52, 64, 80), False
    if m == "ivory":
        return QColor.fromRgb(250, 246, 236), QColor.fromRgb(218, 210, 194), True
    if m in ("white", "ruled", "english_4line", "grid", "dots", "music"):
        if m == "white":
            return QColor.fromRgb(250, 250, 252), QColor.fromRgb(214, 218, 228), True
        if m in ("ruled", "english_4line", "music"):
            return QColor.fromRgb(252, 250, 245), QColor.fromRgb(186, 204, 228), True
        return QColor.fromRgb(246, 248, 252), QColor.fromRgb(208, 216, 228), True
    # dark / graph
    base = qcol(C.BG)
    if base.lightness() > 140:
        base = QColor.fromRgb(20, 22, 26)
    line = QColor.fromRgb(
        min(255, base.red() + 28),
        min(255, base.green() + 30),
        min(255, base.blue() + 36),
    )
    return base, line, False


def recognize_shape(points: list[tuple[float, float]]) -> dict[str, Any] | None:
    """Classify a rough freehand stroke into a crisp geometric vector shape."""
    if len(points) < 6:
        return None
    xs = [pt[0] for pt in points]
    ys = [pt[1] for pt in points]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    w = max_x - min_x
    h = max_y - min_y
    if max(w, h) < 24.0:
        return None

    path_len = sum(
        math.hypot(points[i][0] - points[i - 1][0], points[i][1] - points[i - 1][1])
        for i in range(1, len(points))
    )
    if path_len < 1e-3:
        return None

    start, end = points[0], points[-1]
    direct = math.hypot(end[0] - start[0], end[1] - start[1])
    closed_dist = direct / max(w, h, 1.0)

    if direct / path_len > 0.88:
        return {"kind": "line", "x1": start[0], "y1": start[1], "x2": end[0], "y2": end[1]}
    if closed_dist > 0.42:
        return None

    cx = (min_x + max_x) / 2.0
    cy = (min_y + max_y) / 2.0
    rx = max(w / 2.0, 1.0)
    ry = max(h / 2.0, 1.0)

    # Ideal circle/ellipse radial std ≈ 0.0; rectangle ≈ 0.11.
    radii = [math.hypot((x - cx) / rx, (y - cy) / ry) for x, y in points]
    mean_r = sum(radii) / len(radii)
    std_r = math.sqrt(sum((rv - mean_r) ** 2 for rv in radii) / len(radii))
    if std_r < 0.075:
        aspect = min(w, h) / max(w, h, 1.0)
        if aspect > 0.78:
            rr = (rx + ry) / 2.0
            return {"kind": "circle", "x": cx - rr, "y": cy - rr, "w": rr * 2.0, "h": rr * 2.0}
        return {"kind": "ellipse", "x": min_x, "y": min_y, "w": w, "h": h}

    on_edge = sum(
        1 for x, y in points
        if min(abs(x - min_x), abs(x - max_x)) < max(8.0, w * 0.10)
        or min(abs(y - min_y), abs(y - max_y)) < max(8.0, h * 0.10)
    ) / len(points)
    if on_edge >= 0.82:
        return {"kind": "rect", "x": min_x, "y": min_y, "w": w, "h": h}

    step = max(2, len(points) // 16)
    sampled = points[::step]
    if len(sampled) >= 5:
        angles: list[float] = []
        for i in range(1, len(sampled) - 1):
            vx1, vy1 = sampled[i][0] - sampled[i - 1][0], sampled[i][1] - sampled[i - 1][1]
            vx2, vy2 = sampled[i + 1][0] - sampled[i][0], sampled[i + 1][1] - sampled[i][1]
            l1, l2 = math.hypot(vx1, vy1), math.hypot(vx2, vy2)
            if l1 < 6.0 or l2 < 6.0:
                continue
            dot = max(-1.0, min(1.0, (vx1 * vx2 + vy1 * vy2) / (l1 * l2)))
            if math.degrees(math.acos(dot)) > 42.0:
                angles.append(dot)
        if len(angles) in (2, 3) and min(w, h) / max(w, h, 1.0) > 0.50:
            return {"kind": "triangle", "x": min_x, "y": min_y, "w": w, "h": h}

    return {"kind": "rect", "x": min_x, "y": min_y, "w": w, "h": h}


class _BoardCanvas(QWidget):
    """Zero-lag cached interactive whiteboard with touch gestures & live AI handwriting."""

    changed = pyqtSignal()
    status_msg = pyqtSignal(str)
    hw_state_changed = pyqtSignal(bool)
    text_input_requested = pyqtSignal(float, float)
    zoom_changed = pyqtSignal(float)
    lasso_selected = pyqtSignal(object, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, False)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(320, 220)

        self.pages: list[dict[str, Any]] = [_empty_page("Page 1")]
        self.page_idx = 0
        self.undo_stacks: list[list[dict[str, Any]]] = [[]]
        self.redo_stacks: list[list[dict[str, Any]]] = [[]]

        self.tool = "pen"          # pen, chalk, marker, magic, highlighter, eraser, text, pan, laser
        self.ink = "chalk"
        self.stroke_width = 4.0
        self.bg_mode = "chalk_green"
        self.custom_bg_rgb: tuple[int, int, int] | None = None
        self.hw_font = pick_handwriting_font()
        self.big_class = False

        # Note3 presentation tools
        self.cover_on = False
        self.cover_y_frac = 0.50   # 0.08 .. 0.92 fraction of widget height revealed above shade
        self._dragging_cover = False
        self.spotlight_on = False
        self.spot_pos = QPointF(0.5, 0.45)  # normalized
        self.spot_r = 125.0
        self._dragging_spot = False
        self.show_minimap = False
        self._dragging_map = False

        # Pan / zoom, stylus & palm-rejection touch gesture state
        self.zoom = 1.0
        self.pan_x = 0.0
        self.pan_y = 0.0
        self._touch_dist0 = 0.0
        self._touch_zoom0 = 1.0
        self._touch_mid0 = QPointF()
        self._touch_pan0 = (0.0, 0.0)
        self._last_stylus_t = 0.0
        self._stylus_down = False
        self._stylus_erasing = False
        self._undo_pushed_for_active = False
        self._tap3_start_t = 0.0
        self._tap3_start_pts: list[QPointF] = []
        self._palm_reject_active = True
        self._palm_px_limit = 38.0
        self._rejected_palm_count = 0

        # Offscreen layer cache for zero-lag ink
        self._cache_pm: QPixmap | None = None
        self._cache_key: tuple | None = None
        self._cache_dirty = True
        self._pixmap_cache: dict[str, QPixmap] = {}

        # Active ink state
        self._active_pts: list[tuple[float, float, float]] = []  # (wx, wy, width_mult)
        self._last_pt_t = 0.0
        self._last_world = (0.0, 0.0)
        self._pan_start: QPointF | None = None
        self._pan_origin = (0.0, 0.0)
        self._drag_text_idx: int | None = None
        self._drag_offset = QPointF(0.0, 0.0)

        # Virtual Geometry Instruments (Ruler, Protractor, Compass) + magnetic snap state
        self.instruments = BoardInstruments()
        self._ruler_snap_edge: str | None = None
        self._ruler_snap_cm0 = 0.0
        self._ruler_snap_cm1 = 0.0
        self._ruler_snap_pt: tuple[float, float] | None = None

        # Lasso / Circle-to-Action state
        self._lasso_pts: list[tuple[float, float]] = []
        self._lasso_rect: QRectF | None = None

        # Split-Board Worked vs. Practice Mode state
        self.practice_mode = False
        self.practice_split_x = _CANVAS_W / 2.0
        self.practice_locked = True

        # Fading laser pointer (manual drag + AI-choreographed smooth pointer)
        self._laser_trail: list[tuple[float, float, float]] = []
        self._laser_tmr = QTimer(self)
        self._laser_tmr.setInterval(28)
        self._laser_tmr.timeout.connect(self._tick_laser)

        # AI virtual laser pointer state (synchronized with spoken explanation)
        self._page_targets: dict[int, list[dict[str, Any]]] = {}
        self._pending_laser_cues: list[dict[str, Any]] = []
        self._ai_laser_queue: list[dict[str, Any]] = []
        self._ai_laser_active = False
        self._ai_laser_paused = False
        self._ai_laser_pos = QPointF(800.0, 450.0)
        self._ai_laser_from = QPointF(800.0, 450.0)
        self._ai_laser_to = QPointF(800.0, 450.0)
        self._ai_laser_rect: QRectF | None = None
        self._ai_laser_mode = "point"   # point | circle | underline | box
        self._ai_laser_label = ""
        self._ai_laser_elapsed = 0.0
        self._ai_laser_glide_dur = 0.42
        self._ai_laser_hold_dur = 1.6
        self._ai_laser_last_t = 0.0
        self._ai_laser_trail: list[tuple[float, float, float]] = []
        self._ai_laser_tmr = QTimer(self)
        self._ai_laser_tmr.setInterval(16)
        self._ai_laser_tmr.timeout.connect(self._tick_ai_laser)
        self._on_hw_finished_cb = None
        self._speech_locked_laser = False
        self._sim_spec: dict[str, Any] | None = None

        # Live Veridic handwriting animation state (smooth ink-sweep, NOT character typing)
        self._hw_queue: list[dict[str, Any]] = []
        self._hw_active: dict[str, Any] | None = None
        self._hw_lines: list[dict[str, Any]] = []
        self._hw_total_px: float = 0.0
        self._hw_reveal_px: float = 0.0
        self._hw_pause: float = 0.0
        self._hw_last_line_idx: int = -1
        self._hw_dust: list[list[float]] = []  # [x, y, vx, vy, age, life]
        self._hw_last_t = 0.0
        self._hw_nib = QPointF(0.0, 0.0)
        self._hw_tmr = QTimer(self)
        self._hw_tmr.setInterval(16)
        self._hw_tmr.timeout.connect(self._tick_handwriting)

        # Live animated vector diagram queue (draws lines, arcs, curves & labels stroke-by-stroke!)
        self._diag_queue: list[tuple[str, dict[str, Any]]] = []
        self._diag_active: tuple[str, dict[str, Any]] | None = None
        self._diag_t: float = 0.0
        self._diag_dur: float = 0.25
        self._diag_last_t: float = 0.0
        self._diag_tmr = QTimer(self)
        self._diag_tmr.setInterval(16)
        self._diag_tmr.timeout.connect(self._tick_diagram)

    @property
    def page(self) -> dict[str, Any]:
        return self.pages[self.page_idx]

    def invalidate_cache(self) -> None:
        self._cache_dirty = True

    def _fit_transform(self) -> tuple[float, float, float]:
        W, H = max(1.0, self.width()), max(1.0, self.height())
        base = min(W / _CANVAS_W, H / _CANVAS_H)
        scale = base * self.zoom
        ox = (W - _CANVAS_W * scale) / 2.0 + self.pan_x
        oy = (H - _CANVAS_H * scale) / 2.0 + self.pan_y
        return scale, ox, oy

    def _to_world(self, pos: QPointF) -> tuple[float, float]:
        scale, ox, oy = self._fit_transform()
        return ((pos.x() - ox) / max(1e-4, scale), (pos.y() - oy) / max(1e-4, scale))

    def _to_screen(self, wx: float, wy: float) -> QPointF:
        scale, ox, oy = self._fit_transform()
        return QPointF(ox + wx * scale, oy + wy * scale)

    def visible_world_rect(self) -> QRectF:
        """Exact world-space rectangle currently visible inside the widget viewport."""
        W, H = max(1.0, float(self.width())), max(1.0, float(self.height()))
        scale, ox, oy = self._fit_transform()
        inv = 1.0 / max(1e-4, scale)
        return QRectF(-ox * inv, -oy * inv, W * inv, H * inv)

    def page_content_bounds(self, page: dict[str, Any] | None = None, pad: float = 64.0) -> QRectF:
        """Compute world-space bounds enclosing every stroke, shape, image, and note on a page."""
        pg = self.page if page is None else page
        xs: list[float] = []
        ys: list[float] = []

        if pg.get("bg_image"):
            xs.extend((0.0, _CANVAS_W))
            ys.extend((0.0, _CANVAS_H))

        for s in pg.get("strokes") or []:
            pts = s.get("pts") or []
            if not pts:
                continue
            bw = float(s.get("width", 4.0)) * (2.5 if s.get("brush") == "highlighter" else 1.0)
            for pt in pts:
                if len(pt) >= 2:
                    px, py = float(pt[0]), float(pt[1])
                    xs.extend((px - bw, px + bw))
                    ys.extend((py - bw, py + bw))

        for sh in pg.get("shapes") or []:
            kind = str(sh.get("kind") or "")
            if kind in ("line", "arrow"):
                xs.extend((float(sh.get("x1", 0.0)), float(sh.get("x2", 0.0))))
                ys.extend((float(sh.get("y1", 0.0)), float(sh.get("y2", 0.0))))
            else:
                sx, sy = float(sh.get("x", 0.0)), float(sh.get("y", 0.0))
                sw, sh_h = float(sh.get("w", 0.0)), float(sh.get("h", 0.0))
                xs.extend((sx, sx + sw))
                ys.extend((sy, sy + sh_h))

        for im in pg.get("images") or []:
            ix, iy = float(im.get("x", 0.0)), float(im.get("y", 0.0))
            iw, ih = float(im.get("w", 0.0)), float(im.get("h", 0.0))
            xs.extend((ix, ix + iw))
            ys.extend((iy, iy + ih))

        for it in pg.get("texts") or []:
            tx, ty = float(it.get("x", 0.0)), float(it.get("y", 0.0))
            tw = max(120.0, float(it.get("w", 320.0)))
            sz = float(it.get("size", 24.0))
            raw = str(it.get("text") or "")
            lines = max(1, len(raw.splitlines()))
            th = max(sz * 1.6, lines * sz * 1.55 + 16.0)
            xs.extend((tx, tx + tw))
            ys.extend((ty, ty + th))

        for hw in pg.get("hw_regions") or []:
            hx, hy = float(hw.get("x", 0.0)), float(hw.get("y", 0.0))
            hw_w, hw_h = float(hw.get("w", 0.0)), float(hw.get("h", 0.0))
            xs.extend((hx, hx + hw_w))
            ys.extend((hy, hy + hw_h))

        if not xs or not ys:
            return QRectF(0.0, 0.0, _CANVAS_W, _CANVAS_H)

        min_x, max_x = min(xs) - pad, max(xs) + pad
        min_y, max_y = min(ys) - pad, max(ys) + pad
        w = max_x - min_x
        h = max_y - min_y
        # Keep comfortable framing so a single small equation isn't blown up to wall size.
        if w < 640.0:
            cx = (min_x + max_x) / 2.0
            min_x, max_x = cx - 320.0, cx + 320.0
            w = 640.0
        if h < 360.0:
            cy = (min_y + max_y) / 2.0
            min_y, max_y = cy - 180.0, cy + 180.0
            h = 360.0
        return QRectF(min_x, min_y, w, h)

    def _minimap_world_rect(self) -> QRectF:
        """Union of default origin region, page content, and current camera viewport."""
        base = QRectF(0.0, 0.0, _CANVAS_W, _CANVAS_H)
        content = self.page_content_bounds(self.page, pad=80.0)
        view = self.visible_world_rect()
        return base.united(content).united(view)

    def _push_undo(self) -> None:
        stack = self.undo_stacks[self.page_idx]
        stack.append(copy.deepcopy(self.page))
        if len(stack) > 40:
            del stack[0]
        self.redo_stacks[self.page_idx].clear()

    def undo(self) -> None:
        self.finish_handwriting()
        st = self.undo_stacks[self.page_idx]
        if not st:
            return
        self.redo_stacks[self.page_idx].append(copy.deepcopy(self.page))
        self.pages[self.page_idx] = st.pop()
        self.invalidate_cache()
        self.update()
        self.changed.emit()

    def redo(self) -> None:
        self.finish_handwriting()
        st = self.redo_stacks[self.page_idx]
        if not st:
            return
        self.undo_stacks[self.page_idx].append(copy.deepcopy(self.page))
        self.pages[self.page_idx] = st.pop()
        self.invalidate_cache()
        self.update()
        self.changed.emit()

    def clear_page(self) -> None:
        self.finish_handwriting()
        self.stop_laser()
        self._push_undo()
        title = self.page.get("title", "")
        is_detour = bool(self.page.get("is_detour", False))
        pg = _empty_page(title)
        pg["is_detour"] = is_detour
        self.pages[self.page_idx] = pg
        self._page_targets.pop(self.page_idx, None)
        self.invalidate_cache()
        self.update()
        self.changed.emit()

    def add_page(self, duplicate: bool = False, title: str = "", bg_image: str = "",
                 is_detour: bool = False) -> int:
        self.finish_handwriting()
        self.stop_laser()
        if duplicate:
            np_pg = copy.deepcopy(self.page)
            np_pg["title"] = title or f"Page {len(self.pages) + 1}"
        else:
            np_pg = _empty_page(title or f"Page {len(self.pages) + 1}")
        np_pg["is_detour"] = bool(is_detour)
        if bg_image:
            np_pg["bg_image"] = bg_image
        self.pages.append(np_pg)
        self.undo_stacks.append([])
        self.redo_stacks.append([])
        self.page_idx = len(self.pages) - 1
        self.invalidate_cache()
        self.update()
        self.changed.emit()
        return self.page_idx

    def set_page(self, idx: int) -> None:
        self.finish_handwriting()
        self.stop_laser()
        idx = max(0, min(len(self.pages) - 1, int(idx)))
        if idx != self.page_idx:
            self.page_idx = idx
            self.invalidate_cache()
            self.update()

    def reset_view(self) -> None:
        self.zoom = 1.0
        self.pan_x = 0.0
        self.pan_y = 0.0
        self.invalidate_cache()
        self.zoom_changed.emit(self.zoom)
        self.update()

    def fit_content(self) -> None:
        """Frame all written content cleanly inside the viewport (resets to 100% if empty)."""
        pg = self.page
        has_items = bool(
            pg.get("strokes") or pg.get("shapes") or pg.get("images") or pg.get("texts") or pg.get("bg_image")
        )
        if not has_items:
            self.reset_view()
            return
        bounds = self.page_content_bounds(pg, pad=72.0)
        W, H = max(1.0, float(self.width())), max(1.0, float(self.height()))
        base = min(W / _CANVAS_W, H / _CANVAS_H)
        target_scale = min(W / max(1.0, bounds.width()), H / max(1.0, bounds.height()))
        new_zoom = max(_MIN_ZOOM, min(2.0, target_scale / max(1e-4, base)))
        self.zoom = new_zoom
        eff_scale = base * self.zoom
        self.pan_x = _CANVAS_W * eff_scale / 2.0 - bounds.center().x() * eff_scale
        self.pan_y = _CANVAS_H * eff_scale / 2.0 - bounds.center().y() * eff_scale
        self.invalidate_cache()
        self.zoom_changed.emit(self.zoom)
        self.update()

    def zoom_by(self, factor: float) -> None:
        self.zoom = max(_MIN_ZOOM, min(_MAX_ZOOM, self.zoom * float(factor)))
        self.invalidate_cache()
        self.zoom_changed.emit(self.zoom)
        self.update()

    def apply_template(self, key: str) -> None:
        self.finish_handwriting()
        data = build_template(key)
        self._push_undo()
        self.page["shapes"].extend(data["shapes"])
        self.page["strokes"].extend(data["strokes"])
        for t in data["texts"]:
            t.setdefault("font", self.hw_font)
            self.page["texts"].append(t)
        self.invalidate_cache()
        self.update()
        self.changed.emit()

    def add_text_card(self, text: str, x: float = 90.0, y: float = 90.0,
                      size: int | None = None, color: str | None = None,
                      w: float = 760.0, is_ai: bool = False,
                      handwritten: bool = True, animate: bool = False,
                      headings: list[str] | None = None,
                      tilt: float | None = None) -> None:
        clean = str(text or "").strip()
        if not clean:
            return
        self._push_undo()
        fs = size if size is not None else (34 if self.big_class else 28)
        item = {
            "x": float(x),
            "y": float(y),
            "w": float(w),
            "size": int(fs),
            "color": color or ("chalk" if is_ai else self.ink),
            "text": clean,
            "is_ai": bool(is_ai),
            "handwritten": bool(handwritten),
            "font": self.hw_font,
            "headings": list(headings or []),
            "tilt": float(tilt) if tilt is not None else (round(random.uniform(-0.55, 0.55), 2) if handwritten else 0.0),
        }
        if is_ai:
            prev = str(self.page.get("ai_text") or "").strip()
            self.page["ai_text"] = (prev + "\n" + clean).strip() if prev else clean
        if animate:
            self._hw_queue.append(item)
            if self._hw_active is None:
                self._start_next_handwriting()
            return
        self.page["texts"].append(item)
        self._commit_text_to_cache(item)
        self.update()
        self.changed.emit()

    def _start_next_handwriting(self) -> None:
        if not self._hw_queue:
            self._hw_active = None
            self._hw_lines = []
            self._hw_dust.clear()
            self._hw_tmr.stop()
            self.hw_state_changed.emit(False)
            self._fire_pending_laser_cues()
            self.update()
            return
        self._hw_active = self._hw_queue.pop(0)
        it = self._hw_active
        hdrs = set(str(h).lower() for h in (it.get("headings") or []))
        self._hw_lines, _ = _wrap_board_lines(
            it.get("text", ""),
            str(it.get("font") or self.hw_font),
            int(it.get("size", 26)),
            float(it.get("w", 760.0)),
            headings=hdrs,
            is_ai=bool(it.get("is_ai")),
        )
        # Include a tiny underline sweep length after title/heading lines
        self._hw_total_px = sum(
            max(12.0, ln["adv"]) + (ln["adv"] * 0.35 if ln["is_title"] or ln["is_heading"] else 0.0)
            for ln in self._hw_lines
        )
        self._hw_reveal_px = 0.0
        self._hw_pause = 0.08
        self._hw_last_line_idx = 0
        self._hw_dust.clear()
        self._hw_last_t = time.perf_counter()
        self.hw_state_changed.emit(True)
        if not self._hw_tmr.isActive():
            self._hw_tmr.start()
        self.update()

    def add_diagram_spec(self, spec: dict[str, Any], animate: bool = True) -> None:
        """Queue a structured vector diagram (shapes, strokes, labels) to draw live in chalk."""
        shapes = list(spec.get("shapes") or [])
        strokes = list(spec.get("strokes") or [])
        texts = list(spec.get("texts") or [])
        if not (shapes or strokes or texts):
            return
        self._push_undo()
        title = str(spec.get("title") or "").strip()
        if title:
            prev = str(self.page.get("ai_text") or "").strip()
            self.page["ai_text"] = (prev + "\n" + title).strip() if prev else title
        if not animate:
            for sh in shapes:
                self.page["shapes"].append(dict(sh))
            for st in strokes:
                self.page["strokes"].append(dict(st))
            if title:
                self.page["texts"].append({
                    "text": title, "x": 68.0, "y": 46.0, "w": 1100.0,
                    "size": 30, "color": "amber", "handwritten": True,
                    "is_ai": True, "font": self.hw_font, "tilt": 0.0,
                    "headings": [title.lower()],
                })
            for tx in texts:
                it = dict(tx)
                it.setdefault("font", self.hw_font)
                it.setdefault("tilt", 0.0)
                self.page["texts"].append(it)
            self.invalidate_cache()
            self.update()
            self.changed.emit()
            return

        if title:
            self._diag_queue.append(("text", {
                "text": title, "x": 68.0, "y": 46.0, "w": 1100.0,
                "size": 30, "color": "amber", "handwritten": True,
                "is_ai": True, "font": self.hw_font, "tilt": 0.0,
                "headings": [title.lower()],
            }))
        for sh in shapes:
            self._diag_queue.append(("shape", dict(sh)))
        for st in strokes:
            self._diag_queue.append(("stroke", dict(st)))
        for tx in texts:
            it = dict(tx)
            it.setdefault("font", self.hw_font)
            it.setdefault("tilt", 0.0)
            self._diag_queue.append(("text", it))
        if self._diag_active is None:
            self._start_next_diagram()

    def _start_next_diagram(self) -> None:
        if not self._diag_queue:
            self._diag_active = None
            self._diag_tmr.stop()
            self._hw_dust.clear()
            if self._hw_active is None and not self._hw_queue:
                self.hw_state_changed.emit(False)
                self._fire_pending_laser_cues()
            elif self._hw_active is None and self._hw_queue:
                self._start_next_handwriting()
            self.update()
            return
        kind, obj = self._diag_queue.pop(0)
        self._diag_active = (kind, obj)
        self._diag_t = 0.0
        if kind == "shape":
            sk = obj.get("kind")
            if sk == "line":
                d = math.hypot(float(obj["x2"]) - float(obj["x1"]), float(obj["y2"]) - float(obj["y1"]))
                self._diag_dur = max(0.08, min(0.32, d / 1600.0))
            elif sk in ("circle", "ellipse"):
                r = max(float(obj["w"]), float(obj["h"]))
                self._diag_dur = max(0.14, min(0.45, r / 700.0))
            else:
                self._diag_dur = 0.28
        elif kind == "stroke":
            pts = obj.get("pts") or []
            self._diag_dur = max(0.18, min(0.65, len(pts) * 0.015))
        else:
            self._diag_dur = max(0.16, min(0.42, len(str(obj.get("text") or "")) * 0.014))
        self._diag_last_t = time.perf_counter()
        self.hw_state_changed.emit(True)
        if not self._diag_tmr.isActive():
            self._diag_tmr.start()
        self.update()

    def _commit_diag_item(self, kind: str, obj: dict[str, Any]) -> None:
        if kind == "shape":
            self.page["shapes"].append(obj)
            self._commit_shape_to_cache(obj)
        elif kind == "stroke":
            self.page["strokes"].append(obj)
            self._commit_stroke_to_cache(obj)
        else:
            self.page["texts"].append(obj)
            self._commit_text_to_cache(obj)

    def _tick_diagram(self) -> None:
        if self._diag_active is None:
            self._diag_tmr.stop()
            return
        now = time.perf_counter()
        dt = min(0.06, max(0.001, now - self._diag_last_t))
        self._diag_last_t = now
        alive: list[list[float]] = []
        for d in self._hw_dust:
            d[0] += d[2] * dt
            d[1] += d[3] * dt
            d[3] += 48.0 * dt
            d[4] += dt
            if d[4] < d[5]:
                alive.append(d)
        self._hw_dust = alive
        self._diag_t = min(1.0, self._diag_t + dt / max(0.05, self._diag_dur))
        if self._diag_t >= 1.0:
            kind, obj = self._diag_active
            self._commit_diag_item(kind, obj)
            self._diag_active = None
            self.changed.emit()
            self._start_next_diagram()
            return
        self.update()

    def finish_handwriting(self) -> None:
        """Immediately finish any running Veridic handwriting or diagram animation."""
        changed = False
        if self._diag_active is not None:
            self._commit_diag_item(*self._diag_active)
            self._diag_active = None
            changed = True
        while self._diag_queue:
            self._commit_diag_item(*self._diag_queue.pop(0))
            changed = True
        if self._diag_tmr.isActive():
            self._diag_tmr.stop()
        if self._hw_active is not None:
            self.page["texts"].append(self._hw_active)
            self._commit_text_to_cache(self._hw_active)
            self._hw_active = None
            self._hw_lines = []
            self._hw_dust.clear()
            changed = True
        while self._hw_queue:
            it = self._hw_queue.pop(0)
            self.page["texts"].append(it)
            self._commit_text_to_cache(it)
            changed = True
        if self._hw_tmr.isActive():
            self._hw_tmr.stop()
        if changed:
            self.hw_state_changed.emit(False)
            self._fire_pending_laser_cues()
            self.update()
            self.changed.emit()

    def _tick_handwriting(self) -> None:
        if self._hw_active is None:
            self._hw_tmr.stop()
            return
        now = time.perf_counter()
        dt = min(0.06, max(0.001, now - self._hw_last_t))
        self._hw_last_t = now

        # Update fading chalk dust motes
        alive_dust: list[list[float]] = []
        for d in self._hw_dust:
            d[0] += d[2] * dt
            d[1] += d[3] * dt
            d[3] += 48.0 * dt  # gentle gravity
            d[4] += dt
            if d[4] < d[5]:
                alive_dust.append(d)
        self._hw_dust = alive_dust

        if self._hw_pause > 0.0:
            self._hw_pause = max(0.0, self._hw_pause - dt)
            self.update()
            return

        # Natural readable ink-flow speed (scales gently so long derivations stay brisk ~10-18s/column)
        total = max(1.0, self._hw_total_px)
        px_per_sec = max(290.0, min(580.0, total / 11.5))
        # Subtle organic hand pacing modulation
        wobble_speed = 0.88 + 0.24 * math.sin(now * 9.3)
        self._hw_reveal_px = min(total, self._hw_reveal_px + dt * px_per_sec * wobble_speed)

        # Micro-pause when jumping to a new line (like lifting chalk to start the next line)
        acc = 0.0
        cur_idx = len(self._hw_lines) - 1
        for i, ln in enumerate(self._hw_lines):
            seg = max(12.0, ln["adv"]) + (ln["adv"] * 0.35 if ln["is_title"] or ln["is_heading"] else 0.0)
            if self._hw_reveal_px < acc + seg:
                cur_idx = i
                break
            acc += seg
        if cur_idx > self._hw_last_line_idx:
            self._hw_last_line_idx = cur_idx
            self._hw_pause = 0.13

        if self._hw_reveal_px >= total:
            done = self._hw_active
            self.page["texts"].append(done)
            self._commit_text_to_cache(done)
            self._hw_active = None
            self._hw_lines = []
            self._hw_dust.clear()
            self.changed.emit()
            self._start_next_handwriting()
            return
        self.update()

    def add_image(self, path: str, as_bg: bool = False) -> bool:
        p = Path(path)
        if not p.is_file():
            return False
        pm = QPixmap(str(p))
        if pm.isNull():
            return False
        self._push_undo()
        self._pixmap_cache[str(p)] = pm
        if as_bg:
            self.page["bg_image"] = str(p)
        else:
            max_w, max_h = 860.0, 580.0
            scale = min(1.0, max_w / max(1, pm.width()), max_h / max(1, pm.height()))
            w, h = pm.width() * scale, pm.height() * scale
            self.page["images"].append({
                "path": str(p),
                "x": (_CANVAS_W - w) / 2.0,
                "y": (_CANVAS_H - h) / 2.0,
                "w": w,
                "h": h,
            })
        self.invalidate_cache()
        self.update()
        self.changed.emit()
        return True

    def _erase_at(self, wx: float, wy: float) -> bool:
        hit_r = max(20.0, self.stroke_width * 4.5)
        removed = False
        pg = self.page
        kept_strokes = [
            s for s in pg["strokes"]
            if not any(math.hypot(px - wx, py - wy) <= hit_r for px, py in (s.get("pts") or []))
        ]
        if len(kept_strokes) != len(pg["strokes"]):
            pg["strokes"] = kept_strokes
            removed = True

        kept_shapes = []
        for sh in pg["shapes"]:
            if sh["kind"] == "line":
                cx, cy = (sh["x1"] + sh["x2"]) / 2.0, (sh["y1"] + sh["y2"]) / 2.0
                if math.hypot(cx - wx, cy - wy) <= hit_r * 2.2:
                    removed = True
                    continue
            else:
                r = QRectF(sh["x"], sh["y"], sh["w"], sh["h"]).adjusted(-hit_r, -hit_r, hit_r, hit_r)
                if r.contains(wx, wy):
                    removed = True
                    continue
            kept_shapes.append(sh)
        pg["shapes"] = kept_shapes

        kept_texts = []
        for item in pg["texts"]:
            r = QRectF(item["x"], item["y"], item.get("w", 480.0), max(54.0, len(item["text"].splitlines()) * item.get("size", 28) * 1.5))
            if r.contains(wx, wy):
                removed = True
                continue
            kept_texts.append(item)
        pg["texts"] = kept_texts
        if removed:
            self.invalidate_cache()
        return removed

    def _hit_text_card(self, wx: float, wy: float) -> int | None:
        for i in range(len(self.page["texts"]) - 1, -1, -1):
            it = self.page["texts"][i]
            r = QRectF(it["x"], it["y"], it.get("w", 460.0), max(64.0, len(it["text"].splitlines()) * it.get("size", 28) * 1.5 + 28.0))
            if r.contains(wx, wy):
                return i
        return None

    def _minimap_rect(self) -> QRectF:
        mw, mh = 188.0, 106.0
        return QRectF(self.width() - mw - 14.0, self.height() - mh - 14.0, mw, mh)

    def _tick_laser(self) -> None:
        now = time.monotonic()
        self._laser_trail = [pt for pt in self._laser_trail if now - pt[2] < 0.72]
        if not self._laser_trail:
            self._laser_tmr.stop()
        self.update()

    # ── AI Virtual Laser Pointer & Exact Text/Symbol Target Index ────────────
    @staticmethod
    def _norm_math(s: str) -> str:
        t = str(s or "").lower()
        for src, dst in (
            ("±", "+/-"), ("≠", "!="), ("≥", ">="), ("≤", "<="),
            ("×", "*"), ("÷", "/"), ("√", "sqrt"), ("²", "^2"),
            ("³", "^3"), ("·", "*"), ("–", "-"), ("—", "-"),
        ):
            t = t.replace(src, dst)
        return re.sub(r"\s+", " ", t).strip()

    def _rebuild_page_targets(self, page_idx: int | None = None) -> list[dict[str, Any]]:
        """Compute exact world-space bounding rects for every line on `page_idx`."""
        idx = self.page_idx if page_idx is None else int(page_idx)
        if not (0 <= idx < len(self.pages)):
            return []
        pg = self.pages[idx]
        spans: list[dict[str, Any]] = []
        for it in pg.get("texts") or []:
            x, y = float(it.get("x", 72)), float(it.get("y", 64))
            w = float(it.get("w", 760))
            size = int(it.get("size", 26))
            font_fam = str(it.get("font") or self.hw_font)
            hdrs = set(str(h).lower() for h in (it.get("headings") or []))
            lines, _ = _wrap_board_lines(
                str(it.get("text") or ""),
                font_fam, size, w,
                headings=hdrs,
                is_ai=bool(it.get("is_ai")),
            )
            for ln in lines:
                use_sz = max(18, int(size * 1.12)) if ln.get("is_title") else max(16, size)
                fnt = QFont(font_fam) if it.get("handwritten", True) else px_font(use_sz, QFont.Weight.Medium)
                fnt.setPixelSize(use_sz)
                fm = QFontMetricsF(fnt)
                lx = x + float(ln["dx"])
                ly = y + float(ln["y"]) + float(ln["dy"])
                asc = float(ln.get("asc", fm.ascent()))
                desc = float(ln.get("desc", fm.descent()))
                top = ly - asc
                h = max(18.0, asc + desc)
                rect = QRectF(lx, top, max(12.0, float(ln["adv"])), h)
                spans.append({
                    "text": str(ln["text"]),
                    "norm": self._norm_math(ln["text"]),
                    "lx": lx,
                    "ly": ly,
                    "top": top,
                    "h": h,
                    "rect": rect,
                    "layout": ln.get("layout"),
                    "font_fam": font_fam,
                    "handwritten": bool(it.get("handwritten", True)),
                    "size": use_sz,
                    "is_formula": ("=" in str(ln["text"]) or "^" in str(ln["text"]) or "sqrt" in str(ln["text"]) or "_" in str(ln["text"])),
                })
        self._page_targets[idx] = spans
        return spans

    def find_target_rect(self, query: str) -> QRectF | None:
        """Locate the exact world-space rectangle for a word, symbol, equation, or line."""
        raw_q = str(query or "").strip()
        if not raw_q:
            return None
        q_norm = self._norm_math(raw_q)
        spans = self._rebuild_page_targets(self.page_idx)
        if not spans:
            return None

        # Prefer exact substring matches, ranking equation lines first when target is short (e.g. "a", "b", "c", "ax^2").
        exact_hits: list[tuple[int, int, dict[str, Any], int, int]] = []
        for sp in spans:
            src_txt = sp["text"]
            src_low = src_txt.lower()
            pos = src_low.find(raw_q.lower())
            q_used = raw_q
            if pos < 0:
                pos = sp["norm"].find(q_norm)
                q_used = q_norm
                if pos < 0:
                    continue
                # Map approximate index back onto raw text if lengths match reasonably
                if len(sp["norm"]) == len(src_txt):
                    hit_str = src_txt[pos:pos + len(q_norm)]
                else:
                    hit_str = src_txt
                    pos = 0
            else:
                hit_str = src_txt[pos:pos + len(q_used)]
            # For 1-2 char symbols (e.g. "a", "c"), avoid matching inside ordinary prose words when a standalone or formula hit exists.
            word_boundary = 0
            if len(q_norm) <= 2 and q_norm.isalpha() and hit_str is not src_txt:
                left_ok = (pos == 0 or not src_txt[pos - 1].isalpha())
                right_ok = (pos + len(hit_str) >= len(src_txt) or not src_txt[pos + len(hit_str)].isalpha())
                if left_ok and right_ok:
                    word_boundary = 2
            formula_bonus = 3 if sp["is_formula"] else 0
            exact_hits.append((formula_bonus + word_boundary, -len(src_txt), sp, pos, len(hit_str)))

        if exact_hits:
            exact_hits.sort(key=lambda item: (item[0], item[1]), reverse=True)
            _, _, sp, pos, length = exact_hits[0]
            fnt = QFont(sp["font_fam"]) if sp["handwritten"] else px_font(sp["size"], QFont.Weight.Medium)
            fnt.setPixelSize(sp["size"])
            lay = sp.get("layout") or layout_math_line(sp["text"], fnt)
            sub_rect = find_substring_rect(lay, pos, pos + length)
            if sub_rect is not None:
                return QRectF(
                    sp["lx"] + sub_rect.x(),
                    sp["ly"] + sub_rect.y(),
                    max(14.0, sub_rect.width()),
                    max(18.0, sub_rect.height()),
                )
            x0 = _math_char_x(sp["text"], pos, fnt)
            x1 = _math_char_x(sp["text"], pos + length, fnt)
            px = sp["lx"] + x0
            pw = max(14.0, x1 - x0)
            return QRectF(px, sp["top"], pw, sp["h"])

        # Fallback: best token-overlap line
        q_tokens = set(re.findall(r"[a-z0-9^]+", q_norm))
        if not q_tokens:
            return None
        best_score = 0
        best_rect: QRectF | None = None
        for sp in spans:
            s_tokens = set(re.findall(r"[a-z0-9^]+", sp["norm"]))
            overlap = len(q_tokens & s_tokens)
            if overlap > best_score:
                best_score = overlap
                best_rect = sp["rect"]
        return best_rect if best_score > 0 else None

    def _fire_pending_laser_cues(self) -> None:
        if self._pending_laser_cues:
            cues = list(self._pending_laser_cues)
            self._pending_laser_cues.clear()
            if self._speech_locked_laser:
                # Highlight the anchor cue softly right after writing finishes, then
                # let live output transcripts drive every subsequent jump!
                first = cues[0]
                self.point_laser_at(
                    str(first["target"]),
                    mode=str(first.get("mode") or "underline"),
                    hold_ms=max(2600, int(first.get("hold_ms", 2000) or 2000)),
                    label=str(first.get("label") or ""),
                )
            else:
                self.run_laser_cues(cues, wait_for_writing=False)
        if callable(self._on_hw_finished_cb):
            try:
                cb = self._on_hw_finished_cb
                cb()
            except Exception:
                pass

    def set_simulation(self, spec: dict[str, Any] | None) -> None:
        """Render a live interactive math/optics simulation overlay without mutating page ink."""
        self._sim_spec = dict(spec) if isinstance(spec, dict) else None
        self.update()

    def pin_simulation(self) -> bool:
        """Commit the active live simulation permanently onto the current board page (for PDF export)."""
        if not isinstance(self._sim_spec, dict):
            return False
        spec = self._sim_spec
        self._push_undo()
        for sh in spec.get("shapes") or []:
            self.page["shapes"].append(dict(sh))
        for st in spec.get("strokes") or []:
            self.page["strokes"].append(dict(st))
        for tx in spec.get("texts") or []:
            it = dict(tx)
            it.setdefault("font", self.hw_font)
            it.setdefault("tilt", 0.0)
            self.page["texts"].append(it)
        title = str(spec.get("title") or "").strip()
        if title:
            prev = str(self.page.get("ai_text") or "").strip()
            self.page["ai_text"] = (prev + "\n" + title).strip() if prev else title
        self._sim_spec = None
        self.invalidate_cache()
        self.update()
        self.changed.emit()
        return True

    def point_laser_at(self, target: str | tuple[float, float], mode: str = "point",
                       hold_ms: int = 1600, label: str = "") -> bool:
        """Smoothly glide the virtual AI laser pointer to an exact term, equation, or point."""
        rect: QRectF | None = None
        if isinstance(target, (tuple, list)) and len(target) >= 2:
            tx, ty = float(target[0]), float(target[1])
            rect = QRectF(tx - 16.0, ty - 16.0, 32.0, 32.0)
        else:
            rect = self.find_target_rect(str(target))
            if rect is None:
                return False
        m = str(mode or "point").strip().lower()
        if m not in ("point", "circle", "underline", "box"):
            m = "point"
        cue = {
            "rect": rect,
            "mode": m,
            "hold_ms": max(500, min(6000, int(hold_ms or 1600))),
            "label": str(label or "")[:36],
        }
        self._ai_laser_queue = [cue]
        self._ai_laser_paused = False
        self._start_next_ai_laser()
        return True

    def run_laser_cues(self, cues: list[dict[str, Any]], wait_for_writing: bool = True,
                       speech_locked: bool = False) -> int:
        """Queue a synchronized sequence of laser-pointer cues for the current page."""
        clean = [dict(c) for c in (cues or []) if isinstance(c, dict) and c.get("target")]
        if not clean:
            return 0
        self._speech_locked_laser = bool(speech_locked)
        if wait_for_writing and (
            self._hw_active is not None or self._hw_queue
            or self._diag_active is not None or self._diag_queue
        ):
            self._pending_laser_cues = clean
            return len(clean)
        if self._speech_locked_laser:
            first = clean[0]
            self.point_laser_at(
                str(first["target"]),
                mode=str(first.get("mode") or "underline"),
                hold_ms=max(2600, int(first.get("hold_ms", 2000) or 2000)),
                label=str(first.get("label") or ""),
            )
            return len(clean)
        resolved: list[dict[str, Any]] = []
        for c in clean:
            rect = self.find_target_rect(str(c["target"]))
            if rect is None:
                continue
            mode = str(c.get("mode") or "point").strip().lower()
            if mode not in ("point", "circle", "underline", "box"):
                mode = "point"
            resolved.append({
                "rect": rect,
                "mode": mode,
                "hold_ms": max(600, min(6000, int(c.get("hold_ms", 1600) or 1600))),
                "label": str(c.get("label") or "")[:36],
            })
        if not resolved:
            return 0
        self._ai_laser_queue = resolved
        self._ai_laser_paused = False
        self._start_next_ai_laser()
        return len(resolved)

    def _start_next_ai_laser(self) -> None:
        if not self._ai_laser_queue:
            self._ai_laser_active = False
            self._ai_laser_rect = None
            self._ai_laser_label = ""
            self._ai_laser_tmr.stop()
            self.update()
            return
        cue = self._ai_laser_queue.pop(0)
        rect: QRectF = cue["rect"]
        self._ai_laser_mode = cue["mode"]
        self._ai_laser_label = cue["label"]
        self._ai_laser_rect = rect
        self._ai_laser_from = QPointF(self._ai_laser_pos) if self._ai_laser_active else QPointF(rect.left() - 90.0, rect.bottom() + 45.0)
        if self._ai_laser_mode == "underline":
            dest = QPointF(rect.left(), rect.bottom() + 5.0)
        elif self._ai_laser_mode == "circle":
            dest = QPointF(rect.right() + 6.0, rect.center().y())
        elif self._ai_laser_mode == "box":
            dest = QPointF(rect.left() - 6.0, rect.top() - 4.0)
        else:
            dest = QPointF(rect.center().x(), rect.bottom() + 3.0)
        self._ai_laser_to = dest
        if not self._ai_laser_active:
            self._ai_laser_pos = QPointF(self._ai_laser_from)
        dist = math.hypot(dest.x() - self._ai_laser_from.x(), dest.y() - self._ai_laser_from.y())
        self._ai_laser_glide_dur = max(0.24, min(0.65, dist / 1400.0))
        self._ai_laser_hold_dur = float(cue["hold_ms"]) / 1000.0
        self._ai_laser_elapsed = 0.0
        self._ai_laser_last_t = time.perf_counter()
        self._ai_laser_active = True
        if not self._ai_laser_tmr.isActive():
            self._ai_laser_tmr.start()
        self.update()

    def set_laser_paused(self, paused: bool) -> None:
        self._ai_laser_paused = bool(paused)
        self._ai_laser_last_t = time.perf_counter()
        self.update()

    def stop_laser(self) -> None:
        self._pending_laser_cues.clear()
        self._ai_laser_queue.clear()
        self._ai_laser_active = False
        self._ai_laser_paused = False
        self._ai_laser_rect = None
        self._ai_laser_label = ""
        self._ai_laser_trail.clear()
        if self._ai_laser_tmr.isActive():
            self._ai_laser_tmr.stop()
        self.update()

    def _tick_ai_laser(self) -> None:
        if not self._ai_laser_active:
            self._ai_laser_tmr.stop()
            return
        now = time.perf_counter()
        dt = min(0.06, max(0.001, now - self._ai_laser_last_t))
        self._ai_laser_last_t = now
        if self._ai_laser_paused:
            return
        self._ai_laser_elapsed += dt
        rect = self._ai_laser_rect
        if rect is None:
            self._start_next_ai_laser()
            return

        if self._ai_laser_elapsed <= self._ai_laser_glide_dur:
            u = max(0.0, min(1.0, self._ai_laser_elapsed / max(0.05, self._ai_laser_glide_dur)))
            # Smooth cubic ease-in-out glide like a real hand aiming a laser pointer
            e = u * u * (3.0 - 2.0 * u)
            px = self._ai_laser_from.x() + (self._ai_laser_to.x() - self._ai_laser_from.x()) * e
            py = self._ai_laser_from.y() + (self._ai_laser_to.y() - self._ai_laser_from.y()) * e
            self._ai_laser_pos = QPointF(px, py)
        else:
            ht = self._ai_laser_elapsed - self._ai_laser_glide_dur
            hf = max(0.0, min(1.0, ht / max(0.1, self._ai_laser_hold_dur)))
            if self._ai_laser_mode == "underline":
                sweep = min(1.0, hf * 1.45)
                px = rect.left() + rect.width() * sweep
                py = rect.bottom() + 5.0 + math.sin(sweep * math.pi) * 2.0
                self._ai_laser_pos = QPointF(px, py)
            elif self._ai_laser_mode == "circle":
                ang = hf * math.tau * 1.25
                rx = max(22.0, rect.width() * 0.56 + 10.0)
                ry = max(18.0, rect.height() * 0.62 + 8.0)
                self._ai_laser_pos = QPointF(
                    rect.center().x() + math.cos(ang) * rx,
                    rect.center().y() + math.sin(ang) * ry,
                )
            elif self._ai_laser_mode == "box":
                r_pad = rect.adjusted(-10.0, -5.0, 10.0, 6.0)
                per = min(1.0, hf * 1.35) * 4.0
                if per < 1.0:
                    self._ai_laser_pos = QPointF(r_pad.left() + r_pad.width() * per, r_pad.top())
                elif per < 2.0:
                    self._ai_laser_pos = QPointF(r_pad.right(), r_pad.top() + r_pad.height() * (per - 1.0))
                elif per < 3.0:
                    self._ai_laser_pos = QPointF(r_pad.right() - r_pad.width() * (per - 2.0), r_pad.bottom())
                else:
                    self._ai_laser_pos = QPointF(r_pad.left(), r_pad.bottom() - r_pad.height() * (per - 3.0))
            else:
                # Subtle human breathing hover right beneath the explained term
                self._ai_laser_pos = QPointF(
                    rect.center().x() + math.sin(ht * 5.2) * min(18.0, rect.width() * 0.25),
                    rect.bottom() + 4.0 + math.cos(ht * 6.8) * 2.5,
                )
            if ht >= self._ai_laser_hold_dur:
                self._start_next_ai_laser()
                return

        t_now = time.monotonic()
        self._ai_laser_trail.append((self._ai_laser_pos.x(), self._ai_laser_pos.y(), t_now))
        self._ai_laser_trail = [pt for pt in self._ai_laser_trail if t_now - pt[2] < 0.48]
        self.update()

    # ── Touch pinch-zoom, palm rejection, 3-finger Undo & Windows Ink stylus ─
    def _filter_finger_points(self, pts):
        """Drop palm-sized contact blobs so resting a hand on an IFP never scribbles."""
        if not self._palm_reject_active:
            return list(pts)
        clean = []
        for pt in pts:
            try:
                sz = pt.ellipseDiameters()
                if max(float(sz.width()), float(sz.height())) > self._palm_px_limit:
                    self._rejected_palm_count += 1
                    continue
            except Exception:
                pass
            clean.append(pt)
        return clean

    def _cancel_active_stroke(self) -> None:
        if self._active_pts:
            self._active_pts.clear()
            if self._undo_pushed_for_active and self.undo_stacks[self.page_idx]:
                # Drop the unused undo snapshot pushed on initial contact.
                self.undo_stacks[self.page_idx].pop()
            self._undo_pushed_for_active = False
            self.update()

    def _stylus_recent(self) -> bool:
        return self._stylus_down or (time.monotonic() - self._last_stylus_t) < 0.35

    def tabletEvent(self, ev: QTabletEvent) -> None:
        """Windows Ink / active-passive stylus input with real pressure & auto eraser tip."""
        pos = ev.position()
        wx, wy = self._to_world(pos)
        now_m = time.monotonic()
        self._last_stylus_t = now_m
        is_eraser = False
        try:
            is_eraser = ev.pointerType() == QPointingDevice.PointerType.Eraser
        except Exception:
            is_eraser = False
        pressure = max(0.25, min(1.5, float(ev.pressure() or 0.75)))
        wm = max(0.55, min(1.65, 0.55 + pressure * 0.75))

        if ev.type() == QEvent.Type.TabletPress:
            self._stylus_down = True
            self._stylus_erasing = is_eraser
            if self._ai_laser_active:
                self.set_laser_paused(True)
            if is_eraser or self.tool == "eraser":
                self._push_undo()
                if self._erase_at(wx, wy):
                    self.update()
                    self.changed.emit()
                ev.accept()
                return
            if self.tool == "laser":
                self._laser_trail.append((wx, wy, now_m))
                if not self._laser_tmr.isActive():
                    self._laser_tmr.start()
                self.update()
                ev.accept()
                return
            self._push_undo()
            self._undo_pushed_for_active = True
            self._active_pts = [(wx, wy, wm)]
            self._last_pt_t = time.perf_counter()
            self._last_world = (wx, wy)
            self._update_segment_rect(wx, wy, wx, wy)
            ev.accept()
            return

        if ev.type() == QEvent.Type.TabletMove:
            if not self._stylus_down:
                ev.accept()
                return
            if self._stylus_erasing or self.tool == "eraser":
                if self._erase_at(wx, wy):
                    self.update()
                    self.changed.emit()
                ev.accept()
                return
            if self.tool == "laser":
                self._laser_trail.append((wx, wy, now_m))
                if not self._laser_tmr.isActive():
                    self._laser_tmr.start()
                self.update()
                ev.accept()
                return
            if self._active_pts:
                lx, ly = self._last_world
                if math.hypot(wx - lx, wy - ly) >= 1.4:
                    self._active_pts.append((wx, wy, wm))
                    self._last_world = (wx, wy)
                    self._last_pt_t = time.perf_counter()
                    self._update_segment_rect(lx, ly, wx, wy)
            ev.accept()
            return

        if ev.type() == QEvent.Type.TabletRelease:
            self._stylus_down = False
            was_erasing = self._stylus_erasing
            self._stylus_erasing = False
            if was_erasing or self.tool == "eraser" or self.tool == "laser":
                ev.accept()
                return
            self._undo_pushed_for_active = False
            self._commit_active_stroke()
            ev.accept()
            return

        super().tabletEvent(ev)

    def event(self, ev):
        if ev.type() in (QEvent.Type.TouchBegin, QEvent.Type.TouchUpdate, QEvent.Type.TouchEnd):
            if self._stylus_recent():
                # Active pen is touching glass — suppress palm/hand touches completely!
                self._rejected_palm_count += 1
                ev.accept()
                return True
            raw_pts = ev.points()
            pts = self._filter_finger_points(raw_pts)
            # 4+ contacts = forearm/palm resting on smart board -> reject safely
            if len(pts) >= 4 or (len(raw_pts) > 0 and len(pts) == 0):
                self._cancel_active_stroke()
                ev.accept()
                return True
            # 3-finger quick tap = Undo! (classic classroom smart-board gesture)
            if len(pts) == 3:
                if ev.type() == QEvent.Type.TouchBegin or self._tap3_start_t <= 0.0:
                    self._cancel_active_stroke()
                    self._tap3_start_t = time.monotonic()
                    self._tap3_start_pts = [p.position() for p in pts]
                elif ev.type() == QEvent.Type.TouchEnd:
                    dt = time.monotonic() - self._tap3_start_t
                    drift = max(
                        (math.hypot(p.position().x() - s.x(), p.position().y() - s.y())
                         for p, s in zip(pts, self._tap3_start_pts)),
                        default=999.0,
                    )
                    self._tap3_start_t = 0.0
                    self._tap3_start_pts = []
                    if dt < 0.36 and drift < 30.0:
                        self.undo()
                        self.status_msg.emit("3-finger Undo")
                ev.accept()
                return True
            if len(pts) >= 2:
                p0, p1 = pts[0].position(), pts[1].position()
                dist = max(10.0, math.hypot(p1.x() - p0.x(), p1.y() - p0.y()))
                mid = QPointF((p0.x() + p1.x()) * 0.5, (p0.y() + p1.y()) * 0.5)
                if ev.type() == QEvent.Type.TouchBegin or self._touch_dist0 <= 0.0:
                    self._cancel_active_stroke()
                    self._touch_dist0 = dist
                    self._touch_zoom0 = self.zoom
                    self._touch_mid0 = mid
                    self._touch_pan0 = (self.pan_x, self.pan_y)
                else:
                    self.zoom = max(_MIN_ZOOM, min(_MAX_ZOOM, self._touch_zoom0 * (dist / self._touch_dist0)))
                    self.pan_x = self._touch_pan0[0] + (mid.x() - self._touch_mid0.x())
                    self.pan_y = self._touch_pan0[1] + (mid.y() - self._touch_mid0.y())
                    self.invalidate_cache()
                    self.zoom_changed.emit(self.zoom)
                    self.update()
                ev.accept()
                return True
            if ev.type() == QEvent.Type.TouchEnd:
                self._touch_dist0 = 0.0
                self._tap3_start_t = 0.0
        return super().event(ev)

    def _commit_active_stroke(self) -> None:
        if not self._active_pts:
            return
        pts = list(self._active_pts)
        self._active_pts.clear()
        self._undo_pushed_for_active = False
        raw_xy = [(x, y) for x, y, _ in pts]
        if self.tool == "magic":
            shape = recognize_shape(raw_xy)
            if shape is not None:
                shape["color"] = self.ink
                shape["width"] = max(2.0, self.stroke_width * (1.25 if self.big_class else 1.0))
                self.page["shapes"].append(shape)
                self._commit_shape_to_cache(shape)
                self.status_msg.emit(f"Magic Pen snapped {shape['kind']}.")
                self.update()
                self.changed.emit()
                return
        width = self.stroke_width * (1.3 if self.big_class else 1.0)
        brush = self.tool if self.tool in ("pen", "chalk", "marker", "highlighter") else "pen"
        if brush == "highlighter":
            width = max(20.0, width * 4.6)
        elif brush == "marker":
            width = max(7.0, width * 1.9)
        elif brush == "chalk":
            width = max(5.5, width * 1.45)
        avg_wm = sum(w for _, _, w in pts) / max(1, len(pts))
        smooth_xy = _smooth_stroke_points(raw_xy) if brush != "highlighter" else [[round(x, 2), round(y, 2)] for x, y in raw_xy]
        stroke = {
            "pts": smooth_xy,
            "color": self.ink,
            "width": round(width * avg_wm, 2),
            "alpha": 0.34 if brush == "highlighter" else (0.90 if brush == "chalk" else 1.0),
            "brush": brush,
        }
        self.page["strokes"].append(stroke)
        self._commit_stroke_to_cache(stroke)
        self.update()
        self.changed.emit()

    def mousePressEvent(self, ev) -> None:
        if self._stylus_recent():
            return
        pos = ev.position()
        # Allow tapping canvas to complete Veridic's handwriting immediately if desired.
        if self._hw_active is not None and ev.button() == Qt.MouseButton.RightButton:
            self.finish_handwriting()
            return

        # Draggable Screen Cover / Reveal Shade handle
        if self.cover_on:
            cy = self.height() * self.cover_y_frac
            if abs(pos.y() - cy) <= 22.0:
                self._dragging_cover = True
                self.setCursor(Qt.CursorShape.SplitVCursor)
                return
            if pos.y() > cy:
                return

        # Mini navigation map click-to-jump
        if self.show_minimap and self._minimap_rect().contains(pos):
            self._dragging_map = True
            self._jump_via_minimap(pos)
            return

        # Movable spotlight
        if self.spotlight_on and (self.tool == "pan" or ev.button() == Qt.MouseButton.LeftButton):
            sx, sy = self.spot_pos.x() * self.width(), self.spot_pos.y() * self.height()
            if math.hypot(pos.x() - sx, pos.y() - sy) <= self.spot_r + 24.0:
                self._dragging_spot = True
                self.spot_pos = QPointF(pos.x() / max(1.0, self.width()), pos.y() / max(1.0, self.height()))
                self.update()
                return

        # Priority 1: Dragging an active virtual geometry instrument (Ruler / Protractor / Compass)
        wx, wy = self._to_world(pos)
        if ev.button() == Qt.MouseButton.LeftButton and self.instruments.begin_drag(wx, wy):
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return

        if ev.button() == Qt.MouseButton.MiddleButton or self.tool == "pan":
            hit_t = self._hit_text_card(wx, wy) if ev.button() == Qt.MouseButton.LeftButton else None
            if hit_t is not None:
                self._push_undo()
                self._drag_text_idx = hit_t
                it = self.page["texts"][hit_t]
                self._drag_offset = QPointF(wx - it["x"], wy - it["y"])
                return
            self._pan_start = pos
            self._pan_origin = (self.pan_x, self.pan_y)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return

        if ev.button() != Qt.MouseButton.LeftButton:
            return

        if self.tool == "lasso":
            self._lasso_rect = None
            self._lasso_pts = [(wx, wy)]
            self.update()
            return

        # Dismiss lingering lasso selection when starting a fresh board action
        if self._lasso_rect is not None:
            self.clear_lasso()

        if self.tool == "text":
            self.text_input_requested.emit(wx, wy)
            return
        if self.tool == "laser":
            self._laser_trail.append((wx, wy, time.monotonic()))
            if not self._laser_tmr.isActive():
                self._laser_tmr.start()
            self.update()
            return

        # Protect the teacher's worked example on the left side during Split-Board Practice Mode
        if self.practice_mode and self.practice_locked and wx < self.practice_split_x:
            self.status_msg.emit("Worked example is locked — write in the right Try Zone!")
            return

        if self.tool == "eraser":
            if self._ai_laser_active:
                self.set_laser_paused(True)
            self._push_undo()
            if self._erase_at(wx, wy):
                self.update()
                self.changed.emit()
            return

        if self._ai_laser_active:
            self.set_laser_paused(True)
        # Magnetic ruler edge snapping for razor-straight lines
        self._ruler_snap_edge = None
        self._ruler_snap_pt = None
        if self.tool in ("pen", "chalk", "marker", "highlighter") and self.instruments.ruler.visible:
            scale, _ox, _oy = self._fit_transform()
            tol_w = max(18.0, 22.0 / max(0.25, scale))
            snapped = self.instruments.ruler.snap_point(wx, wy, tol_world=tol_w)
            if snapped is not None:
                sx, sy, cm, edge = snapped
                self._ruler_snap_edge = edge
                self._ruler_snap_cm0 = cm
                self._ruler_snap_cm1 = cm
                self._ruler_snap_pt = (sx, sy)
                wx, wy = sx, sy
        self._push_undo()
        self._undo_pushed_for_active = True
        self._active_pts = [(wx, wy, 1.0)]
        self._last_pt_t = time.perf_counter()
        self._last_world = (wx, wy)
        # Draw starting dot directly onto cache? Keep preview lightweight via dirty rect.
        self._update_segment_rect(wx, wy, wx, wy)

    def _jump_via_minimap(self, pos: QPointF) -> None:
        mr = self._minimap_rect().adjusted(6, 6, -6, -6)
        nx = max(0.0, min(1.0, (pos.x() - mr.x()) / max(1.0, mr.width())))
        ny = max(0.0, min(1.0, (pos.y() - mr.y()) / max(1.0, mr.height())))
        mrect = self._minimap_world_rect()
        target_wx = mrect.x() + nx * mrect.width()
        target_wy = mrect.y() + ny * mrect.height()
        scale, _ox, _oy = self._fit_transform()
        self.pan_x = _CANVAS_W * scale / 2.0 - target_wx * scale
        self.pan_y = _CANVAS_H * scale / 2.0 - target_wy * scale
        self.invalidate_cache()
        self.update()

    def _update_segment_rect(self, x0: float, y0: float, x1: float, y1: float) -> None:
        p0 = self._to_screen(x0, y0)
        p1 = self._to_screen(x1, y1)
        pad = max(24.0, self.stroke_width * (6.0 if self.tool == "highlighter" else 3.0))
        rect = QRectF(p0, p1).normalized().adjusted(-pad, -pad, pad, pad).toAlignedRect()
        self.update(rect)

    def mouseMoveEvent(self, ev) -> None:
        pos = ev.position()
        if self._dragging_cover:
            self.cover_y_frac = max(0.08, min(0.92, pos.y() / max(1.0, self.height())))
            self.update()
            return
        if self._dragging_map:
            self._jump_via_minimap(pos)
            return
        if self._dragging_spot:
            self.spot_pos = QPointF(
                max(0.05, min(0.95, pos.x() / max(1.0, self.width()))),
                max(0.05, min(0.95, pos.y() / max(1.0, self.height()))),
            )
            self.update()
            return
        if self._drag_text_idx is not None:
            wx, wy = self._to_world(pos)
            it = self.page["texts"][self._drag_text_idx]
            it["x"] = wx - self._drag_offset.x()
            it["y"] = wy - self._drag_offset.y()
            self.invalidate_cache()
            self.update()
            self.changed.emit()
            return
        if self._pan_start is not None:
            self.pan_x = self._pan_origin[0] + (pos.x() - self._pan_start.x())
            self.pan_y = self._pan_origin[1] + (pos.y() - self._pan_start.y())
            self.invalidate_cache()
            self.update()
            return
        wx, wy = self._to_world(pos)
        if self.instruments.drag_to(wx, wy):
            self.update()
            return
        if self.tool == "lasso" and self._lasso_pts and (ev.buttons() & Qt.MouseButton.LeftButton):
            lx, ly = self._lasso_pts[-1]
            if math.hypot(wx - lx, wy - ly) >= 3.0:
                self._lasso_pts.append((wx, wy))
                self.update()
            return
        if self.tool == "laser" and (ev.buttons() & Qt.MouseButton.LeftButton):
            self._laser_trail.append((wx, wy, time.monotonic()))
            if not self._laser_tmr.isActive():
                self._laser_tmr.start()
            self.update()
            return
        if self.tool == "eraser" and (ev.buttons() & Qt.MouseButton.LeftButton):
            if self.practice_mode and self.practice_locked and wx < self.practice_split_x:
                return
            if self._erase_at(wx, wy):
                self.update()
                self.changed.emit()
            return
        if self._active_pts:
            if self._ruler_snap_edge is not None and self.instruments.ruler.visible:
                sx, sy, cm = self.instruments.ruler.lock_to_edge(wx, wy, self._ruler_snap_edge)
                self._ruler_snap_cm1 = cm
                self._ruler_snap_pt = (sx, sy)
                p0 = self._active_pts[0]
                self._active_pts = [p0, (sx, sy, 1.0)]
                self._last_world = (sx, sy)
                self.update()
                return
            lx, ly = self._last_world
            dist = math.hypot(wx - lx, wy - ly)
            if dist >= 1.6:
                now = time.perf_counter()
                dt = max(0.002, now - self._last_pt_t)
                speed = dist / dt
                # Soft pen velocity taper (faster strokes thin subtly like real ink).
                if self.tool == "pen":
                    wm = max(0.62, min(1.22, 1.18 - speed / 2600.0))
                else:
                    wm = 1.0
                self._active_pts.append((wx, wy, wm))
                self._last_world = (wx, wy)
                self._last_pt_t = now
                self._update_segment_rect(lx, ly, wx, wy)

    def mouseReleaseEvent(self, _ev) -> None:
        if self.instruments.end_drag():
            self.setCursor(Qt.CursorShape.OpenHandCursor if self.tool == "pan" else Qt.CursorShape.CrossCursor)
            self.update()
            return
        if self._lasso_pts:
            pts = self._lasso_pts
            self._lasso_pts = []
            if len(pts) >= 3:
                xs = [pt[0] for pt in pts]
                ys = [pt[1] for pt in pts]
                pad = 22.0
                rect = QRectF(
                    min(xs) - pad, min(ys) - pad,
                    max(60.0, (max(xs) - min(xs)) + pad * 2.0),
                    max(50.0, (max(ys) - min(ys)) + pad * 2.0),
                )
                self._lasso_rect = rect
                sel_txt = self.extract_region_text(rect)
                self.lasso_selected.emit(rect, sel_txt)
            self.update()
            return
        if self._dragging_cover:
            self._dragging_cover = False
            self.setCursor(Qt.CursorShape.CrossCursor)
            return
        if self._dragging_map:
            self._dragging_map = False
            return
        if self._dragging_spot:
            self._dragging_spot = False
            return
        if self._drag_text_idx is not None:
            self._drag_text_idx = None
            return
        if self._pan_start is not None:
            self._pan_start = None
            self.setCursor(Qt.CursorShape.OpenHandCursor if self.tool == "pan" else Qt.CursorShape.CrossCursor)
            return
        if not self._active_pts:
            return
        self._ruler_snap_edge = None
        self._ruler_snap_pt = None
        self._commit_active_stroke()

    # ── Lasso, Homework tags, Geometry Instruments & Split-Board helpers ─────
    def clear_lasso(self) -> None:
        self._lasso_pts = []
        self._lasso_rect = None
        self.lasso_selected.emit(None, "")
        self.update()

    def extract_region_png(self, world_rect: QRectF, width: int = 1024, height: int = 640) -> bytes:
        rw, rh = max(1.0, world_rect.width()), max(1.0, world_rect.height())
        sc = min(width / rw, height / rh)
        iw = max(64, int(round(rw * sc)))
        ih = max(64, int(round(rh * sc)))
        img = QImage(iw, ih, QImage.Format.Format_ARGB32_Premultiplied)
        p = QPainter(img)
        if p.isActive():
            self.render_page_to(p, self.page, QRectF(0.0, 0.0, float(iw), float(ih)), world_rect=world_rect)
            p.end()
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        img.save(buf, "PNG")
        return bytes(buf.data())

    def extract_region_text(self, world_rect: QRectF) -> str:
        found: list[str] = []
        for it in self.page.get("texts") or []:
            tx, ty = float(it.get("x", 0.0)), float(it.get("y", 0.0))
            tw = float(it.get("w", 320.0))
            sz = float(it.get("size", 24.0))
            raw = str(it.get("text") or "").strip()
            th = max(sz * 1.6, len(raw.splitlines()) * sz * 1.55)
            box = QRectF(tx, ty, tw, th)
            if raw and box.intersects(world_rect):
                found.append(raw)
        return "\n".join(found).strip()

    def tag_hw_region(self, world_rect: QRectF, label: str = "HW") -> None:
        self._push_undo()
        regs = self.page.setdefault("hw_regions", [])
        regs.append({
            "x": float(world_rect.x()),
            "y": float(world_rect.y()),
            "w": float(world_rect.width()),
            "h": float(world_rect.height()),
            "label": str(label or "HW"),
        })
        self.invalidate_cache()
        self.update()
        self.changed.emit()

    def stamp_protractor_angle(self) -> bool:
        if not self.instruments.protractor.visible:
            return False
        self._push_undo()
        shapes, strokes, label = self.instruments.protractor.stamp_items()
        self.page["shapes"].extend(shapes)
        self.page["strokes"].extend(strokes)
        self.page["texts"].append(label)
        self.invalidate_cache()
        self.update()
        self.changed.emit()
        self.status_msg.emit(f"Stamped {self.instruments.protractor.ray_deg:.0f}° angle")
        return True

    def draw_compass_circle(self) -> bool:
        if not self.instruments.compass.visible:
            return False
        self._push_undo()
        w = self.stroke_width * (1.2 if self.big_class else 1.0)
        st = self.instruments.compass.build_circle_stroke(color=self.ink, width=w)
        self.page["strokes"].append(st)
        self._commit_stroke_to_cache(st)
        self.update()
        self.changed.emit()
        self.status_msg.emit(f"Drew {self.instruments.compass.radius / PX_PER_CM:.1f} cm circle")
        return True

    def set_practice_mode(self, enabled: bool) -> None:
        on = bool(enabled)
        self.practice_mode = on
        if on:
            vr = self.visible_world_rect()
            self.practice_split_x = vr.center().x()
            self.practice_locked = True
            self.page["practice_split_x"] = self.practice_split_x
        else:
            self.page.pop("practice_split_x", None)
        self.update()

    def clear_practice_right_zone(self) -> int:
        """Wipe only strokes, shapes, images, and text cards on the right Student Try Zone."""
        sx = float(self.practice_split_x)
        self._push_undo()
        removed = 0

        def _keep_stroke(s: dict[str, Any]) -> bool:
            nonlocal removed
            pts = s.get("pts") or []
            if not pts:
                return False
            avg_x = sum(float(pt[0]) for pt in pts) / len(pts)
            if avg_x >= sx:
                removed += 1
                return False
            return True

        def _keep_shape(sh: dict[str, Any]) -> bool:
            nonlocal removed
            if sh.get("kind") in ("line", "arrow"):
                cx = (float(sh.get("x1", 0.0)) + float(sh.get("x2", 0.0))) / 2.0
            else:
                cx = float(sh.get("x", 0.0)) + float(sh.get("w", 0.0)) / 2.0
            if cx >= sx:
                removed += 1
                return False
            return True

        def _keep_text(it: dict[str, Any]) -> bool:
            nonlocal removed
            cx = float(it.get("x", 0.0)) + float(it.get("w", 160.0)) * 0.25
            if cx >= sx:
                removed += 1
                return False
            return True

        self.page["strokes"] = [s for s in (self.page.get("strokes") or []) if _keep_stroke(s)]
        self.page["shapes"] = [sh for sh in (self.page.get("shapes") or []) if _keep_shape(sh)]
        self.page["texts"] = [it for it in (self.page.get("texts") or []) if _keep_text(it)]
        self.invalidate_cache()
        self.update()
        self.changed.emit()
        return removed

    def wheelEvent(self, ev) -> None:
        delta = ev.angleDelta().y()
        if delta == 0:
            return
        if self.spotlight_on:
            self.spot_r = max(55.0, min(320.0, self.spot_r + (18.0 if delta > 0 else -18.0)))
            self.update()
            return
        factor = 1.12 if delta > 0 else (1.0 / 1.12)
        new_zoom = max(_MIN_ZOOM, min(_MAX_ZOOM, self.zoom * factor))
        if abs(new_zoom - self.zoom) > 1e-3:
            # Anchor zoom directly under the cursor like Miro / Excalidraw / OneNote
            anchor = ev.position()
            wx, wy = self._to_world(anchor)
            self.zoom = new_zoom
            W, H = max(1.0, float(self.width())), max(1.0, float(self.height()))
            base = min(W / _CANVAS_W, H / _CANVAS_H)
            new_scale = base * self.zoom
            self.pan_x = anchor.x() - (W - _CANVAS_W * new_scale) / 2.0 - wx * new_scale
            self.pan_y = anchor.y() - (H - _CANVAS_H * new_scale) / 2.0 - wy * new_scale
            self.invalidate_cache()
            self.zoom_changed.emit(self.zoom)
            self.update()

    # ── Offscreen layer caching (True HiDPI Retina backing!) ────────────────
    def _ensure_cache(self) -> QPixmap:
        W, H = max(2, self.width()), max(2, self.height())
        try:
            dpr = max(1.0, min(2.5, float(self.devicePixelRatioF() or 1.0)))
        except Exception:
            dpr = 1.0
        key = (W, H, round(dpr, 2), self.page_idx, self.bg_mode, self.custom_bg_rgb,
               round(self.zoom, 3), round(self.pan_x, 1), round(self.pan_y, 1))
        if (not self._cache_dirty) and self._cache_pm is not None and self._cache_key == key:
            return self._cache_pm
        bg_c, _ln, _light = _bg_colors(self.bg_mode, self.custom_bg_rgb)
        pm = QPixmap(max(2, int(round(W * dpr))), max(2, int(round(H * dpr))))
        pm.setDevicePixelRatio(dpr)
        pm.fill(bg_c)
        p = QPainter(pm)
        if p.isActive():
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            wrect = self.visible_world_rect()
            self.render_page_to(p, self.page, QRectF(0.0, 0.0, float(W), float(H)), world_rect=wrect)
            p.end()
        self._cache_pm = pm
        self._cache_key = key
        self._cache_dirty = False
        return pm

    def _commit_stroke_to_cache(self, stroke: dict[str, Any]) -> None:
        if self._cache_dirty or self._cache_pm is None:
            return
        p = QPainter(self._cache_pm)
        if not p.isActive():
            self.invalidate_cache()
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        scale, ox, oy = self._fit_transform()
        p.translate(ox, oy)
        p.scale(scale, scale)
        _bg, _ln, is_light = _bg_colors(self.bg_mode, self.custom_bg_rgb)
        self._draw_stroke(p, stroke.get("pts") or [], stroke.get("color", "chalk"),
                          stroke.get("width", 4.0), stroke.get("alpha", 1.0), is_light,
                          brush=stroke.get("brush", "pen"))
        p.end()

    def _commit_shape_to_cache(self, shape: dict[str, Any]) -> None:
        if self._cache_dirty or self._cache_pm is None:
            return
        p = QPainter(self._cache_pm)
        if not p.isActive():
            self.invalidate_cache()
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        scale, ox, oy = self._fit_transform()
        p.translate(ox, oy)
        p.scale(scale, scale)
        _bg, _ln, is_light = _bg_colors(self.bg_mode, self.custom_bg_rgb)
        self._draw_shape(p, shape, is_light)
        p.end()

    def _commit_text_to_cache(self, item: dict[str, Any]) -> None:
        if self._cache_dirty or self._cache_pm is None:
            return
        p = QPainter(self._cache_pm)
        if not p.isActive():
            self.invalidate_cache()
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        scale, ox, oy = self._fit_transform()
        p.translate(ox, oy)
        p.scale(scale, scale)
        _bg, _ln, is_light = _bg_colors(self.bg_mode, self.custom_bg_rgb)
        self._draw_text_item(p, item, is_light)
        p.end()

    # ── Vector rendering primitives ──────────────────────────────────────────
    def _draw_background(self, p: QPainter, rect: QRectF, page: dict[str, Any]) -> tuple[QColor, QColor, bool]:
        bg_c, line_c, is_light = _bg_colors(self.bg_mode, self.custom_bg_rgb)
        p.fillRect(rect, bg_c)
        bg_img = str(page.get("bg_image") or "")
        if bg_img:
            pm = self._pixmap_cache.get(bg_img)
            if pm is None and Path(bg_img).is_file():
                pm = QPixmap(bg_img)
                if not pm.isNull():
                    self._pixmap_cache[bg_img] = pm
            if pm is not None and not pm.isNull():
                # Keep imported PDF slide crisp at the default 1600×900 region with infinite writable margins!
                slide_box = QRectF(0.0, 0.0, _CANVAS_W, _CANVAS_H)
                pw, ph = max(1.0, float(pm.width())), max(1.0, float(pm.height()))
                fit = min(slide_box.width() / pw, slide_box.height() / ph)
                dw, dh = pw * fit, ph * fit
                dx = slide_box.x() + (slide_box.width() - dw) / 2.0
                dy = slide_box.y() + (slide_box.height() - dh) / 2.0
                target = QRectF(dx, dy, dw, dh)
                p.save()
                p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
                p.drawPixmap(target, pm, QRectF(pm.rect()))
                p.setPen(QPen(qcol(C.BORDER), 1.0))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRect(target)
                p.restore()
                return bg_c, line_c, True

        # Infinite world-space pattern tiling — zero blank space at any zoom or pan!
        x0, y0, x1, y1 = rect.left(), rect.top(), rect.right(), rect.bottom()
        eff_scale = max(1e-4, abs(p.transform().m11()))

        if self.bg_mode == "ruled":
            step_y = 56.0
            while step_y * eff_scale < 12.0:
                step_y *= 2.0
            p.setPen(QPen(line_c, max(0.8, 1.2 / max(0.5, eff_scale))))
            y = math.floor((y0 - 72.0) / step_y) * step_y + 72.0
            while y <= y1 + step_y:
                p.drawLine(QPointF(x0, y), QPointF(x1, y))
                y += step_y
            if x0 <= 110.0 <= x1:
                margin_c = qcol(C.RED)
                margin_c.setAlphaF(0.32)
                p.setPen(QPen(margin_c, 1.6))
                p.drawLine(QPointF(110.0, y0), QPointF(110.0, y1))
        elif self.bg_mode == "english_4line":
            if 126.0 * eff_scale >= 18.0:
                blue_l = QColor.fromRgb(130, 168, 224)
                red_l = QColor.fromRgb(218, 128, 134)
                y = math.floor((y0 - 84.0) / 126.0) * 126.0 + 84.0
                while y <= y1 + 126.0:
                    p.setPen(QPen(red_l, 1.3))
                    p.drawLine(QPointF(x0, y), QPointF(x1, y))
                    p.setPen(QPen(blue_l, 1.1))
                    p.drawLine(QPointF(x0, y + 26.0), QPointF(x1, y + 26.0))
                    p.drawLine(QPointF(x0, y + 52.0), QPointF(x1, y + 52.0))
                    p.setPen(QPen(red_l, 1.3))
                    p.drawLine(QPointF(x0, y + 78.0), QPointF(x1, y + 78.0))
                    y += 126.0
        elif self.bg_mode in ("grid", "graph"):
            step = 50.0
            while step * eff_scale < 12.0:
                step *= 2.0
            p.setPen(QPen(line_c, 1.0))
            x = math.floor(x0 / step) * step
            while x <= x1 + step:
                p.drawLine(QPointF(x, y0), QPointF(x, y1))
                x += step
            y = math.floor(y0 / step) * step
            while y <= y1 + step:
                p.drawLine(QPointF(x0, y), QPointF(x1, y))
                y += step
            if self.bg_mode == "graph":
                axis_c = _resolve_ink("chalk", is_light)
                axis_c.setAlphaF(0.65)
                p.setPen(QPen(axis_c, 2.2))
                cx0, cy0 = _CANVAS_W / 2.0, _CANVAS_H / 2.0
                if y0 <= cy0 <= y1:
                    p.drawLine(QPointF(x0, cy0), QPointF(x1, cy0))
                if x0 <= cx0 <= x1:
                    p.drawLine(QPointF(cx0, y0), QPointF(cx0, y1))
        elif self.bg_mode == "dots":
            step = 40.0
            while step * eff_scale < 12.0:
                step *= 2.0
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(line_c))
            dot_r = max(1.6, min(3.2, 2.4 / max(0.35, min(1.0, eff_scale))))
            x = math.floor(x0 / step) * step
            y_start = math.floor(y0 / step) * step
            while x <= x1 + step:
                y = y_start
                while y <= y1 + step:
                    p.drawEllipse(QPointF(x, y), dot_r, dot_r)
                    y += step
                x += step
        elif self.bg_mode == "music":
            if 156.0 * eff_scale >= 22.0:
                p.setPen(QPen(QColor.fromRgb(140, 148, 166), 1.4))
                y = math.floor((y0 - 100.0) / 156.0) * 156.0 + 100.0
                while y <= y1 + 156.0:
                    for k in range(5):
                        p.drawLine(QPointF(x0, y + k * 18.0), QPointF(x1, y + k * 18.0))
                    y += 156.0
        return bg_c, line_c, is_light

    def _draw_stroke(self, p: QPainter, pts: list, color: str, width: float,
                     alpha: float, is_light: bool, brush: str = "pen") -> None:
        if not pts:
            return
        col = _resolve_ink(color, is_light)
        col.setAlphaF(max(0.05, min(1.0, float(alpha))))
        pen = QPen(col, float(width), Qt.PenStyle.SolidLine,
                   Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        if len(pts) == 1:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(col))
            rr = max(1.5, width / 2.0)
            p.drawEllipse(QPointF(pts[0][0], pts[0][1]), rr, rr)
            return
        path = QPainterPath()
        path.moveTo(pts[0][0], pts[0][1])
        for i in range(1, len(pts) - 1):
            mx = (pts[i][0] + pts[i + 1][0]) * 0.5
            my = (pts[i][1] + pts[i + 1][1]) * 0.5
            path.quadTo(pts[i][0], pts[i][1], mx, my)
        path.lineTo(pts[-1][0], pts[-1][1])
        if brush == "chalk":
            # Subtle powdery outer halo + crisp textured core like real blackboard chalk.
            halo = QColor(col.red(), col.green(), col.blue(), int(col.alpha() * 0.28))
            p.setPen(QPen(halo, float(width) * 1.45, Qt.PenStyle.SolidLine,
                          Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawPath(path)
            p.setPen(QPen(col, float(width) * 0.85, Qt.PenStyle.SolidLine,
                          Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawPath(path)
            return
        p.drawPath(path)

    def _draw_chalk_stick(self, p: QPainter, nib: QPointF, is_light: bool, emit_dust: bool = True) -> None:
        if emit_dust and len(self._hw_dust) < 22 and random.random() < 0.65:
            self._hw_dust.append([
                nib.x() + random.uniform(-2.0, 2.0),
                nib.y() + random.uniform(-1.5, 2.0),
                random.uniform(-22.0, 18.0),
                random.uniform(-18.0, 12.0),
                0.0,
                random.uniform(0.32, 0.65),
            ])
        dust_base = QColor.fromRgb(235, 240, 245) if not is_light else qcol(C.PRI)
        p.setPen(Qt.PenStyle.NoPen)
        for dx, dy, _vx, _vy, age, life in self._hw_dust:
            dc = QColor(dust_base)
            dc.setAlphaF(max(0.0, (1.0 - age / max(0.05, life)) * 0.55))
            p.setBrush(QBrush(dc))
            p.drawEllipse(QPointF(dx, dy), 2.1, 2.1)

        glow = qcol(C.PRI)
        glow.setAlphaF(0.28)
        p.setBrush(QBrush(glow))
        p.drawEllipse(nib, 14.0, 14.0)
        body_c = QColor.fromRgb(240, 244, 248) if not is_light else qcol(C.PRI)
        p.setPen(QPen(body_c, 7.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(nib, QPointF(nib.x() + 28.0, nib.y() - 40.0))
        grip_c = qcol(C.AMB)
        p.setPen(QPen(grip_c, 8.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
        p.drawLine(QPointF(nib.x() + 14.0, nib.y() - 20.0), QPointF(nib.x() + 24.0, nib.y() - 34.0))
        tip_c = QColor.fromRgb(255, 255, 255)
        p.setBrush(QBrush(tip_c))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(nib, 3.8, 3.8)

    def _draw_polyline_partial(self, p: QPainter, pts: list, t: float) -> QPointF | None:
        if len(pts) < 2:
            return None
        segs = len(pts) - 1
        pos = max(0.0, min(float(segs), t * segs))
        full = int(pos)
        frac = pos - full
        path = QPainterPath(QPointF(float(pts[0][0]), float(pts[0][1])))
        for i in range(1, min(len(pts), full + 1)):
            path.lineTo(QPointF(float(pts[i][0]), float(pts[i][1])))
        nib = QPointF(float(pts[min(full, segs)][0]), float(pts[min(full, segs)][1]))
        if full < segs and frac > 0.0:
            x0, y0 = float(pts[full][0]), float(pts[full][1])
            x1, y1 = float(pts[full + 1][0]), float(pts[full + 1][1])
            nx, ny = x0 + (x1 - x0) * frac, y0 + (y1 - y0) * frac
            path.lineTo(QPointF(nx, ny))
            nib = QPointF(nx, ny)
        p.drawPath(path)
        return nib

    def _draw_shape_partial(self, p: QPainter, sh: dict[str, Any], t: float, is_light: bool) -> QPointF | None:
        t = max(0.0, min(1.0, float(t)))
        col = _resolve_ink(sh.get("color", "chalk"), is_light)
        p.setPen(QPen(col, float(sh.get("width", 4.0)), Qt.PenStyle.SolidLine,
                      Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        k = sh.get("kind")
        if k == "line":
            x1, y1, x2, y2 = float(sh["x1"]), float(sh["y1"]), float(sh["x2"]), float(sh["y2"])
            nx, ny = x1 + (x2 - x1) * t, y1 + (y2 - y1) * t
            p.drawLine(QPointF(x1, y1), QPointF(nx, ny))
            return QPointF(nx, ny)
        if k in ("circle", "ellipse"):
            rx, ry, rw, rh = float(sh["x"]), float(sh["y"]), float(sh["w"]), float(sh["h"])
            p.drawArc(QRectF(rx, ry, rw, rh), 90 * 16, int(-360.0 * t * 16))
            ang = math.radians(90.0 - 360.0 * t)
            return QPointF(rx + rw / 2.0 + math.cos(ang) * (rw / 2.0),
                           ry + rh / 2.0 - math.sin(ang) * (rh / 2.0))
        if k == "rect":
            x, y, w, h = float(sh["x"]), float(sh["y"]), float(sh["w"]), float(sh["h"])
            return self._draw_polyline_partial(p, [(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)], t)
        if k == "triangle":
            x, y, w, h = float(sh["x"]), float(sh["y"]), float(sh["w"]), float(sh["h"])
            return self._draw_polyline_partial(p, [(x + w / 2.0, y), (x + w, y + h), (x, y + h), (x + w / 2.0, y)], t)
        return None

    def _draw_stroke_partial(self, p: QPainter, st: dict[str, Any], t: float, is_light: bool) -> QPointF | None:
        pts = st.get("pts") or []
        if len(pts) < 2:
            return None
        col = _resolve_ink(st.get("color", "blue"), is_light)
        col.setAlphaF(max(0.05, min(1.0, float(st.get("alpha", 1.0)))))
        p.setPen(QPen(col, float(st.get("width", 4.0)), Qt.PenStyle.SolidLine,
                      Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        return self._draw_polyline_partial(p, pts, t)

    def _draw_shape(self, p: QPainter, sh: dict[str, Any], is_light: bool) -> None:
        col = _resolve_ink(sh.get("color", "chalk"), is_light)
        pen = QPen(col, float(sh.get("width", 4.0)), Qt.PenStyle.SolidLine,
                   Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        k = sh.get("kind")
        if k == "line":
            p.drawLine(QPointF(sh["x1"], sh["y1"]), QPointF(sh["x2"], sh["y2"]))
        elif k == "rect":
            p.drawRoundedRect(QRectF(sh["x"], sh["y"], sh["w"], sh["h"]), 12.0, 12.0)
        elif k in ("circle", "ellipse"):
            p.drawEllipse(QRectF(sh["x"], sh["y"], sh["w"], sh["h"]))
        elif k == "triangle":
            x, y, w, h = sh["x"], sh["y"], sh["w"], sh["h"]
            tri = QPainterPath()
            tri.moveTo(x + w / 2.0, y)
            tri.lineTo(x + w, y + h)
            tri.lineTo(x, y + h)
            tri.closeSubpath()
            p.drawPath(tri)

    def _draw_text_item(self, p: QPainter, it: dict[str, Any], is_light: bool,
                        reveal_px: float | None = None) -> QPointF | None:
        """Render handwritten chalk notes with continuous ink-sweep reveal & organic wobble."""
        x, y = float(it.get("x", 72)), float(it.get("y", 64))
        w = float(it.get("w", 760))
        size = int(it.get("size", 26))
        full_text = str(it.get("text") or "")
        col = _resolve_ink(it.get("color", "chalk"), is_light)
        hdr_col = _resolve_ink("amber", is_light)
        title_col = _resolve_ink("amber", is_light)
        ul_col = _resolve_ink("blue", is_light)
        ul_col.setAlphaF(0.72)

        font_fam = str(it.get("font") or self.hw_font)
        if it.get("handwritten", True):
            font = QFont(font_fam)
            font.setPixelSize(max(16, size))
            font.setWeight(QFont.Weight.Normal)
        else:
            font = px_font(size, QFont.Weight.Medium)
        p.setFont(font)
        fm = QFontMetricsF(font)

        hdrs = set(str(h).lower() for h in (it.get("headings") or []))
        lines, _ = _wrap_board_lines(full_text, font_fam, size, w, headings=hdrs, is_ai=bool(it.get("is_ai")))

        tilt = float(it.get("tilt", 0.0)) if it.get("handwritten", True) else 0.0
        p.save()
        if abs(tilt) > 0.04:
            p.translate(x, y)
            p.rotate(tilt)
            p.translate(-x, -y)

        remaining = None if reveal_px is None else max(0.0, float(reveal_px))
        nib_pt: QPointF | None = None
        for ln in lines:
            ltext = ln["text"]
            lx = x + ln["dx"]
            ly = y + ln["y"] + ln["dy"]
            adv = max(12.0, ln["adv"])
            has_ul = bool(ln["is_title"] or ln["is_heading"])
            ul_budget = adv * 0.35 if has_ul else 0.0
            line_col = title_col if ln["is_title"] else (hdr_col if ln["is_heading"] else col)

            if ln["is_title"]:
                tf = QFont(font)
                tf.setPixelSize(max(18, int(size * 1.12)))
                use_font = tf
                use_fm = QFontMetricsF(tf)
            else:
                use_font = font
                use_fm = fm

            lay = ln.get("layout") or layout_math_line(ltext, use_font)
            line_asc = float(ln.get("asc", use_fm.ascent()))
            line_desc = float(ln.get("desc", use_fm.descent()))
            ul_y = ly + max(6.0, line_desc + 2.0)

            if remaining is None or remaining >= adv + ul_budget:
                p.setPen(QPen(line_col))
                draw_math_line(p, lx, ly, lay, use_font)
                if has_ul:
                    p.setPen(QPen(ul_col, 2.4 if ln["is_title"] else 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                    # Hand-drawn slight curve underline
                    up = QPainterPath(QPointF(lx, ul_y))
                    up.quadTo(QPointF(lx + ln["adv"] * 0.5, ul_y + 2.5), QPointF(lx + ln["adv"], ul_y - 1.5))
                    p.drawPath(up)
                if remaining is not None:
                    remaining -= (adv + ul_budget)
                nib_pt = QPointF(lx + ln["adv"], ly - use_fm.ascent() * 0.25)
            elif remaining <= adv:
                # Continuous slanted ink-sweep clip — flows smoothly through glyph strokes, fractions & roots!
                edge_x = lx + remaining
                slant = use_fm.ascent() * 0.28
                clip_top = ly - line_asc - 8.0
                clip_bot = ly + line_desc + 8.0
                clip = QPolygonF([
                    QPointF(lx - 8.0, clip_top),
                    QPointF(edge_x + slant, clip_top),
                    QPointF(edge_x - slant * 0.35, clip_bot),
                    QPointF(lx - 8.0, clip_bot),
                ])
                p.save()
                cp = QPainterPath()
                cp.addPolygon(clip)
                p.setClipPath(cp)
                p.setPen(QPen(line_col))
                _, cur_nib_y = draw_math_line(p, lx, ly, lay, use_font, reveal_px=remaining)
                p.restore()
                # Organic up-and-down hand-writing motion following the active pen tip
                wave = math.sin(remaining * 0.28) * (use_fm.ascent() * 0.22) + math.cos(remaining * 0.53) * 2.2
                nib_pt = QPointF(edge_x, cur_nib_y + wave)
                break
            else:
                # Text finished, now drawing the chalk underline stroke live!
                p.setPen(QPen(line_col))
                draw_math_line(p, lx, ly, lay, use_font)
                frac = max(0.0, min(1.0, (remaining - adv) / max(1.0, ul_budget)))
                end_x = lx + ln["adv"] * frac
                p.setPen(QPen(ul_col, 2.4 if ln["is_title"] else 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawLine(QPointF(lx, ul_y), QPointF(end_x, ul_y + math.sin(frac * math.pi) * 2.0))
                nib_pt = QPointF(end_x, ul_y)
                break

        p.restore()
        return nib_pt

    def render_page_to(self, p: QPainter, page: dict[str, Any], rect: QRectF,
                       *, world_rect: QRectF | None = None) -> None:
        wrect = world_rect if world_rect is not None else QRectF(0.0, 0.0, _CANVAS_W, _CANVAS_H)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.translate(rect.topLeft())
        p.scale(rect.width() / max(1.0, wrect.width()), rect.height() / max(1.0, wrect.height()))
        p.translate(-wrect.x(), -wrect.y())

        _bg, _ln, is_light = self._draw_background(p, wrect, page)

        for im in page.get("images") or []:
            path = str(im.get("path") or "")
            pm = self._pixmap_cache.get(path)
            if pm is None and path and Path(path).is_file():
                pm = QPixmap(path)
                if not pm.isNull():
                    self._pixmap_cache[path] = pm
            if pm is not None and not pm.isNull():
                p.drawPixmap(QRectF(im["x"], im["y"], im["w"], im["h"]), pm, QRectF(pm.rect()))

        for sh in page.get("shapes") or []:
            self._draw_shape(p, sh, is_light)

        for s in page.get("strokes") or []:
            self._draw_stroke(p, s.get("pts") or [], s.get("color", "chalk"),
                              s.get("width", 4.0), s.get("alpha", 1.0), is_light,
                              brush=s.get("brush", "pen"))

        for it in page.get("texts") or []:
            self._draw_text_item(p, it, is_light)

        # Tagged Homework regions (visible on both live board AND exported PDFs)
        for hw in page.get("hw_regions") or []:
            hr = QRectF(float(hw.get("x", 0.0)), float(hw.get("y", 0.0)),
                        float(hw.get("w", 120.0)), float(hw.get("h", 80.0)))
            amb = qcol(C.AMB)
            fill = QColor(amb)
            fill.setAlpha(20)
            p.setBrush(QBrush(fill))
            p.setPen(QPen(amb, 2.4, Qt.PenStyle.DashLine))
            p.drawRoundedRect(hr, 12.0, 12.0)
            badge = QRectF(hr.left() + 8.0, hr.top() - 22.0, 56.0, 24.0)
            p.setBrush(QBrush(amb))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(badge, 9.0, 9.0)
            p.setFont(px_font(13, QFont.Weight.Bold))
            p.setPen(QPen(qcol(C.BG)))
            p.drawText(badge, Qt.AlignmentFlag.AlignCenter, str(hw.get("label") or "HW"))
        p.restore()

    def render_page_png(self, page_idx: int | None = None, out_path: Path | None = None,
                        width: int = 1600, height: int = 900) -> bytes:
        idx = self.page_idx if page_idx is None else page_idx
        pg = self.pages[max(0, min(len(self.pages) - 1, idx))]
        img = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
        p = QPainter(img)
        if p.isActive():
            self.render_page_to(p, pg, QRectF(0, 0, width, height))
            p.end()
        if out_path is not None:
            img.save(str(out_path), "PNG")
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        img.save(buf, "PNG")
        return bytes(buf.data())

    def export_pdf(self, pdf_path: Path, include_detours: bool = False) -> bool:
        pages_to_export = [
            pg for pg in self.pages
            if include_detours or not pg.get("is_detour", False)
        ]
        if not pages_to_export:
            pages_to_export = list(self.pages)
        pdf_path = Path(pdf_path)
        pdf_path.parent.mkdir(parents=True, exist_ok=True)
        writer = QPdfWriter(str(pdf_path))
        writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
        writer.setPageOrientation(QPageLayout.Orientation.Landscape)
        writer.setResolution(150)
        p = QPainter(writer)
        if not p.isActive():
            return False
        pw, ph = writer.width(), writer.height()
        bg_c, _ln, _is_light = _bg_colors(self.bg_mode, self.custom_bg_rgb)
        for i, pg in enumerate(pages_to_export):
            if i > 0:
                writer.newPage()
            p.fillRect(QRectF(0.0, 0.0, float(pw), float(ph)), bg_c)
            bounds = self.page_content_bounds(pg, pad=64.0)
            scale = min(pw / max(1.0, bounds.width()), ph / max(1.0, bounds.height()))
            dw, dh = bounds.width() * scale, bounds.height() * scale
            self.render_page_to(
                p, pg,
                QRectF((pw - dw) / 2.0, (ph - dh) / 2.0, dw, dh),
                world_rect=bounds,
            )
        p.end()
        return pdf_path.is_file() and pdf_path.stat().st_size > 0

    def export_study_pack_pdf(self, pdf_path: Path, *, title: str = "Classroom Lesson",
                              subject: str = "", grade: str = "", teacher: str = "",
                              next_topic: str = "", include_detours: bool = False) -> bool:
        from gui.study_pack_pdf import export_study_pack_pdf as _build_pack
        return _build_pack(
            self, Path(pdf_path),
            title=title, subject=subject, grade=grade,
            teacher=teacher, next_topic=next_topic,
            include_detours=include_detours,
        )

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        W, H = self.width(), self.height()

        # Round outer board mask (clean matte iOS corners).
        sheet = QPainterPath()
        sheet.addRoundedRect(QRectF(0.5, 0.5, max(0.0, W - 1.0), max(0.0, H - 1.0)), 22.0, 22.0)
        p.setClipPath(sheet)

        # 1) Instant 1:1 pixel-aligned blit from HiDPI cached board layer!
        # Avoid manual `dirty * dpr` source rects, which leave 1px dark seams on
        # fractional Windows scaling (125% / 150%) when SmoothPixmapTransform is on.
        pm = self._ensure_cache()
        p.save()
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        p.drawPixmap(0, 0, pm)
        p.restore()
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        scale, ox, oy = self._fit_transform()
        _bg, _ln, is_light = _bg_colors(self.bg_mode, self.custom_bg_rgb)

        # 1b) Live Interactive Simulation Overlay (Parabola / Concave Mirror at 60 fps)
        if isinstance(self._sim_spec, dict):
            p.save()
            p.translate(ox, oy)
            p.scale(scale, scale)
            p.fillRect(self.visible_world_rect(), _bg)
            for sh in self._sim_spec.get("shapes") or []:
                self._draw_shape(p, sh, is_light)
            for st in self._sim_spec.get("strokes") or []:
                self._draw_stroke(
                    p, st.get("pts") or [], st.get("color", "blue"),
                    st.get("width", 4.0), st.get("alpha", 1.0), is_light,
                    brush=st.get("brush", "pen"),
                )
            for tx in self._sim_spec.get("texts") or []:
                it = dict(tx)
                it.setdefault("font", self.hw_font)
                it.setdefault("tilt", 0.0)
                self._draw_text_item(p, it, is_light)
            p.restore()

        # 2) Active stroke preview (lightweight overlay).
        if self._active_pts:
            p.save()
            p.translate(ox, oy)
            p.scale(scale, scale)
            w = self.stroke_width * (1.3 if self.big_class else 1.0)
            brush = self.tool if self.tool in ("pen", "chalk", "marker", "highlighter") else "pen"
            if brush == "highlighter":
                w = max(20.0, w * 4.6)
            elif brush == "marker":
                w = max(7.0, w * 1.9)
            elif brush == "chalk":
                w = max(5.5, w * 1.45)
            alpha = 0.34 if brush == "highlighter" else (0.90 if brush == "chalk" else 1.0)
            raw_xy = [[x, y] for x, y, _ in self._active_pts]
            live_xy = _smooth_stroke_points(raw_xy, min_dist=2.0, passes=1) if brush != "highlighter" else raw_xy
            self._draw_stroke(p, live_xy, self.ink, w, alpha, is_light, brush=brush)
            p.restore()

        # 3a) Live Veridic diagram stroke-by-stroke animation + chalk stick!
        if self._diag_active is not None:
            kind, obj = self._diag_active
            p.save()
            p.translate(ox, oy)
            p.scale(scale, scale)
            nib = None
            if kind == "shape":
                nib = self._draw_shape_partial(p, obj, self._diag_t, is_light)
            elif kind == "stroke":
                nib = self._draw_stroke_partial(p, obj, self._diag_t, is_light)
            else:
                est_w = max(80.0, len(str(obj.get("text") or "")) * float(obj.get("size", 22)) * 0.62)
                nib = self._draw_text_item(p, obj, is_light, reveal_px=self._diag_t * est_w)
            if nib is not None:
                self._draw_chalk_stick(p, nib, is_light, emit_dust=True)
            p.restore()

        # 3b) Live Veridic handwriting animation + slanted chalk stick & chalk dust!
        if self._hw_active is not None:
            p.save()
            p.translate(ox, oy)
            p.scale(scale, scale)
            nib = self._draw_text_item(p, self._hw_active, is_light, reveal_px=self._hw_reveal_px)
            if nib is not None:
                self._draw_chalk_stick(p, nib, is_light, emit_dust=(self._hw_pause <= 0.0))
            p.restore()

        # 4) Fading laser pointer trail.
        if self._laser_trail:
            now = time.monotonic()
            p.save()
            p.translate(ox, oy)
            p.scale(scale, scale)
            lc = qcol(C.RED)
            for i in range(1, len(self._laser_trail)):
                x0, y0, _ = self._laser_trail[i - 1]
                x1, y1, t1 = self._laser_trail[i]
                life = max(0.0, 1.0 - (now - t1) / 0.72)
                c = QColor.fromRgb(lc.red(), lc.green(), lc.blue(), int(life * 235))
                p.setPen(QPen(c, 5.0 * life + 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawLine(QPointF(x0, y0), QPointF(x1, y1))
            hx, hy, _ = self._laser_trail[-1]
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(lc))
            p.drawEllipse(QPointF(hx, hy), 9.0, 9.0)
            p.restore()

        # 4b) AI Virtual Laser Pointer (glowing dot, trail, emphasis ring/underline/box & cue label).
        if self._ai_laser_active and self._ai_laser_rect is not None:
            now_m = time.monotonic()
            p.save()
            p.translate(ox, oy)
            p.scale(scale, scale)
            lc = qcol(C.RED)
            rect = self._ai_laser_rect
            mode = self._ai_laser_mode
            # Soft emphasis halo directly over the written equation / term being explained
            if self._ai_laser_elapsed >= self._ai_laser_glide_dur * 0.55:
                fill_c = QColor.fromRgb(lc.red(), lc.green(), lc.blue(), 34)
                edge_c = QColor.fromRgb(lc.red(), lc.green(), lc.blue(), 190)
                if mode == "underline":
                    p.setPen(QPen(edge_c, 4.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                    p.drawLine(QPointF(rect.left(), rect.bottom() + 5.0), QPointF(rect.right(), rect.bottom() + 5.0))
                elif mode == "circle":
                    p.setBrush(QBrush(fill_c))
                    p.setPen(QPen(edge_c, 3.0))
                    p.drawEllipse(rect.adjusted(-12.0, -7.0, 12.0, 7.0))
                elif mode == "box":
                    p.setBrush(QBrush(fill_c))
                    p.setPen(QPen(edge_c, 3.0))
                    p.drawRoundedRect(rect.adjusted(-10.0, -5.0, 10.0, 6.0), 10.0, 10.0)
                else:
                    p.setBrush(QBrush(fill_c))
                    p.setPen(Qt.PenStyle.NoPen)
                    p.drawRoundedRect(rect.adjusted(-6.0, -3.0, 6.0, 4.0), 8.0, 8.0)

            # Velocity-fading laser trail
            for i in range(1, len(self._ai_laser_trail)):
                x0, y0, _ = self._ai_laser_trail[i - 1]
                x1, y1, t1 = self._ai_laser_trail[i]
                life = max(0.0, 1.0 - (now_m - t1) / 0.48)
                tc = QColor.fromRgb(lc.red(), lc.green(), lc.blue(), int(life * 200))
                p.setPen(QPen(tc, 4.8 * life + 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawLine(QPointF(x0, y0), QPointF(x1, y1))

            # Realistic multi-layer laser spot (outer glow -> bright ring -> hot white core)
            pos = self._ai_laser_pos
            pulse = 1.0 + 0.14 * math.sin(now_m * 10.0)
            p.setPen(Qt.PenStyle.NoPen)
            bloom = QColor.fromRgb(lc.red(), lc.green(), lc.blue(), 68)
            p.setBrush(QBrush(bloom))
            p.drawEllipse(pos, 26.0 * pulse, 26.0 * pulse)
            mid_g = QColor.fromRgb(lc.red(), lc.green(), lc.blue(), 175)
            p.setBrush(QBrush(mid_g))
            p.drawEllipse(pos, 12.5 * pulse, 12.5 * pulse)
            p.setBrush(QBrush(QColor.fromRgb(255, 245, 245, 255)))
            p.drawEllipse(pos, 5.2, 5.2)

            # Discreet cue tag placed in open space beside/near the emphasized concept (never covering prose!)
            if self._ai_laser_label:
                p.setFont(px_font(15, QFont.Weight.DemiBold))
                fm_lbl = QFontMetricsF(p.font())
                tw = fm_lbl.horizontalAdvance(self._ai_laser_label) + 22.0
                th = 28.0
                # Prefer open space on the right edge of the target's line; clamp inside live visible viewport.
                vrect = self.visible_world_rect()
                line_spans = self._page_targets.get(self.page_idx) or []
                same_line_right = rect.right() + 18.0
                for sp in line_spans:
                    sr = sp.get("rect")
                    if sr is not None and abs(sr.center().y() - rect.center().y()) < rect.height() * 0.65:
                        same_line_right = max(same_line_right, sr.right() + 26.0)
                if same_line_right + tw <= vrect.right() - 22.0:
                    lx = same_line_right
                    ly = max(vrect.top() + 14.0, min(vrect.bottom() - th - 14.0, rect.center().y() - th / 2.0))
                else:
                    lx = max(vrect.left() + 18.0, min(vrect.right() - tw - 18.0, rect.center().x() - tw / 2.0))
                    ly = rect.top() - th - 14.0
                    if ly < vrect.top() + 14.0:
                        ly = min(vrect.bottom() - th - 14.0, rect.bottom() + 14.0)
                badge = QRectF(lx, ly, tw, th)
                # Subtle hairline connector ONLY when nothing sits between the target and the pill
                if lx > rect.right() + 12.0 and (same_line_right - rect.right()) <= 30.0:
                    p.setPen(QPen(QColor.fromRgb(lc.red(), lc.green(), lc.blue(), 130), 1.4, Qt.PenStyle.DashLine))
                    p.drawLine(QPointF(rect.right() + 12.0, rect.center().y()), QPointF(lx - 2.0, badge.center().y()))
                bg_p = qcol(C.CARD_BG)
                bg_p.setAlpha(238)
                p.setBrush(QBrush(bg_p))
                p.setPen(QPen(lc, 1.5))
                p.drawRoundedRect(badge, 12.0, 12.0)
                p.setPen(QPen(qcol(C.TEXT)))
                p.drawText(badge, Qt.AlignmentFlag.AlignCenter, self._ai_laser_label)
            p.restore()

        # 4b) Split-Board Worked vs. Practice divider + header pills
        if self.practice_mode:
            sx_screen = self._to_screen(self.practice_split_x, 0.0).x()
            p.save()
            div_c = qcol(C.PRI)
            div_c.setAlpha(190)
            p.setPen(QPen(div_c, 2.2, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(sx_screen, 0.0), QPointF(sx_screen, float(H)))
            p.setFont(px_font(12, QFont.Weight.DemiBold))
            left_pill = QRectF(max(12.0, sx_screen - 210.0), 12.0, 196.0, 28.0)
            right_pill = QRectF(min(W - 190.0, sx_screen + 14.0), 12.0, 174.0, 28.0)
            for rect_p, lbl, accent_tok in (
                (left_pill, "Worked Example (Locked)" if self.practice_locked else "Worked Example", C.AMB if self.practice_locked else C.BORDER_A),
                (right_pill, "Student Try Zone", C.GREEN),
            ):
                bg_p = qcol(C.CARD_BG)
                bg_p.setAlpha(232)
                p.setBrush(QBrush(bg_p))
                p.setPen(QPen(qcol(accent_tok), 1.4))
                p.drawRoundedRect(rect_p, 11.0, 11.0)
                p.setPen(QPen(qcol(C.TEXT)))
                p.drawText(rect_p, Qt.AlignmentFlag.AlignCenter, lbl)
            p.restore()

        # 4c) Active virtual geometry instruments (Ruler, Protractor, Compass)
        if self.instruments.any_visible():
            p.save()
            p.translate(ox, oy)
            p.scale(scale, scale)
            self.instruments.draw(p)
            p.restore()

        # 4d) Live ruler snap length badge while drawing along the ruler
        if self._ruler_snap_edge is not None and self._ruler_snap_pt is not None:
            sp = self._to_screen(self._ruler_snap_pt[0], self._ruler_snap_pt[1])
            length_cm = abs(self._ruler_snap_cm1 - self._ruler_snap_cm0)
            badge = QRectF(sp.x() + 14.0, sp.y() - 34.0, 74.0, 24.0)
            bg_b = qcol(C.CARD_BG)
            bg_b.setAlpha(240)
            p.setBrush(QBrush(bg_b))
            p.setPen(QPen(qcol(C.PRI), 1.3))
            p.drawRoundedRect(badge, 10.0, 10.0)
            p.setFont(px_font(12, QFont.Weight.DemiBold))
            p.setPen(QPen(qcol(C.TEXT)))
            p.drawText(badge, Qt.AlignmentFlag.AlignCenter, f"{length_cm:.1f} cm")

        # 4e) Lasso freehand loop & active selection rectangle
        if self._lasso_pts or self._lasso_rect is not None:
            p.save()
            p.translate(ox, oy)
            p.scale(scale, scale)
            pri = qcol(C.PRI)
            fill = QColor(pri)
            fill.setAlpha(28)
            p.setBrush(QBrush(fill))
            p.setPen(QPen(pri, max(1.8, 2.2 / max(0.3, scale)), Qt.PenStyle.DashLine))
            if self._lasso_pts:
                poly = QPolygonF([QPointF(x, y) for x, y in self._lasso_pts])
                p.drawPolygon(poly)
            elif self._lasso_rect is not None:
                p.drawRoundedRect(self._lasso_rect, 14.0, 14.0)
            p.restore()

        # 5) Note3 Spotlight tool (dims outside circular window).
        if self.spotlight_on:
            dim = QRegion(0, 0, W, H)
            sx, sy = self.spot_pos.x() * W, self.spot_pos.y() * H
            r = self.spot_r
            hole = QRegion(QRect(int(sx - r), int(sy - r), int(r * 2), int(r * 2)), QRegion.RegionType.Ellipse)
            shade = QColor.fromRgb(8, 10, 14, 185)
            p.save()
            p.setClipRegion(dim.subtracted(hole))
            p.fillRect(0, 0, W, H, shade)
            p.restore()
            p.setPen(QPen(qcol(C.PRI), 2.0))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(sx, sy), r, r)

        # 6) Note3 Draggable Screen Cover / Reveal Shade.
        if self.cover_on:
            cy = H * self.cover_y_frac
            p.fillRect(QRectF(0, cy, W, H - cy), qcol(C.PANEL))
            p.setPen(QPen(qcol(C.PRI), 2.2))
            p.drawLine(QPointF(0, cy), QPointF(W, cy))
            pill = QRectF(W / 2.0 - 94.0, cy - 15.0, 188.0, 30.0)
            p.setBrush(QBrush(qcol(C.CARD_BG)))
            p.setPen(QPen(qcol(C.BORDER_A), 1.0))
            p.drawRoundedRect(pill, 15.0, 15.0)
            p.setPen(QPen(qcol(C.TEXT)))
            p.setFont(px_font(12, QFont.Weight.Medium))
            p.drawText(pill, Qt.AlignmentFlag.AlignCenter, "Drag to reveal board")

        # 7) Infinite-Canvas Mini Navigation Map (shows full content bounds + current viewport).
        if self.show_minimap:
            mr = self._minimap_rect()
            p.save()
            p.setBrush(QBrush(qcol(C.PANEL)))
            p.setPen(QPen(qcol(C.BORDER_A), 1.0))
            p.drawRoundedRect(mr, 12.0, 12.0)
            inner = mr.adjusted(6, 6, -6, -6)
            mrect = self._minimap_world_rect()
            self.render_page_to(p, self.page, inner, world_rect=mrect)
            vrect = self.visible_world_rect()
            vx0 = (vrect.x() - mrect.x()) / max(1.0, mrect.width())
            vy0 = (vrect.y() - mrect.y()) / max(1.0, mrect.height())
            vw = vrect.width() / max(1.0, mrect.width())
            vh = vrect.height() / max(1.0, mrect.height())
            vp = QRectF(
                inner.x() + vx0 * inner.width(),
                inner.y() + vy0 * inner.height(),
                vw * inner.width(),
                vh * inner.height(),
            ).intersected(inner)
            p.setPen(QPen(qcol(C.PRI), 1.8))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(vp)
            p.restore()

        p.setClipping(False)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(qcol(C.BORDER), 1.0))
        p.drawRoundedRect(QRectF(0.5, 0.5, max(0.0, W - 1.0), max(0.0, H - 1.0)), 22.0, 22.0)
        p.end()


class _ToolChip(QPushButton):
    def __init__(self, tool: str, label: str, icon: str, on_pick, parent=None):
        super().__init__(parent)
        self._tool = tool
        self._icon = icon
        self._icon_sz = 18
        self.setCheckable(True)
        self.setFixedSize(40, 40)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(label)
        self.setAccessibleName(label)
        self.clicked.connect(lambda: on_pick(tool))
        self.setStyleSheet("QPushButton { background: transparent; border: none; }")

    def set_touch_size(self, px: int, icon_px: int) -> None:
        self._icon_sz = icon_px
        self.setFixedSize(px, px)
        self.update()

    def paintEvent(self, _ev) -> None:
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        W, H = self.width(), self.height()
        on = self.isChecked()
        hot = self.underMouse() or self.isDown()
        if on or hot:
            p.setBrush(QBrush(qcol(C.SELECTED if on else C.HOVER)))
            p.setPen(QPen(qcol(C.PRI if on else C.BORDER_A), 1.0))
            rad = 14.0 if W >= 46 else 12.0
            p.drawRoundedRect(QRectF(0.5, 0.5, W - 1.0, H - 1.0), rad, rad)
        col = qcol(C.TEXT if (on or hot) else C.TEXT_MED)
        isz = self._icon_sz
        paint_icon(p, self._icon, QRectF((W - isz) / 2.0, (H - isz) / 2.0, isz, isz), col)
        p.end()


class _ColorDot(QPushButton):
    def __init__(self, key: str, token: str, on_pick, parent=None):
        super().__init__(parent)
        self._key = key
        self._token = token
        self.setCheckable(True)
        self.setFixedSize(34, 34)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(key.title())
        self.clicked.connect(lambda: on_pick(key))
        self.setStyleSheet("QPushButton { background: transparent; border: none; }")

    def set_touch_size(self, px: int) -> None:
        self.setFixedSize(px, px)
        self.update()

    def paintEvent(self, _ev) -> None:
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        W = float(self.width())
        col = qcol(getattr(C, self._token, C.TEXT))
        if self.isChecked():
            p.setPen(QPen(qcol(C.TEXT), 2.2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QRectF(2.5, 2.5, W - 5.0, W - 5.0))
        inset = max(6.0, W * 0.22)
        p.setPen(QPen(qcol(C.BORDER_A), 0.9))
        p.setBrush(QBrush(col))
        p.drawEllipse(QRectF(inset, inset, W - inset * 2.0, W - inset * 2.0))
        p.end()


_TOUCH_SHEET_PRESETS: dict[str, list[str]] = {
    "write_ai": [
        "Quadratic Equations",
        "Ohm's Law",
        "Newton's 2nd Law",
        "Sridharacharya Formula",
        "Trigonometry Ratios",
        "Pythagoras Theorem",
    ],
    "draw_ai": [
        "Concave mirror ray diagram",
        "Convex lens",
        "Parabola",
        "Series circuit",
        "Parallel circuit",
        "Prism dispersion",
        "Plant cell",
        "Bohr atom",
    ],
    "text": [
        "ax^2 + bx + c = 0",
        "D = b^2 - 4ac",
        "V = I * R",
        "Key Formula:",
        "Common Mistake:",
        "Homework:",
    ],
}


class _TouchInputSheet(QFrame):
    """Token-themed touch-friendly on-board input sheet replacing modal popups."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("BoardTouchSheetScrim")
        self.setStyleSheet("QFrame#BoardTouchSheetScrim { background: transparent; border: none; }")
        self._callback = None
        self._multiline = False
        self._mode = "write_ai"
        self._chips: list[QPushButton] = []

        self._card = QFrame(self)
        self._card.setObjectName("BoardTouchSheetCard")
        self._card.setStyleSheet(
            f"#BoardTouchSheetCard {{ background: {C.CARD_BG}; border: 1.5px solid {C.BORDER_A};"
            " border-radius: 22px; }"
        )
        cl = QVBoxLayout(self._card)
        cl.setContentsMargins(24, 20, 24, 20)
        cl.setSpacing(12)

        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        self._title_lbl = QLabel("")
        self._title_lbl.setFont(px_font(18, QFont.Weight.DemiBold))
        self._title_lbl.setStyleSheet(f"color: {C.TEXT}; background: transparent; border: none;")
        hdr.addWidget(self._title_lbl, 1)

        close_b = QPushButton("×")
        close_b.setFixedSize(40, 40)
        close_b.setCursor(Qt.CursorShape.PointingHandCursor)
        close_b.setFont(px_font(22, QFont.Weight.Normal))
        close_b.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {C.TEXT_MED};"
            " border: none; border-radius: 12px; }}"
            f"QPushButton:hover {{ background: {C.HOVER}; color: {C.TEXT}; }}"
        )
        close_b.clicked.connect(self.dismiss)
        hdr.addWidget(close_b)
        cl.addLayout(hdr)

        self._hint_lbl = QLabel("")
        self._hint_lbl.setWordWrap(True)
        self._hint_lbl.setFont(px_font(13))
        self._hint_lbl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent; border: none;")
        cl.addWidget(self._hint_lbl)

        self._preset_lbl = QLabel("Quick tap presets")
        self._preset_lbl.setFont(px_font(11, QFont.Weight.DemiBold))
        self._preset_lbl.setStyleSheet(f"color: {C.MUTED}; background: transparent; border: none;")
        cl.addWidget(self._preset_lbl)

        self._chip_wrap = QWidget(self._card)
        self._chip_wrap.setStyleSheet("background: transparent; border: none;")
        self._chip_grid = QGridLayout(self._chip_wrap)
        self._chip_grid.setContentsMargins(0, 0, 0, 0)
        self._chip_grid.setHorizontalSpacing(8)
        self._chip_grid.setVerticalSpacing(8)
        cl.addWidget(self._chip_wrap)

        self._line_in = QLineEdit(self._card)
        self._line_in.setMinimumHeight(46)
        self._line_in.setFont(px_font(15))
        self._line_in.setStyleSheet(input_css(12))
        self._line_in.returnPressed.connect(self._submit)
        cl.addWidget(self._line_in)

        self._text_in = QPlainTextEdit(self._card)
        self._text_in.setMinimumHeight(112)
        self._text_in.setFont(px_font(15))
        self._text_in.setStyleSheet(
            f"QPlainTextEdit {{ background: {C.PANEL2}; color: {C.TEXT};"
            f" border: 1px solid {C.BORDER}; border-radius: 12px; padding: 10px 12px; }}"
            f"QPlainTextEdit:focus {{ border-color: {C.PRI}; }}"
            + scroll_css()
        )
        cl.addWidget(self._text_in)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        btn_row.addStretch(1)

        self._cancel_btn = QPushButton("Cancel")
        self._cancel_btn.setMinimumHeight(46)
        self._cancel_btn.setMinimumWidth(116)
        self._cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._cancel_btn.setFont(px_font(14, QFont.Weight.Medium))
        self._cancel_btn.setStyleSheet(btn_css("dim", align="center"))
        self._cancel_btn.clicked.connect(self.dismiss)
        btn_row.addWidget(self._cancel_btn)

        self._submit_btn = QPushButton("Apply")
        self._submit_btn.setMinimumHeight(46)
        self._submit_btn.setMinimumWidth(164)
        self._submit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._submit_btn.setFont(px_font(14, QFont.Weight.DemiBold))
        self._submit_btn.setStyleSheet(btn_css("solid", align="center"))
        self._submit_btn.clicked.connect(self._submit)
        btn_row.addWidget(self._submit_btn)

        cl.addLayout(btn_row)
        self.hide()

    def paintEvent(self, _ev) -> None:
        p = QPainter(self)
        scrim = qcol(C.BG)
        scrim.setAlpha(168)
        p.fillRect(self.rect(), scrim)
        p.end()

    def mousePressEvent(self, ev) -> None:
        if not self._card.geometry().contains(ev.position().toPoint()):
            self.dismiss()
            return
        super().mousePressEvent(ev)

    def keyPressEvent(self, ev) -> None:
        if ev.key() == Qt.Key.Key_Escape:
            self.dismiss()
            return
        super().keyPressEvent(ev)

    def _clear_chips(self) -> None:
        for ch in self._chips:
            self._chip_grid.removeWidget(ch)
            ch.hide()
            ch.setParent(None)
            ch.deleteLater()
        self._chips.clear()

    def open_sheet(self, mode: str, on_submit, *, title: str, hint: str,
                   placeholder: str = "", submit_label: str = "Apply",
                   initial_text: str = "", presets: list[str] | None = None,
                   multiline: bool = False) -> None:
        self._mode = mode
        self._callback = on_submit
        self._multiline = bool(multiline)
        self._title_lbl.setText(title)
        self._hint_lbl.setText(hint)
        self._submit_btn.setText(submit_label)

        self._line_in.setVisible(not self._multiline)
        self._text_in.setVisible(self._multiline)
        if self._multiline:
            self._text_in.setPlaceholderText(placeholder)
            self._text_in.setPlainText(initial_text)
        else:
            self._line_in.setPlaceholderText(placeholder)
            self._line_in.setText(initial_text)

        self._clear_chips()
        items = list(presets if presets is not None else _TOUCH_SHEET_PRESETS.get(mode, []))
        self._preset_lbl.setVisible(bool(items))
        self._chip_wrap.setVisible(bool(items))
        cols = 3 if len(items) <= 6 else 4
        for idx, label in enumerate(items):
            b = QPushButton(label, self._chip_wrap)
            b.setMinimumHeight(40)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFont(px_font(12, QFont.Weight.Medium))
            b.setStyleSheet(
                f"QPushButton {{ background: {C.PANEL2}; color: {C.TEXT};"
                f" border: 1px solid {C.BORDER_A}; border-radius: 12px; padding: 4px 12px; }}"
                f"QPushButton:hover {{ background: {C.HOVER}; border-color: {C.PRI}; }}"
            )
            b.clicked.connect(lambda _=False, t=label: self._pick_preset(t))
            self._chip_grid.addWidget(b, idx // cols, idx % cols)
            self._chips.append(b)

        self.show()
        self.recenter()
        self.raise_()
        if self._multiline:
            self._text_in.setFocus()
        else:
            self._line_in.setFocus()

    def _pick_preset(self, text: str) -> None:
        if self._multiline:
            cur = self._text_in.toPlainText()
            if cur and not cur.endswith((" ", "\n")):
                self._text_in.setPlainText(f"{cur}\n{text}")
            else:
                self._text_in.setPlainText(f"{cur}{text}")
            self._text_in.setFocus()
        else:
            self._line_in.setText(text)
            self._line_in.setFocus()

    def recenter(self) -> None:
        pw = self.parentWidget()
        if pw is None:
            return
        self.setGeometry(pw.rect())
        card_w = max(360, min(680, pw.width() - 48))
        self._card.setFixedWidth(card_w)
        self._card.adjustSize()
        ch = min(self._card.sizeHint().height(), max(260, pw.height() - 40))
        self._card.setFixedHeight(ch)
        cx = (pw.width() - card_w) // 2
        cy = (pw.height() - ch) // 2
        self._card.move(max(12, cx), max(12, cy))

    def _submit(self) -> None:
        val = (self._text_in.toPlainText() if self._multiline else self._line_in.text()).strip()
        if not val:
            return
        cb = self._callback
        self.dismiss()
        if callable(cb):
            cb(val)

    def dismiss(self) -> None:
        self._callback = None
        self.hide()


class SmartBlackboard(QFrame):
    """Full touchscreen-first Note3 + SenseEDGE 2.0 Smart Blackboard."""

    lesson_saved = pyqtSignal(dict)
    period_started = pyqtSignal(dict)
    ask_ai_requested = pyqtSignal(str)
    back_to_avatar = pyqtSignal()
    lesson_control_requested = pyqtSignal(str)
    _ai_done_sig = pyqtSignal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("SmartBlackboard")
        self.setStyleSheet("QFrame#SmartBlackboard { background: transparent; border: none; }")
        self.lesson_id = new_lesson_id("Lesson")
        self._dirty = False
        self._pending_auto_save = False
        self._detour_return_idx = 0
        self._timer_left = 0
        self._timer_running = False
        self._lesson_paused = False
        self._touch_mode = False
        self._edge_rail_visible = False
        self._edge_rail_side = "right"
        try:
            from memory.config_manager import get_edge_rail_side, get_touch_board_mode
            self._touch_mode = bool(get_touch_board_mode())
            self._edge_rail_side = get_edge_rail_side()
        except Exception:
            pass
        self._ai_done_sig.connect(self._on_ai_result)

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)

        main_col = QVBoxLayout()
        main_col.setContentsMargins(0, 0, 0, 0)
        main_col.setSpacing(10)

        # ── Touch-friendly Top Bar ───────────────────────────────────────────
        top_bar = QFrame()
        top_bar.setObjectName("BoardTopBar")
        top_bar.setStyleSheet(
            f"#BoardTopBar {{ background: {C.PANEL}; border: 1px solid {C.BORDER};"
            " border-radius: 20px; }"
        )
        tb = QHBoxLayout(top_bar)
        tb.setContentsMargins(10, 7, 10, 7)
        tb.setSpacing(6)

        # Big unmistakable Home / Main Assistant button for touchscreen panels.
        home_btn = PillActionButton("Assistant", self.back_to_avatar.emit, icon="face", height=38, radius=12)
        home_btn.setToolTip("Return to Main Assistant (Avatar / Orb)  •  Ctrl+Shift+B")
        tb.addWidget(home_btn)

        self.title_in = QLineEdit()
        self.title_in.setPlaceholderText("Lesson title (e.g. Quadratic Equations)")
        self.title_in.setFont(px_font(13, QFont.Weight.Medium))
        self.title_in.setMinimumWidth(140)
        self.title_in.setFixedHeight(36)
        self.title_in.setStyleSheet(input_css(12))
        tb.addWidget(self.title_in, 2)

        self.subject_in = QLineEdit()
        self.subject_in.setPlaceholderText("Subject")
        self.subject_in.setFont(px_font(12))
        self.subject_in.setMaximumWidth(104)
        self.subject_in.setFixedHeight(36)
        self.subject_in.setStyleSheet(input_css(12))
        tb.addWidget(self.subject_in)

        self.grade_in = QLineEdit()
        self.grade_in.setPlaceholderText("Grade")
        self.grade_in.setFont(px_font(12))
        self.grade_in.setMaximumWidth(96)
        self.grade_in.setMinimumWidth(82)
        self.grade_in.setFixedHeight(36)
        self.grade_in.setStyleSheet(input_css(12))
        tb.addWidget(self.grade_in)

        self._save_status = QLabel("Ready")
        self._save_status.setFont(px_font(11))
        self._save_status.setStyleSheet(f"color: {C.MUTED}; background: transparent; border: none;")
        tb.addWidget(self._save_status)

        self._skip_hw_btn = PillActionButton("Finish writing", lambda: self.canvas.finish_handwriting(),
                                             height=34, radius=12, ghost=True)
        self._skip_hw_btn.hide()
        tb.addWidget(self._skip_hw_btn)

        self._timer_lbl = QLabel("00:00")
        self._timer_lbl.setFont(px_font(13, QFont.Weight.DemiBold))
        self._timer_lbl.setStyleSheet(f"color: {C.AMB}; background: transparent; border: none;")
        self._timer_lbl.hide()
        tb.addWidget(self._timer_lbl)

        self._lessons_btn = PillActionButton("Lessons", self._toggle_lessons_drawer, icon="history", height=36, radius=12, ghost=True)
        self._lessons_btn.setToolTip("Open saved blackboard lessons")
        tb.addWidget(self._lessons_btn)

        self._ambient_pill = QPushButton("Ambient")
        self._ambient_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self._ambient_pill.setFixedHeight(32)
        self._ambient_pill.setFont(px_font(11, QFont.Weight.DemiBold))
        self._ambient_pill.setToolTip("Ambient Visual Stage Partner status — click to toggle")
        self._ambient_pill.setStyleSheet(
            f"QPushButton {{ background: {C.CARD_BG}; color: {C.GREEN};"
            f" border: 1px solid {C.GREEN}; border-radius: 10px; padding: 0 9px; }}"
            f"QPushButton:hover {{ background: {C.HOVER}; }}"
        )
        self._ambient_pill.clicked.connect(lambda: self.lesson_control_requested.emit("toggle_ambient"))
        self._ambient_pill.hide()
        tb.addWidget(self._ambient_pill)

        self._touch_btn = QPushButton("Touch")
        self._touch_btn.setCheckable(True)
        self._touch_btn.setChecked(self._touch_mode)
        self._touch_btn.setFixedHeight(34)
        self._touch_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._touch_btn.setFont(px_font(12, QFont.Weight.DemiBold))
        self._touch_btn.setToolTip("Windows Smart Board Touch Mode (larger buttons, chunky sliders & Edge Rail)")
        self._touch_btn.clicked.connect(lambda: self.set_touch_mode(not self._touch_mode, persist=True))
        tb.addWidget(self._touch_btn)

        self._send_pdf_btn = PillActionButton("Send PDF", lambda: self.lesson_control_requested.emit("send_pdf"),
                                              icon="send", height=36, radius=12, ghost=True)
        self._send_pdf_btn.setToolTip("Compile the exact written board pages into PDF and send to Telegram")
        tb.addWidget(self._send_pdf_btn)

        self._save_btn = PillActionButton("Save", lambda: self.save_current(run_ai=True), icon="check", height=38, radius=12)
        self._save_btn.setToolTip("Save lesson JSON, PNG pages, PDF, and index for AI context")
        tb.addWidget(self._save_btn)
        main_col.addWidget(top_bar)

        # ── Live Co-Teacher Control Bar (hidden when idle) ───────────────────
        self._lesson_bar = QFrame()
        self._lesson_bar.setObjectName("BoardLessonBar")
        self._lesson_bar.setStyleSheet(
            f"#BoardLessonBar {{ background: {C.CARD_BG}; border: 1px solid {C.BORDER_A};"
            " border-radius: 16px; }"
        )
        lb = QHBoxLayout(self._lesson_bar)
        lb.setContentsMargins(12, 6, 10, 6)
        lb.setSpacing(8)

        self._lesson_state_pill = QLabel("LIVE")
        self._lesson_state_pill.setFont(px_font(11, QFont.Weight.DemiBold))
        self._lesson_state_pill.setStyleSheet(
            f"color: {C.BG}; background: {C.PRI}; border-radius: 8px; padding: 3px 8px;"
        )
        lb.addWidget(self._lesson_state_pill)

        self._lesson_meta_lbl = QLabel("")
        self._lesson_meta_lbl.setFont(px_font(12, QFont.Weight.Medium))
        self._lesson_meta_lbl.setStyleSheet(f"color: {C.TEXT}; background: transparent; border: none;")
        lb.addWidget(self._lesson_meta_lbl, 1)

        self._lb_prev_btn = PillActionButton("Prev", lambda: self.lesson_control_requested.emit("prev"),
                                             height=30, radius=10, ghost=True)
        self._lb_pause_btn = PillActionButton("Pause", self._emit_pause_toggle,
                                              height=30, radius=10, ghost=True)
        self._lb_next_btn = PillActionButton("Next page", lambda: self.lesson_control_requested.emit("next"),
                                             height=30, radius=10)
        self._lb_detour_btn = PillActionButton("Detour", lambda: self.lesson_control_requested.emit("detour"),
                                               height=30, radius=10, ghost=True)
        self._lb_promote_btn = PillActionButton("Keep in PDF", lambda: self.lesson_control_requested.emit("promote_detour"),
                                                height=30, radius=10)
        self._lb_dismiss_btn = PillActionButton("Dismiss", lambda: self.lesson_control_requested.emit("dismiss_detour"),
                                                height=30, radius=10, ghost=True)
        self._lb_quiz_btn = PillActionButton("Send Quiz", lambda: self.lesson_control_requested.emit("send_quiz"),
                                             height=30, radius=10)
        self._lb_stop_btn = PillActionButton("End", lambda: self.lesson_control_requested.emit("stop"),
                                             height=30, radius=10, ghost=True)
        for btn in (
            self._lb_prev_btn, self._lb_pause_btn, self._lb_next_btn,
            self._lb_detour_btn, self._lb_promote_btn, self._lb_dismiss_btn,
            self._lb_quiz_btn, self._lb_stop_btn,
        ):
            lb.addWidget(btn)
        self._lb_promote_btn.hide()
        self._lb_dismiss_btn.hide()
        self._lb_quiz_btn.hide()
        self._lesson_bar.hide()
        main_col.addWidget(self._lesson_bar)

        # ── Live Interactive Simulation Slider Bar (hidden until a Lab opens) ─
        self._sim_kind = ""
        self._sim_bar = QFrame()
        self._sim_bar.setObjectName("BoardSimBar")
        self._sim_bar.setStyleSheet(
            f"#BoardSimBar {{ background: {C.CARD_BG}; border: 1px solid {C.BORDER_A};"
            " border-radius: 16px; }"
        )
        sb = QHBoxLayout(self._sim_bar)
        sb.setContentsMargins(12, 6, 10, 6)
        sb.setSpacing(10)

        self._sim_pill = QLabel("LAB")
        self._sim_pill.setFont(px_font(11, QFont.Weight.DemiBold))
        self._sim_pill.setStyleSheet(
            f"color: {C.BG}; background: {C.PRI}; border-radius: 8px; padding: 3px 8px;"
        )
        sb.addWidget(self._sim_pill)

        self._sim_sliders_wrap = QWidget()
        self._sim_sliders_lay = QHBoxLayout(self._sim_sliders_wrap)
        self._sim_sliders_lay.setContentsMargins(0, 0, 0, 0)
        self._sim_sliders_lay.setSpacing(10)
        sb.addWidget(self._sim_sliders_wrap, 1)

        self._sim_readout_lbl = QLabel("")
        self._sim_readout_lbl.setFont(px_font(11, QFont.Weight.Medium))
        self._sim_readout_lbl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent; border: none;")
        sb.addWidget(self._sim_readout_lbl)

        self._sim_pin_btn = PillActionButton("Pin to page", self.pin_active_lab, height=30, radius=10)
        self._sim_close_btn = PillActionButton("Close lab", self.close_lab, height=30, radius=10, ghost=True)
        sb.addWidget(self._sim_pin_btn)
        sb.addWidget(self._sim_close_btn)
        self._sim_sliders: dict[str, QSlider] = {}
        self._sim_val_lbls: dict[str, QLabel] = {}
        self._sim_bar.hide()
        main_col.addWidget(self._sim_bar)

        # ── Ultra-fast Cached Drawing Canvas ─────────────────────────────────
        self.canvas = _BoardCanvas()
        self.canvas.changed.connect(self._mark_dirty)
        self.canvas.status_msg.connect(self._flash_status)
        self.canvas.hw_state_changed.connect(self._on_hw_state_changed)
        self.canvas.text_input_requested.connect(self._prompt_text_card)
        self.canvas.zoom_changed.connect(self._sync_zoom_label)
        self.canvas.lasso_selected.connect(self._on_lasso_selected)
        main_col.addWidget(self.canvas, 1)

        self._input_sheet = _TouchInputSheet(self)
        self._lasso_rect_active: QRectF | None = None
        self._lasso_text_active = ""
        self._lasso_bar = self._build_lasso_bar()
        self._inst_bar = self._build_instrument_bar()
        self._practice_bar = self._build_practice_bar()
        self._warmup_bar = WarmupTimerBar(self)
        self._warmup_bar.timer_finished.connect(lambda: self._flash_status("Warm-up time's up! Ready to teach."))
        self._period_card = PeriodOpeningCard(self)
        self._period_card.start_requested.connect(self._on_period_start)
        self._period_card.spot_bug_requested.connect(self._on_period_spot_bug)
        self._period_card.blank_requested.connect(self._on_period_blank)

        # ── Clean, Zero-Scroll Classroom Bottom Dock (everything handy at 1280px+) ─
        self._bot_bar = QFrame()
        bot_bar = self._bot_bar
        bot_bar.setObjectName("BoardDock")
        bot_bar.setFixedHeight(58)
        bot_bar.setStyleSheet(
            f"#BoardDock {{ background: {C.PANEL}; border: 1px solid {C.BORDER};"
            " border-radius: 22px; }"
        )
        bb = QHBoxLayout(bot_bar)
        bb.setContentsMargins(10, 7, 10, 7)
        bb.setSpacing(6)

        # Left: Primary drawing tools (Pen, Highlighter, Eraser, Text, Move)
        self._tool_btns: dict[str, _ToolChip] = {}
        for tool, tip, icon in (
            ("pen", "Pen — write smoothly", "edit"),
            ("highlighter", "Highlighter — mark key lines", "sun"),
            ("eraser", "Eraser — rub out strokes", "trash"),
            ("text", "Text — add handwritten note", "file"),
            ("pan", "Pan / Move — drag zoomed page", "expand"),
        ):
            b = _ToolChip(tool, tip, icon, self._select_tool)
            b.setChecked(tool == "pen")
            self._tool_btns[tool] = b
            bb.addWidget(b)

        bb.addSpacing(2)
        self._color_dots: dict[str, _ColorDot] = {}
        for key, tok in _ink_palette()[:5]:
            d = _ColorDot(key, tok, self._select_ink)
            d.setChecked(key == "chalk")
            self._color_dots[key] = d
            bb.addWidget(d)

        self._size_slider = QSlider(Qt.Orientation.Horizontal)
        self._size_slider.setRange(2, 18)
        self._size_slider.setValue(4)
        self._size_slider.setFixedWidth(56)
        self._size_slider.setToolTip("Brush / Eraser thickness")
        self._size_slider.setStyleSheet(slider_css())
        self._size_slider.valueChanged.connect(lambda v: setattr(self.canvas, "stroke_width", float(v)))
        bb.addWidget(self._size_slider)

        def _mini_btn(text: str, tip: str, slot, w: int = 34, glyph: str = "") -> QPushButton:
            class _GlyphBtn(QPushButton):
                def paintEvent(self, ev) -> None:
                    super().paintEvent(ev)
                    if not glyph:
                        return
                    p = QPainter(self)
                    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                    cx, cy = self.width() / 2.0, self.height() / 2.0
                    p.setPen(QPen(qcol(C.TEXT), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    if glyph == "undo":
                        pth = QPainterPath(QPointF(cx - 5.5, cy - 1.5))
                        pth.lineTo(QPointF(cx + 1.5, cy - 1.5))
                        pth.quadTo(QPointF(cx + 6.5, cy - 1.5), QPointF(cx + 6.5, cy + 3.0))
                        pth.quadTo(QPointF(cx + 6.5, cy + 6.5), QPointF(cx + 1.5, cy + 6.5))
                        pth.lineTo(QPointF(cx - 2.0, cy + 6.5))
                        p.drawPath(pth)
                        p.drawLine(QPointF(cx - 5.5, cy - 1.5), QPointF(cx - 2.0, cy - 5.0))
                        p.drawLine(QPointF(cx - 5.5, cy - 1.5), QPointF(cx - 2.0, cy + 2.0))
                    elif glyph == "redo":
                        pth = QPainterPath(QPointF(cx + 5.5, cy - 1.5))
                        pth.lineTo(QPointF(cx - 1.5, cy - 1.5))
                        pth.quadTo(QPointF(cx - 6.5, cy - 1.5), QPointF(cx - 6.5, cy + 3.0))
                        pth.quadTo(QPointF(cx - 6.5, cy + 6.5), QPointF(cx - 1.5, cy + 6.5))
                        pth.lineTo(QPointF(cx + 2.0, cy + 6.5))
                        p.drawPath(pth)
                        p.drawLine(QPointF(cx + 5.5, cy - 1.5), QPointF(cx + 2.0, cy - 5.0))
                        p.drawLine(QPointF(cx + 5.5, cy - 1.5), QPointF(cx + 2.0, cy + 2.0))
                    elif glyph == "minus":
                        p.drawLine(QPointF(cx - 5.5, cy), QPointF(cx + 5.5, cy))
                    elif glyph == "plus":
                        p.drawLine(QPointF(cx - 5.5, cy), QPointF(cx + 5.5, cy))
                        p.drawLine(QPointF(cx, cy - 5.5), QPointF(cx, cy + 5.5))
                    elif glyph == "prev":
                        p.drawLine(QPointF(cx + 2.5, cy - 5.5), QPointF(cx - 3.0, cy))
                        p.drawLine(QPointF(cx - 3.0, cy), QPointF(cx + 2.5, cy + 5.5))
                    elif glyph == "next":
                        p.drawLine(QPointF(cx - 2.5, cy - 5.5), QPointF(cx + 3.0, cy))
                        p.drawLine(QPointF(cx + 3.0, cy), QPointF(cx - 2.5, cy + 5.5))
                    p.end()

            btn = _GlyphBtn("" if glyph else text)
            btn.setFixedSize(w, 36)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(tip)
            btn.setFont(px_font(14, QFont.Weight.DemiBold))
            btn.setStyleSheet(
                f"QPushButton {{ background: {C.SURFACE}; color: {C.TEXT};"
                f" border: 1px solid {C.BORDER}; border-radius: 10px; padding: 0px; }}"
                f"QPushButton:hover {{ background: {C.HOVER}; border-color: {C.BORDER_A}; }}"
                f"QPushButton:pressed {{ background: {C.SELECTED}; }}"
            )
            btn.clicked.connect(slot)
            return btn

        undo_btn = _mini_btn("", "Undo (Ctrl+Z / 3-finger tap)", self.canvas.undo, 34, glyph="undo")
        redo_btn = _mini_btn("", "Redo (Ctrl+Y)", self.canvas.redo, 34, glyph="redo")
        bb.addWidget(undo_btn)
        bb.addWidget(redo_btn)

        bb.addStretch(1)

        # Center: BIG visible Page Navigation + Zoom/Fit (never clipped!)
        prev_b = _mini_btn("", "Previous page (PageUp)", lambda: self._go_page(self.canvas.page_idx - 1), 36, glyph="prev")
        self._page_lbl = QLabel("1 / 1")
        self._page_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._page_lbl.setMinimumWidth(46)
        self._page_lbl.setFont(px_font(12, QFont.Weight.DemiBold))
        self._page_lbl.setStyleSheet(f"color: {C.TEXT}; background: transparent; border: none;")
        next_b = _mini_btn("", "Next page (PageDown)", lambda: self._go_page(self.canvas.page_idx + 1), 36, glyph="next")
        add_pg = _mini_btn("", "Add blank page", self._add_page, 34, glyph="plus")
        bb.addWidget(prev_b)
        bb.addWidget(self._page_lbl)
        bb.addWidget(next_b)
        bb.addWidget(add_pg)

        bb.addSpacing(4)
        zoom_out = _mini_btn("", "Zoom out", lambda: self._zoom(1.0 / 1.2), 32, glyph="minus")
        self._zoom_btn = QPushButton("100%")
        self._zoom_btn.setFixedHeight(36)
        self._zoom_btn.setMinimumWidth(52)
        self._zoom_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._zoom_btn.setToolTip("Fit all written content (or reset to 100%)")
        self._zoom_btn.setFont(px_font(11, QFont.Weight.Medium))
        self._zoom_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {C.TEXT_MED};"
            f" border: 1px solid {C.BORDER}; border-radius: 10px; padding: 0 6px; }}"
            f"QPushButton:hover {{ background: {C.HOVER}; color: {C.TEXT}; }}"
        )
        self._zoom_btn.clicked.connect(lambda: self._zoom(0.0))
        zoom_in = _mini_btn("", "Zoom in (great for exam questions)", lambda: self._zoom(1.2), 32, glyph="plus")
        self._dock_mini_btns = [undo_btn, redo_btn, prev_b, next_b, add_pg, zoom_out, zoom_in]
        bb.addWidget(zoom_out)
        bb.addWidget(self._zoom_btn)
        bb.addWidget(zoom_in)

        bb.addStretch(1)

        # Right: PDF import + grouped Tools menu + AI buttons
        self._pdf_btn = PillActionButton("PDF", self._import_pdf, icon="file", height=36, radius=12, ghost=True)
        self._pdf_btn.setToolTip("Import PDF pages cleanly onto slides (aspect-ratio preserved)")
        bb.addWidget(self._pdf_btn)

        self._tools_btn = PillActionButton("Tools", self._open_tools_menu, icon="systems", height=36, radius=12, ghost=True)
        self._tools_btn.setToolTip("Backgrounds, Images, Subject Kits, Chalk, Magic Pen, Cover, Spotlight, Map, Timer")
        bb.addWidget(self._tools_btn)

        # Keep anchor compatibility attributes hidden-free
        self._bg_btn = self._tools_btn
        self._subj_btn = self._tools_btn
        self._cover_on = False
        self._spot_on = False
        self._map_on = False

        ai_solve = PillActionButton("Solve AI", self._solve_with_ai, icon="spark", height=36, radius=12)
        ai_solve.setToolTip("Veridic reads the board & writes the solution live")
        ai_write = PillActionButton("Write AI", self._prompt_write_ai, icon="edit", height=36, radius=12)
        ai_write.setToolTip("Ask Veridic to write notes live in his handwriting")
        bb.addWidget(ai_solve)
        bb.addWidget(ai_write)

        main_col.addWidget(bot_bar)

        root.addLayout(main_col, 1)

        self._lessons_drawer = self._build_lessons_drawer()
        self._lessons_drawer.hide()
        root.addWidget(self._lessons_drawer, 0)

        # Chest-height switchable floating Edge Rail (great on 65-86" IFP smart boards!)
        self._edge_rail = self._build_edge_rail()
        self._edge_rail.hide()

        # Auto-save every 60 seconds.
        self._autosave_tmr = QTimer(self)
        self._autosave_tmr.setInterval(60000)
        self._autosave_tmr.timeout.connect(self._autosave)
        self._autosave_tmr.start()

        self._countdown_tmr = QTimer(self)
        self._countdown_tmr.setInterval(1000)
        self._countdown_tmr.timeout.connect(self._tick_timer)

        self._sync_page_label()
        self.set_touch_mode(self._touch_mode, persist=False)

    def _build_edge_rail(self) -> QFrame:
        """Translucent chest-height floating rail hugging left/right glass edge for standing teachers."""
        rail = QFrame(self)
        rail.setObjectName("BoardEdgeRail")
        rail.setStyleSheet(
            f"#BoardEdgeRail {{ background: {C.PANEL}; border: 1px solid {C.BORDER_A};"
            " border-radius: 20px; }"
        )
        rl = QVBoxLayout(rail)
        rl.setContentsMargins(6, 8, 6, 8)
        rl.setSpacing(6)
        self._edge_tool_btns: dict[str, _ToolChip] = {}

        def _rail_btn(tip: str, icon: str, slot, checkable: bool = False, tool_key: str = "") -> _ToolChip:
            b = _ToolChip(tool_key or tip, tip, icon, lambda _k: slot(), parent=rail)
            b.setCheckable(checkable)
            b.set_touch_size(46, 21)
            return b

        for tk, tip, ic in (
            ("pen", "Pen", "edit"),
            ("highlighter", "Highlighter", "sun"),
            ("eraser", "Eraser", "trash"),
            ("laser", "Laser Pointer", "spark"),
        ):
            btn = _rail_btn(tip, ic, lambda k=tk: self._select_tool(k), checkable=True, tool_key=tk)
            btn.setChecked(tk == self.canvas.tool)
            self._edge_tool_btns[tk] = btn
            rl.addWidget(btn)

        sep = QFrame(rail)
        sep.setFixedHeight(1)
        sep.setStyleSheet(f"background: {C.BORDER}; border: none;")
        rl.addWidget(sep)

        rl.addWidget(_rail_btn("Undo (or 3-finger tap)", "refresh", self.canvas.undo))
        rl.addWidget(_rail_btn("Previous page", "chevron_left", lambda: self._go_page(self.canvas.page_idx - 1)))
        rl.addWidget(_rail_btn("Next page", "chevron_right", lambda: self._go_page(self.canvas.page_idx + 1)))
        rl.addWidget(_rail_btn("New blank page", "plus", self._add_page))
        rl.addWidget(_rail_btn("Send PDF to Telegram", "send", lambda: self.lesson_control_requested.emit("send_pdf")))
        rl.addWidget(_rail_btn("Move rail left/right", "sidebar", self.swap_edge_rail_side))
        rail.adjustSize()
        return rail

    def _position_edge_rail(self) -> None:
        if not hasattr(self, "_edge_rail") or not self._edge_rail.isVisible():
            return
        cg = self.canvas.geometry()
        # Scale Edge Rail button height gracefully so it NEVER overlaps the top or bottom bars on 720p/768p screens!
        avail_h = max(320, cg.height() - 24)
        compact_rail = avail_h < 570
        btn_px = 36 if compact_rail else 46
        icon_px = 17 if compact_rail else 21
        for child in self._edge_rail.findChildren(_ToolChip):
            child.set_touch_size(btn_px, icon_px)
        rl = self._edge_rail.layout()
        if rl is not None:
            rl.setSpacing(4 if compact_rail else 6)
            rl.setContentsMargins(5 if compact_rail else 6, 6 if compact_rail else 8,
                                  5 if compact_rail else 6, 6 if compact_rail else 8)
        self._edge_rail.adjustSize()
        rw, rh = self._edge_rail.width(), self._edge_rail.height()
        x = (cg.right() - rw - 14) if self._edge_rail_side == "right" else (cg.left() + 14)
        y = max(cg.top() + 8, min(cg.bottom() - rh - 8, cg.center().y() - rh // 2))
        self._edge_rail.move(x, y)
        self._edge_rail.raise_()

    def showEvent(self, ev) -> None:
        super().showEvent(ev)
        if hasattr(self, "_edge_rail"):
            QTimer.singleShot(0, self._position_edge_rail)

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        if hasattr(self, "_bot_bar") and hasattr(self, "_touch_mode"):
            self._apply_dock_sizes()
        self._position_edge_rail()
        if hasattr(self, "_input_sheet") and self._input_sheet.isVisible():
            self._input_sheet.recenter()
        if hasattr(self, "_period_card") and self._period_card.isVisible():
            self._period_card.position_over_parent()
        self._position_floating_bars()

    def set_edge_rail_visible(self, visible: bool) -> None:
        self._edge_rail_visible = bool(visible)
        self._edge_rail.setVisible(self._edge_rail_visible)
        self._position_edge_rail()
        if self._edge_rail_visible:
            QTimer.singleShot(0, self._position_edge_rail)

    def swap_edge_rail_side(self, persist: bool = True) -> None:
        self._edge_rail_side = "left" if self._edge_rail_side == "right" else "right"
        if persist:
            try:
                from memory.config_manager import save_edge_rail_side
                save_edge_rail_side(self._edge_rail_side)
            except Exception:
                pass
        self._position_edge_rail()
        self._flash_status(f"Edge rail moved to {self._edge_rail_side}")

    def _apply_dock_sizes(self) -> None:
        """Pick roomy touch sizes that fit cleanly without clipping on both 1366px and 1080p+/4K IFPs."""
        on = self._touch_mode
        wide = self.width() >= 1520
        if on and wide:
            chip_px, icon_px, dot_px, mini_px, dock_h, sl_w = 48, 22, 40, 44, 70, 92
        elif on:
            chip_px, icon_px, dot_px, mini_px, dock_h, sl_w = 42, 20, 34, 38, 62, 62
        else:
            chip_px, icon_px, dot_px, mini_px, dock_h, sl_w = 40, 18, 34, 34, 58, 56
        for b in self._tool_btns.values():
            b.set_touch_size(chip_px, icon_px)
        for d in self._color_dots.values():
            d.set_touch_size(dot_px)
        for mb in getattr(self, "_dock_mini_btns", []):
            mb.setFixedSize(mini_px, mini_px)
        self._zoom_btn.setFixedHeight(mini_px)
        self._bot_bar.setFixedHeight(dock_h)
        self._size_slider.setFixedWidth(sl_w)
        self._size_slider.setStyleSheet(slider_css(touch=on))
        for sl in self._sim_sliders.values():
            sl.setStyleSheet(slider_css(touch=on))

    def set_touch_mode(self, enabled: bool, persist: bool = True) -> None:
        """Toggle Windows Touchscreen Smart Board (IFP) ergonomics."""
        on = bool(enabled)
        self._touch_mode = on
        if hasattr(self, "_touch_btn"):
            self._touch_btn.setChecked(on)
            self._touch_btn.setText("Touch IFP" if on else "Touch")
            self._touch_btn.setStyleSheet(
                f"QPushButton {{ background: {C.PRI if on else C.SURFACE};"
                f" color: {C.BG if on else C.TEXT_MED};"
                f" border: 1px solid {C.PRI if on else C.BORDER};"
                " border-radius: 11px; padding: 0 11px; }}"
                f"QPushButton:hover {{ border-color: {C.BORDER_A}; }}"
            )
        self._apply_dock_sizes()
        self.canvas.big_class = on
        self.set_edge_rail_visible(on)
        if persist:
            try:
                from memory.config_manager import save_touch_board_mode
                save_touch_board_mode(on)
            except Exception:
                pass
            self._flash_status("Touch IFP Mode ON (Edge Rail + Palm Reject)" if on else "Compact desktop layout")

    def _build_lessons_drawer(self) -> QFrame:
        d = QFrame()
        d.setObjectName("BoardLessonsDrawer")
        d.setFixedWidth(290)
        d.setStyleSheet(
            f"#BoardLessonsDrawer {{ background: {C.PANEL}; border: 1px solid {C.BORDER};"
            " border-radius: 22px; }"
        )
        lay = QVBoxLayout(d)
        lay.setContentsMargins(14, 12, 14, 14)
        lay.setSpacing(8)
        hdr = QHBoxLayout()
        t = QLabel("Saved lessons")
        t.setFont(px_font(15, QFont.Weight.DemiBold))
        t.setStyleSheet(f"color: {C.TEXT}; background: transparent; border: none;")
        hdr.addWidget(t)
        hdr.addStretch(1)
        hdr.addWidget(PillActionButton("", lambda: self._lessons_drawer.hide(), icon="close", height=30, radius=10, ghost=True, compact=True))
        lay.addLayout(hdr)

        self._lesson_search = QLineEdit()
        self._lesson_search.setPlaceholderText("Search saved lessons...")
        self._lesson_search.setFont(px_font(12))
        self._lesson_search.setStyleSheet(input_css(10))
        self._lesson_search.textChanged.connect(self.refresh_lessons)
        lay.addWidget(self._lesson_search)

        self._lesson_list = QListWidget()
        self._lesson_list.setFont(px_font(12))
        self._lesson_list.setFrameShape(QFrame.Shape.NoFrame)
        self._lesson_list.setStyleSheet(
            f"QListWidget {{ background: transparent; color: {C.TEXT}; border: none; outline: 0; }}"
            f"QListWidget::item {{ padding: 8px 10px; border-radius: 12px; margin-bottom: 2px; }}"
            f"QListWidget::item:hover {{ background: {C.HOVER}; }}"
            f"QListWidget::item:selected {{ background: {C.SELECTED}; color: {C.TEXT}; }}"
            + scroll_css()
        )
        self._lesson_list.itemDoubleClicked.connect(self._open_selected_lesson)
        lay.addWidget(self._lesson_list, 1)

        row1 = QHBoxLayout()
        row1.setSpacing(6)
        row1.addWidget(PillActionButton("Open", self._open_selected_lesson, height=34, radius=12))
        row1.addWidget(PillActionButton("New", self.new_lesson, height=34, radius=12, ghost=True))
        lay.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(6)
        row2.addWidget(PillActionButton("Folder", self._open_selected_folder, height=32, radius=10, ghost=True))
        row2.addWidget(PillActionButton("Ask AI", self._ask_selected_lesson, height=32, radius=10, ghost=True))
        row2.addWidget(PillActionButton("Delete", self._delete_selected_lesson, height=32, radius=10, ghost=True))
        lay.addLayout(row2)
        return d

    def _menu_css(self) -> str:
        pad = "13px 18px" if self._touch_mode else "11px 15px"
        fs = "14px" if self._touch_mode else "13px"
        return (
            f"QMenu {{ background: {C.CARD_BG}; color: {C.TEXT}; font-size: {fs};"
            f" border: 1px solid {C.BORDER_A}; border-radius: 16px; padding: 6px; }}"
            f"QMenu::item {{ padding: {pad}; border-radius: 10px; }}"
            f"QMenu::item:selected {{ background: {C.SELECTED}; }}"
        )

    def _open_bg_menu(self) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(self._menu_css())
        for key, label in BOARD_BACKGROUNDS:
            act = menu.addAction(("✓ " if self.canvas.bg_mode == key else "") + label)
            act.triggered.connect(lambda _=False, k=key: self._set_bg_mode(k))
        menu.addSeparator()
        c_act = menu.addAction("Custom background colour...")
        c_act.triggered.connect(self._pick_bg_color)
        i_act = menu.addAction("Set background image...")
        i_act.triggered.connect(self._pick_bg_image)
        if self.canvas.page.get("bg_image"):
            clr = menu.addAction("Clear background image")
            clr.triggered.connect(self._clear_bg_image)
        menu.addSeparator()
        hw_menu = menu.addMenu("Handwriting font")
        hw_menu.setStyleSheet(self._menu_css())
        for fn in available_handwriting_fonts():
            fa = hw_menu.addAction(("✓ " if self.canvas.hw_font == fn else "") + fn)
            fa.triggered.connect(lambda _=False, f=fn: self._set_hw_font(f))
        menu.exec(self._bg_btn.mapToGlobal(self._bg_btn.rect().topLeft()))

    def _set_bg_mode(self, mode: str) -> None:
        self.canvas.bg_mode = mode
        self.canvas.invalidate_cache()
        self.canvas.update()
        self._mark_dirty()

    def _pick_bg_color(self) -> None:
        cur, _, _ = _bg_colors(self.canvas.bg_mode, self.canvas.custom_bg_rgb)
        col = QColorDialog.getColor(cur, self, "Choose board background colour")
        if col.isValid():
            self.canvas.custom_bg_rgb = (col.red(), col.green(), col.blue())
            self._set_bg_mode("custom")

    def _pick_bg_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose background image", "", "Images (*.png *.jpg *.jpeg *.bmp *.webp)"
        )
        if path:
            self.canvas.add_image(path, as_bg=True)

    def _clear_bg_image(self) -> None:
        self.canvas.page["bg_image"] = ""
        self.canvas.invalidate_cache()
        self.canvas.update()
        self._mark_dirty()

    def _set_hw_font(self, fam: str) -> None:
        self.canvas.hw_font = fam
        self._flash_status(f"Handwriting: {fam}")

    def _open_image_browser(self) -> None:
        dlg = BoardImageBrowser(initial_query=self.title_in.text().strip(), parent=self)
        dlg.image_selected.connect(lambda p: (self.canvas.add_image(p), self._flash_status("Image added to board.")))
        dlg.exec()

    def _import_pdf(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import PDF slides onto board", "", "PDF Files (*.pdf)")
        if not path:
            return
        try:
            import pymupdf as _pdf
        except ImportError:
            try:
                import fitz as _pdf
            except ImportError:
                self._flash_status("PDF import requires pymupdf.")
                return
        try:
            doc = _pdf.open(path)
            folder = lesson_folder(self.lesson_id) / "slides"
            folder.mkdir(parents=True, exist_ok=True)
            n = min(20, len(doc))
            first_idx = self.canvas.page_idx
            for i in range(n):
                pg = doc[i]
                pix = pg.get_pixmap(dpi=200)
                out = folder / f"slide_{i + 1:02d}.png"
                pix.save(str(out))
                if i == 0 and not (self.canvas.page["strokes"] or self.canvas.page["shapes"] or self.canvas.page["texts"]):
                    self.canvas.page["bg_image"] = str(out)
                    self.canvas.invalidate_cache()
                    first_idx = self.canvas.page_idx
                else:
                    self.canvas.add_page(title=f"Slide {i + 1}", bg_image=str(out))
                    if i == 0:
                        first_idx = self.canvas.page_idx
            doc.close()
            # Land cleanly on Page 1 centered at 100% (never stuck on the last slide!)
            self.canvas.set_page(first_idx)
            self.canvas.reset_view()
            self._zoom_btn.setText("100%")
            self._sync_page_label()
            self._flash_status(f"Imported {n} PDF page(s)")
        except Exception as exc:
            self._flash_status(f"PDF import failed: {exc}")

    def _sync_zoom_label(self, z: float) -> None:
        if hasattr(self, "_zoom_btn"):
            self._zoom_btn.setText(f"{int(round(float(z) * 100))}%")

    def _zoom(self, factor: float) -> None:
        if factor == 0.0:
            self.canvas.fit_content()
        else:
            self.canvas.zoom_by(factor)
        self._sync_zoom_label(self.canvas.zoom)

    def _open_tools_menu(self) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(self._menu_css())

        # Extra drawing modes
        extra = menu.addMenu("Extra pens & pointers")
        extra.setStyleSheet(self._menu_css())
        for key, label in (
            ("lasso", "Lasso / Circle-to-Action"),
            ("chalk", "Chalk Brush"),
            ("magic", "Magic Pen (snap shapes)"),
            ("laser", "Laser Pointer"),
        ):
            act = extra.addAction(("✓ " if self.canvas.tool == key else "") + label)
            act.triggered.connect(lambda _=False, k=key: self._select_tool(k))

        lasso_top = menu.addAction(("✓ " if self.canvas.tool == "lasso" else "") + "Lasso / Circle-to-Action")
        lasso_top.triggered.connect(lambda: self._select_tool("lasso"))

        inst_menu = menu.addMenu("Geometry Instruments")
        inst_menu.setStyleSheet(self._menu_css())
        ra = inst_menu.addAction(("✓ " if self.canvas.instruments.ruler.visible else "") + "Virtual Ruler (cm + snap)")
        ra.triggered.connect(lambda: self.toggle_instrument("ruler"))
        pa = inst_menu.addAction(("✓ " if self.canvas.instruments.protractor.visible else "") + "Virtual Protractor (angles)")
        pa.triggered.connect(lambda: self.toggle_instrument("protractor"))
        ca = inst_menu.addAction(("✓ " if self.canvas.instruments.compass.visible else "") + "Virtual Compass (circles)")
        ca.triggered.connect(lambda: self.toggle_instrument("compass"))
        if self.canvas.instruments.any_visible():
            inst_menu.addSeparator()
            inst_menu.addAction("Hide all instruments").triggered.connect(lambda: self.toggle_instrument("none"))

        pm_act = menu.addAction(("✓ " if self.canvas.practice_mode else "") + "Split-Board Practice Mode")
        pm_act.triggered.connect(lambda: self.set_practice_mode(not self.canvas.practice_mode))

        menu.addAction("Draw AI diagram...").triggered.connect(self._prompt_draw_ai)
        lab_menu = menu.addMenu("Interactive Lab (live sliders)")
        lab_menu.setStyleSheet(self._menu_css())
        lab_menu.addAction("Parabola Lab (a, b, c)").triggered.connect(lambda: self.open_lab("parabola"))
        lab_menu.addAction("Concave Mirror Lab (u, f)").triggered.connect(lambda: self.open_lab("concave_mirror"))
        if self._sim_kind:
            lab_menu.addAction("Pin current view to page").triggered.connect(self.pin_active_lab)
            lab_menu.addAction("Close Interactive Lab").triggered.connect(self.close_lab)
        menu.addAction("Toggle Ambient Stage Partner").triggered.connect(
            lambda: self.lesson_control_requested.emit("toggle_ambient")
        )
        menu.addAction("Open Backstage Glass (teacher phone)").triggered.connect(
            lambda: self.lesson_control_requested.emit("open_backstage")
        )
        tm = menu.addAction(("✓ " if self._touch_mode else "") + "Touch IFP Mode (large buttons && palm reject)")
        tm.triggered.connect(lambda: self.set_touch_mode(not self._touch_mode, persist=True))
        er = menu.addAction(("✓ " if self._edge_rail_visible else "") + "Floating Edge Rail (chest-height)")
        er.triggered.connect(lambda: self.set_edge_rail_visible(not self._edge_rail_visible))
        menu.addAction(f"Move Edge Rail to {'left' if self._edge_rail_side == 'right' else 'right'}").triggered.connect(
            lambda: self.swap_edge_rail_side(persist=True)
        )
        menu.addAction("Introduce Veridic to class").triggered.connect(
            lambda: self.lesson_control_requested.emit("intro")
        )
        menu.addAction("Spot the Bug (active recall)").triggered.connect(
            lambda: self.lesson_control_requested.emit("spot_bug")
        )
        menu.addAction("Send Exit Quiz to Telegram").triggered.connect(
            lambda: self.lesson_control_requested.emit("send_quiz")
        )
        menu.addAction("Send board PDF to Telegram").triggered.connect(
            lambda: self.lesson_control_requested.emit("send_pdf")
        )
        menu.addAction("Background & handwriting font...").triggered.connect(self._open_bg_menu)
        menu.addAction("Insert web image...").triggered.connect(self._open_image_browser)
        menu.addAction("Subject templates...").triggered.connect(self._open_subject_menu)
        menu.addSeparator()

        cov = menu.addAction(("✓ " if self.canvas.cover_on else "") + "Screen Cover (reveal shade)")
        cov.triggered.connect(self._toggle_cover)
        spt = menu.addAction(("✓ " if self.canvas.spotlight_on else "") + "Spotlight Focus")
        spt.triggered.connect(self._toggle_spotlight)
        mm = menu.addAction(("✓ " if self.canvas.show_minimap else "") + "Navigation Minimap")
        mm.triggered.connect(self._toggle_minimap)
        tmr = menu.addAction("Pause class timer" if self._timer_running else "Start 5-min class timer")
        tmr.triggered.connect(self._cycle_timer)
        menu.addSeparator()
        clr = menu.addAction("Clear current page")
        clr.triggered.connect(lambda: (self.canvas.clear_page(), self._flash_status("Page cleared")))

        pos = self._tools_btn.mapToGlobal(self._tools_btn.rect().topLeft())
        menu.exec(pos)

    def keyPressEvent(self, ev) -> None:
        k = ev.key()
        mods = ev.modifiers()
        if k == Qt.Key.Key_PageDown:
            self._go_page(self.canvas.page_idx + 1)
            return
        if k == Qt.Key.Key_PageUp:
            self._go_page(self.canvas.page_idx - 1)
            return
        if mods & Qt.KeyboardModifier.ControlModifier:
            if k == Qt.Key.Key_Z:
                if mods & Qt.KeyboardModifier.ShiftModifier:
                    self.canvas.redo()
                else:
                    self.canvas.undo()
                return
            if k == Qt.Key.Key_Y:
                self.canvas.redo()
                return
            if k in (Qt.Key.Key_Equal, Qt.Key.Key_Plus):
                self._zoom(1.2)
                return
            if k == Qt.Key.Key_Minus:
                self._zoom(1.0 / 1.2)
                return
            if k == Qt.Key.Key_0:
                self._zoom(0.0)
                return
        super().keyPressEvent(ev)

    def _open_subject_menu(self) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(self._menu_css())
        for subj, items in subject_kits().items():
            sub = menu.addMenu(subj)
            sub.setStyleSheet(self._menu_css())
            for key, label in items:
                act = sub.addAction(label)
                act.triggered.connect(lambda _=False, k=key, lb=label: (
                    self.canvas.apply_template(k),
                    self._flash_status(f"Inserted {lb}"),
                ))
        menu.exec(self._subj_btn.mapToGlobal(self._subj_btn.rect().topLeft()))

    def _toggle_cover(self) -> None:
        self.canvas.cover_on = not self.canvas.cover_on
        self.canvas.update()

    def _toggle_spotlight(self) -> None:
        self.canvas.spotlight_on = not self.canvas.spotlight_on
        self.canvas.update()

    def _toggle_minimap(self) -> None:
        self.canvas.show_minimap = not self.canvas.show_minimap
        self.canvas.update()

    # ── Lasso Action Bar, Geometry Instrument Bar & Split-Board Practice Bar ─
    def _floating_pill_bar(self, obj_name: str) -> tuple[QFrame, QHBoxLayout]:
        bar = QFrame(self)
        bar.setObjectName(obj_name)
        bar.setStyleSheet(
            f"#{obj_name} {{ background: {C.CARD_BG}; border: 1.5px solid {C.BORDER_A};"
            " border-radius: 16px; }"
        )
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(6)
        bar.hide()
        return bar, lay

    def _bar_chip(self, label: str, slot, *, primary: bool = False, parent=None) -> QPushButton:
        b = QPushButton(label, parent)
        b.setMinimumHeight(34)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setFont(px_font(12, QFont.Weight.DemiBold if primary else QFont.Weight.Medium))
        b.setStyleSheet(btn_css("solid" if primary else "dim", align="center"))
        b.clicked.connect(slot)
        return b

    def _build_lasso_bar(self) -> QFrame:
        bar, lay = self._floating_pill_bar("BoardLassoBar")
        lay.addWidget(self._bar_chip("Solve", lambda: self._run_lasso_action("solve"), primary=True, parent=bar))
        lay.addWidget(self._bar_chip("Hint", lambda: self._run_lasso_action("hint"), parent=bar))
        lay.addWidget(self._bar_chip("Check", lambda: self._run_lasso_action("check"), parent=bar))
        lay.addWidget(self._bar_chip("Hindi / ગુજરાતી", lambda: self._run_lasso_action("translate"), parent=bar))
        lay.addWidget(self._bar_chip("Tag HW", lambda: self._run_lasso_action("tag_hw"), parent=bar))
        lay.addWidget(self._bar_chip("×", self.canvas.clear_lasso, parent=bar))
        bar.adjustSize()
        return bar

    def _build_instrument_bar(self) -> QFrame:
        bar, lay = self._floating_pill_bar("BoardInstrumentBar")
        self._inst_stamp_btn = self._bar_chip("Stamp Angle", self.canvas.stamp_protractor_angle, primary=True, parent=bar)
        self._inst_circle_btn = self._bar_chip("Draw Circle", self.canvas.draw_compass_circle, primary=True, parent=bar)
        lay.addWidget(self._inst_stamp_btn)
        lay.addWidget(self._inst_circle_btn)
        lay.addWidget(self._bar_chip("Hide Tools", lambda: self.toggle_instrument("none"), parent=bar))
        bar.adjustSize()
        return bar

    def _build_practice_bar(self) -> QFrame:
        bar, lay = self._floating_pill_bar("BoardPracticeBar")
        lay.addWidget(self._bar_chip("Hint", lambda: self._run_practice_ai("hint"), primary=True, parent=bar))
        lay.addWidget(self._bar_chip("Check", lambda: self._run_practice_ai("check"), parent=bar))
        lay.addWidget(self._bar_chip("Clear Zone", self._clear_practice_zone, parent=bar))
        self._practice_lock_btn = self._bar_chip("Unlock Left", self._toggle_practice_lock, parent=bar)
        lay.addWidget(self._practice_lock_btn)
        lay.addWidget(self._bar_chip("Exit Split", lambda: self.set_practice_mode(False), parent=bar))
        bar.adjustSize()
        return bar

    def _position_floating_bars(self) -> None:
        cg = self.canvas.geometry()
        if cg.width() < 80:
            return
        if hasattr(self, "_inst_bar") and self._inst_bar.isVisible():
            self._inst_bar.adjustSize()
            x = cg.left() + (cg.width() - self._inst_bar.width()) // 2
            self._inst_bar.move(max(cg.left() + 8, x), cg.top() + 12)
            self._inst_bar.raise_()
        if hasattr(self, "_practice_bar") and self._practice_bar.isVisible():
            self._practice_bar.adjustSize()
            x = cg.right() - self._practice_bar.width() - 14
            y = cg.bottom() - self._practice_bar.height() - 14
            self._practice_bar.move(max(cg.left() + 8, x), max(cg.top() + 8, y))
            self._practice_bar.raise_()
        if hasattr(self, "_warmup_bar") and self._warmup_bar.isVisible():
            self._warmup_bar.adjustSize()
            wx = cg.right() - self._warmup_bar.width() - 16
            wy = cg.top() + 14
            self._warmup_bar.move(max(cg.left() + 8, wx), max(cg.top() + 8, wy))
            self._warmup_bar.raise_()
        if hasattr(self, "_lasso_bar") and self._lasso_bar.isVisible() and self._lasso_rect_active is not None:
            self._lasso_bar.adjustSize()
            pt_bot = self.canvas._to_screen(self._lasso_rect_active.center().x(), self._lasso_rect_active.bottom())
            lx = int(cg.left() + pt_bot.x() - self._lasso_bar.width() / 2.0)
            ly = int(cg.top() + pt_bot.y() + 12.0)
            lx = max(cg.left() + 10, min(cg.right() - self._lasso_bar.width() - 10, lx))
            if ly + self._lasso_bar.height() > cg.bottom() - 10:
                pt_top = self.canvas._to_screen(self._lasso_rect_active.center().x(), self._lasso_rect_active.top())
                ly = max(cg.top() + 10, int(cg.top() + pt_top.y() - self._lasso_bar.height() - 12.0))
            self._lasso_bar.move(lx, ly)
            self._lasso_bar.raise_()

    def _on_lasso_selected(self, rect, text: str) -> None:
        if rect is None:
            self._lasso_rect_active = None
            self._lasso_text_active = ""
            self._lasso_bar.hide()
            return
        self._lasso_rect_active = rect
        self._lasso_text_active = str(text or "")
        self._lasso_bar.show()
        self._position_floating_bars()

    def toggle_instrument(self, kind: str) -> None:
        k = str(kind or "").strip().lower()
        ins = self.canvas.instruments
        vr = self.canvas.visible_world_rect()
        cx, cy = vr.center().x(), vr.center().y()
        if k == "none":
            ins.hide_all()
        elif k == "ruler":
            ins.ruler.visible = not ins.ruler.visible
            if ins.ruler.visible:
                ins.ruler.cx, ins.ruler.cy = cx, cy + 70.0
        elif k == "protractor":
            ins.protractor.visible = not ins.protractor.visible
            if ins.protractor.visible:
                ins.protractor.cx, ins.protractor.cy = cx, cy + 60.0
        elif k == "compass":
            ins.compass.visible = not ins.compass.visible
            if ins.compass.visible:
                ins.compass.cx, ins.compass.cy = cx, cy
        self._inst_stamp_btn.setVisible(ins.protractor.visible)
        self._inst_circle_btn.setVisible(ins.compass.visible)
        self._inst_bar.setVisible(ins.any_visible())
        self._position_floating_bars()
        self.canvas.update()

    def set_practice_mode(self, enabled: bool) -> None:
        self.canvas.set_practice_mode(enabled)
        self._practice_bar.setVisible(bool(enabled))
        self._practice_lock_btn.setText("Unlock Left" if self.canvas.practice_locked else "Lock Left")
        self._position_floating_bars()
        self._flash_status("Split-Board Practice ON" if enabled else "Split-Board closed")

    def _toggle_practice_lock(self) -> None:
        self.canvas.practice_locked = not self.canvas.practice_locked
        self._practice_lock_btn.setText("Unlock Left" if self.canvas.practice_locked else "Lock Left")
        self.canvas.update()

    def _clear_practice_zone(self) -> None:
        n = self.canvas.clear_practice_right_zone()
        self._flash_status(f"Cleared {n} student item(s)" if n else "Try Zone is already clear")

    def _run_lasso_action(self, mode: str) -> None:
        rect = self._lasso_rect_active
        if rect is None:
            return
        if mode == "tag_hw":
            self.canvas.tag_hw_region(rect, label="HW")
            self.canvas.clear_lasso()
            self._flash_status("Tagged as HW (included in PDF bounds)")
            return
        png_bytes = self.canvas.extract_region_png(rect)
        txt_hint = self._lasso_text_active
        self.canvas.clear_lasso()
        target_x = rect.right() + 48.0
        target_y = rect.top()
        prompts = {
            "solve": "Solve or explain the circled handwritten problem step by step in crisp plain-text lines (no markdown **).",
            "hint": "Give ONLY ONE short encouraging hint or first step for the circled problem — DO NOT spoil the final answer. Max 3 short lines, plain text.",
            "check": "Carefully check every step inside this circled region for algebra/sign/concept mistakes. Report concisely in 2-4 plain-text lines.",
            "translate": "Provide a crisp bilingual glossary for the key terms/heading in this circled region in English, Hindi (Devanagari), and Gujarati. Format: English -> Hindi | Gujarati. Plain text, max 6 lines.",
        }
        prompt = prompts.get(mode, prompts["solve"])
        if txt_hint:
            prompt += f"\nDetected board text:\n{txt_hint}"
        self._flash_status(f"Veridic is running {mode}...")

        def worker():
            try:
                from core.gemini import FAST, text as g_text
                from google.genai import types as g_types
                ans = g_text([prompt, g_types.Part.from_bytes(data=png_bytes, mime_type="image/png")], tier=FAST)
                if not ans or not ans.strip():
                    self._ai_done_sig.emit("status", "AI unavailable offline — try again when connected.")
                    return
                payload = json.dumps({"text": ans.strip(), "x": target_x, "y": target_y, "mode": mode})
                self._ai_done_sig.emit("place_note", payload)
            except Exception as exc:
                self._ai_done_sig.emit("status", f"AI unavailable: {exc}")
        threading.Thread(target=worker, daemon=True).start()

    def _run_practice_ai(self, mode: str) -> None:
        vr = self.canvas.visible_world_rect()
        png_bytes = self.canvas.extract_region_png(vr, width=1440, height=900)
        tx = self.canvas.practice_split_x + 36.0
        ty = vr.top() + 80.0
        if mode == "hint":
            prompt = (
                "The left side of this board is the teacher's Worked Example and the right side is a student's Try Zone. "
                "Give ONLY ONE gentle, encouraging hint to help the student continue WITHOUT spoiling the final answer. "
                "Max 3 short plain-text lines."
            )
        else:
            prompt = (
                "The left side of this board is the Worked Example and the right side is the student's attempt. "
                "Check the student's work kindly: praise what is right and pinpoint any single mistake clearly. "
                "Max 4 short plain-text lines."
            )
        self._flash_status("Checking student Try Zone...")

        def worker():
            try:
                from core.gemini import FAST, text as g_text
                from google.genai import types as g_types
                ans = g_text([prompt, g_types.Part.from_bytes(data=png_bytes, mime_type="image/png")], tier=FAST)
                if not ans or not ans.strip():
                    self._ai_done_sig.emit("status", "AI unavailable offline — try again when connected.")
                    return
                payload = json.dumps({"text": ans.strip(), "x": tx, "y": ty, "mode": mode})
                self._ai_done_sig.emit("place_note", payload)
            except Exception as exc:
                self._ai_done_sig.emit("status", f"AI unavailable: {exc}")
        threading.Thread(target=worker, daemon=True).start()

    def _select_tool(self, tool: str) -> None:
        self.canvas.tool = tool
        for k, b in self._tool_btns.items():
            b.setChecked(k == tool)
        for k, b in getattr(self, "_edge_tool_btns", {}).items():
            b.setChecked(k == tool)
        self.canvas.setCursor(Qt.CursorShape.OpenHandCursor if tool == "pan" else Qt.CursorShape.CrossCursor)

    def _select_ink(self, key: str) -> None:
        self.canvas.ink = key
        for k, d in self._color_dots.items():
            d.setChecked(k == key)

    def _go_page(self, idx: int) -> None:
        self.canvas.set_page(idx)
        self._sync_page_label()

    def _add_page(self) -> None:
        self.canvas.add_page()
        self._sync_page_label()

    def _clear_sim_sliders(self) -> None:
        while self._sim_sliders_lay.count():
            item = self._sim_sliders_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self._sim_sliders.clear()
        self._sim_val_lbls.clear()

    def _add_sim_slider(self, key: str, label: str, lo: int, hi: int, val: int, fmt_fn) -> None:
        lbl = QLabel(f"{label} = {fmt_fn(val)}")
        lbl.setFont(px_font(11, QFont.Weight.DemiBold))
        lbl.setMinimumWidth(68)
        lbl.setStyleSheet(f"color: {C.TEXT}; background: transparent; border: none;")
        sl = QSlider(Qt.Orientation.Horizontal)
        sl.setRange(lo, hi)
        sl.setValue(val)
        sl.setMinimumWidth(84)
        sl.setMaximumWidth(150)
        sl.setStyleSheet(slider_css(touch=self._touch_mode))
        sl.valueChanged.connect(lambda v, k=key, lb=lbl, lt=label, fn=fmt_fn: (
            lb.setText(f"{lt} = {fn(v)}"),
            self._update_active_lab(),
        ))
        self._sim_sliders_lay.addWidget(lbl)
        self._sim_sliders_lay.addWidget(sl)
        self._sim_sliders[key] = sl
        self._sim_val_lbls[key] = lbl

    def open_lab(self, kind: str, params: dict[str, Any] | None = None) -> bool:
        """Open a live interactive Parabola or Concave Mirror simulation with real sliders."""
        k = str(kind or "").strip().lower()
        p = params if isinstance(params, dict) else {}
        if k in ("quadratic", "parabola_lab"):
            k = "parabola"
        elif k in ("mirror", "mirror_lab", "concave"):
            k = "concave_mirror"
        if k not in ("parabola", "concave_mirror"):
            return False
        self._sim_kind = k
        self._clear_sim_sliders()
        if k == "parabola":
            self._sim_pill.setText("PARABOLA LAB")
            a0 = int(round(float(p.get("a", 1.0)) * 10))
            b0 = int(round(float(p.get("b", -5.0)) * 2))
            c0 = int(round(float(p.get("c", 6.0)) * 2))
            self._add_sim_slider("a", "a", -30, 30, max(-30, min(30, a0)), lambda v: f"{v / 10.0:.1f}")
            self._add_sim_slider("b", "b", -16, 16, max(-16, min(16, b0)), lambda v: f"{v / 2.0:.1f}")
            self._add_sim_slider("c", "c", -16, 16, max(-16, min(16, c0)), lambda v: f"{v / 2.0:.1f}")
        else:
            self._sim_pill.setText("MIRROR LAB")
            u0 = int(round(float(p.get("u", 36.0))))
            f0 = int(round(float(p.get("f", 15.0))))
            self._add_sim_slider("u", "u", 5, 60, max(5, min(60, u0)), lambda v: f"{v}cm")
            self._add_sim_slider("f", "f", 10, 25, max(10, min(25, f0)), lambda v: f"{v}cm")
        self._sim_bar.show()
        self._update_active_lab()
        self._flash_status("Interactive Lab live — drag sliders or Pin to page")
        return True

    def _update_active_lab(self) -> None:
        if not self._sim_kind:
            return
        from core import board_simulations as bsim
        if self._sim_kind == "parabola":
            a = self._sim_sliders["a"].value() / 10.0
            b = self._sim_sliders["b"].value() / 2.0
            c = self._sim_sliders["c"].value() / 2.0
            spec = bsim.parabola_state(a=a, b=b, c=c)
            d_txt = "n/a" if spec["discriminant"] is None else f"{spec['discriminant']:.1f}"
            self._sim_readout_lbl.setText(f"{spec['equation']}  ·  D = {d_txt}")
        else:
            u = float(self._sim_sliders["u"].value())
            f = float(self._sim_sliders["f"].value())
            spec = bsim.concave_mirror_state(u_cm=u, f_cm=f)
            v_txt = "∞" if spec["v_cm"] is None else f"{spec['v_cm']:.1f}cm"
            self._sim_readout_lbl.setText(f"v = {v_txt}  ·  {spec['nature']}")
        self.canvas.set_simulation(spec)

    def set_lab_params(self, params: dict[str, Any]) -> bool:
        if not self._sim_kind or not isinstance(params, dict):
            return False
        if self._sim_kind == "parabola":
            if "a" in params:
                self._sim_sliders["a"].setValue(max(-30, min(30, int(round(float(params["a"]) * 10)))))
            if "b" in params:
                self._sim_sliders["b"].setValue(max(-16, min(16, int(round(float(params["b"]) * 2)))))
            if "c" in params:
                self._sim_sliders["c"].setValue(max(-16, min(16, int(round(float(params["c"]) * 2)))))
        else:
            if "u" in params:
                self._sim_sliders["u"].setValue(max(5, min(60, int(round(float(params["u"]))))))
            if "f" in params:
                self._sim_sliders["f"].setValue(max(10, min(25, int(round(float(params["f"]))))))
        return True

    def pin_active_lab(self) -> bool:
        if not self._sim_kind:
            return False
        self._ensure_clean_page_for_ai(title=self._sim_pill.text().title())
        ok = self.canvas.pin_simulation()
        if ok:
            self._sim_kind = ""
            self._sim_bar.hide()
            self._flash_status("Pinned simulation onto board page")
        return ok

    def close_lab(self) -> None:
        self._sim_kind = ""
        self._sim_bar.hide()
        self.canvas.set_simulation(None)

    def update_ambient_badge(self, ambient_snap: dict[str, Any] | None) -> None:
        snap = ambient_snap or {}
        on = bool(snap.get("enabled"))
        n = int(snap.get("pending_count") or 0)
        if not on and n == 0:
            self._ambient_pill.hide()
            return
        self._ambient_pill.show()
        if n > 0:
            self._ambient_pill.setText(f"Ambient · {n} held")
            self._ambient_pill.setStyleSheet(
                f"QPushButton {{ background: {C.CARD_BG}; color: {C.AMB};"
                f" border: 1px solid {C.AMB}; border-radius: 10px; padding: 0 9px; }}"
                f"QPushButton:hover {{ background: {C.HOVER}; }}"
            )
        else:
            self._ambient_pill.setText("Ambient ON")
            self._ambient_pill.setStyleSheet(
                f"QPushButton {{ background: {C.CARD_BG}; color: {C.GREEN};"
                f" border: 1px solid {C.GREEN}; border-radius: 10px; padding: 0 9px; }}"
                f"QPushButton:hover {{ background: {C.HOVER}; }}"
            )

    def _emit_pause_toggle(self) -> None:
        self.lesson_control_requested.emit("resume" if self._lesson_paused else "pause")

    def update_lesson_bar(self, snapshot: dict[str, Any] | None) -> None:
        """Show/update or hide the calm co-teacher live lesson strip."""
        snap = snapshot or {}
        state = str(snap.get("state") or "idle").lower()
        if state == "idle":
            self._lesson_bar.hide()
            self._lesson_paused = False
            return
        self._lesson_bar.show()
        self._lesson_paused = (state == "paused")
        badge_map = {
            "introducing": ("INTRO", C.PRI),
            "writing": ("WRITING", C.AMB),
            "explaining": ("EXPLAINING", C.GREEN),
            "paused": ("PAUSED", C.AMB),
            "detour": ("DETOUR", C.ACC2),
            "completed": ("DONE", C.GREEN),
        }
        txt, col = badge_map.get(state, (state.upper(), C.PRI))
        self._lesson_state_pill.setText(txt)
        self._lesson_state_pill.setStyleSheet(
            f"color: {C.BG}; background: {col}; border-radius: 8px; padding: 3px 8px;"
        )
        topic = str(snap.get("topic") or "Classroom Session").strip()
        s_num = int(snap.get("section_num") or 0)
        s_tot = int(snap.get("total_sections") or 0)
        s_title = str(snap.get("section_title") or "").strip()
        if state == "detour":
            dq = str(snap.get("detour_question") or "Student doubt").strip()
            self._lesson_meta_lbl.setText(f"Detour canvas — {dq[:64]}")
        elif s_tot > 0:
            tail = f" · {s_title}" if s_title else ""
            self._lesson_meta_lbl.setText(f"Page {s_num} / {s_tot} · {topic}{tail}"[:92])
        else:
            self._lesson_meta_lbl.setText(topic[:92])
        self._lb_pause_btn.setText("Resume" if self._lesson_paused else "Pause")
        in_detour = (state == "detour")
        self._lb_detour_btn.setVisible(not in_detour and state != "completed")
        self._lb_promote_btn.setVisible(in_detour)
        self._lb_dismiss_btn.setVisible(in_detour)
        self._lb_next_btn.setVisible(not in_detour and s_num < s_tot)
        self._lb_prev_btn.setVisible(not in_detour and s_num > 1)
        self._lb_quiz_btn.setVisible(not in_detour and (state == "completed" or (s_tot > 0 and s_num >= s_tot)))

    def get_taught_text(self, include_detours: bool = False) -> str:
        """Extract clean written text from official taught board pages for exit quizzes."""
        chunks: list[str] = []
        for idx, pg in enumerate(self.canvas.pages, start=1):
            if not include_detours and pg.get("is_detour", False):
                continue
            lines: list[str] = []
            title = str(pg.get("title") or "").strip()
            if title and not title.lower().startswith("page "):
                lines.append(title)
            ai_txt = str(pg.get("ai_text") or "").strip()
            if ai_txt:
                lines.append(ai_txt)
            else:
                for t in (pg.get("texts") or []):
                    raw = str(t.get("text") or "").strip()
                    if raw and not raw.lower().startswith("tip:"):
                        lines.append(raw)
            if lines:
                chunks.append(f"--- Page {idx} ---\n" + "\n".join(lines))
        return "\n\n".join(chunks).strip()

    def start_detour(self, question: str = "") -> int:
        """Open a temporary Detour Canvas page so tangents don't clutter main PDF notes."""
        if not self.canvas.page.get("is_detour", False):
            self._detour_return_idx = self.canvas.page_idx
        title = f"Detour: {question.strip()[:40]}" if question.strip() else "Detour Doubt"
        idx = self.canvas.add_page(title=title, is_detour=True)
        self._sync_page_label()
        self._flash_status("Detour page open (excluded from PDF unless kept)")
        return idx

    def promote_detour(self) -> bool:
        if not self.canvas.page.get("is_detour", False):
            return False
        self.canvas.page["is_detour"] = False
        self._mark_dirty()
        self._flash_status("Detour page kept in lesson PDF")
        return True

    def dismiss_detour(self) -> bool:
        c = self.canvas
        if not c.page.get("is_detour", False) or len(c.pages) <= 1:
            return False
        drop_idx = c.page_idx
        c.stop_laser()
        c.finish_handwriting()
        c.pages.pop(drop_idx)
        c.undo_stacks.pop(drop_idx)
        c.redo_stacks.pop(drop_idx)
        c._page_targets.pop(drop_idx, None)
        target = max(0, min(len(c.pages) - 1, self._detour_return_idx))
        c.page_idx = target
        c.invalidate_cache()
        c.update()
        self._sync_page_label()
        self._flash_status("Returned to main lesson page")
        return True

    def _sync_page_label(self) -> None:
        tag = " (Detour)" if self.canvas.page.get("is_detour", False) else ""
        self._page_lbl.setText(f"{self.canvas.page_idx + 1} / {len(self.canvas.pages)}{tag}")

    def _mark_dirty(self) -> None:
        self._dirty = True
        self._save_status.setText("Unsaved")

    def _flash_status(self, msg: str) -> None:
        self._save_status.setText(str(msg or "")[:44])

    def _cycle_timer(self) -> None:
        if self._timer_running:
            self._timer_running = False
            self._countdown_tmr.stop()
            return
        if self._timer_left <= 0:
            self._timer_left = 300
        self._timer_running = True
        self._countdown_tmr.start()
        self._timer_lbl.show()
        self._render_timer()

    def _tick_timer(self) -> None:
        if self._timer_left > 0:
            self._timer_left -= 1
            self._render_timer()
        if self._timer_left <= 0:
            self._timer_running = False
            self._countdown_tmr.stop()
            QApplication.beep()
            self._flash_status("Time is up!")

    def _render_timer(self) -> None:
        m, s = divmod(max(0, self._timer_left), 60)
        self._timer_lbl.setText(f"{m:02d}:{s:02d}")

    def _autosave(self) -> None:
        if self._dirty and self.isVisible():
            self.save_current(run_ai=False)

    def new_lesson(self) -> None:
        self.canvas.finish_handwriting()
        self.lesson_id = new_lesson_id("Lesson")
        self.title_in.clear()
        self.canvas.pages = [_empty_page("Page 1")]
        self.canvas.undo_stacks = [[]]
        self.canvas.redo_stacks = [[]]
        self.canvas.page_idx = 0
        self.canvas.reset_view()
        self._dirty = False
        self._save_status.setText("New lesson")
        self._sync_page_label()

    def save_current(self, run_ai: bool = False, root: Path | None = None,
                     export_pdf_to: Path | None = None) -> dict[str, Any]:
        self.canvas.finish_handwriting()
        title = self.title_in.text().strip() or f"Lesson {time.strftime('%Y-%m-%d %H:%M')}"
        subject = self.subject_in.text().strip()
        grade = self.grade_in.text().strip()
        folder = lesson_folder(self.lesson_id, root=root)

        png_paths: list[str] = []
        for i in range(len(self.canvas.pages)):
            out_png = folder / f"page_{i + 1:02d}.png"
            self.canvas.render_page_png(i, out_png)
            png_paths.append(str(out_png))

        pdf_out = Path(export_pdf_to) if export_pdf_to is not None else (folder / pdf_filename(title))
        pdf_ok = False
        try:
            pdf_ok = self.canvas.export_study_pack_pdf(
                pdf_out,
                title=title,
                subject=subject,
                grade=grade,
                include_detours=False,
            )
        except Exception:
            try:
                pdf_ok = self.canvas.export_pdf(pdf_out, include_detours=False)
            except Exception:
                pdf_ok = False

        rec = save_lesson(
            self.lesson_id,
            title=title,
            subject=subject,
            grade=grade,
            pages=self.canvas.pages,
            bg_mode=self.canvas.bg_mode,
            png_paths=png_paths,
            pdf_path=(str(pdf_out) if pdf_ok else ""),
            root=root,
        )
        self._dirty = False
        self._save_status.setText(f"Saved {time.strftime('%H:%M')}" + (" + PDF" if pdf_ok else ""))
        if self._lessons_drawer.isVisible():
            self.refresh_lessons()
        self.lesson_saved.emit(rec)
        try:
            from core import school_hub
            school_hub.record_board_save_hook(
                title=title, subject=subject, grade=grade,
                pdf_path=(str(pdf_out) if pdf_ok else ""),
                pages=self.canvas.pages,
            )
        except Exception:
            pass
        if run_ai and png_paths:
            self._summarize_in_bg(rec["id"], png_paths[0], title, subject, grade)
        return rec

    def load_saved_lesson(self, lesson_id: str, root: Path | None = None) -> bool:
        self.canvas.finish_handwriting()
        rec = load_lesson(lesson_id, root=root)
        if not rec:
            return False
        self.lesson_id = rec["id"]
        self.title_in.setText(rec.get("title", ""))
        self.subject_in.setText(rec.get("subject", ""))
        self.grade_in.setText(rec.get("grade", ""))
        pages = rec.get("pages") or [_empty_page("Page 1")]
        self.canvas.pages = pages
        self.canvas.undo_stacks = [[] for _ in pages]
        self.canvas.redo_stacks = [[] for _ in pages]
        self.canvas.page_idx = 0
        self.canvas.bg_mode = str(rec.get("bg_mode") or "chalk_green")
        self.canvas.reset_view()
        self._dirty = False
        self._save_status.setText(f"Loaded {rec.get('page_count', len(pages))}p")
        self._sync_page_label()
        return True

    def prepare_lecture(self, brief: dict[str, Any], show_card: bool = True) -> None:
        """Open a fresh board titled for an upcoming lecture with the Opening Ritual Period Card."""
        b = dict(brief or {})
        self.canvas.finish_handwriting()
        sec = str(b.get("section_name") or "").strip()
        subj = str(b.get("subject") or "").strip()
        nxt = str(b.get("next_topic") or "").strip()
        last = str(b.get("last_topic") or "").strip()
        hw = str(b.get("hw_summary") or "").strip()
        weak = str(b.get("weak_point") or "").strip()
        title = nxt or (f"{sec} — {subj}" if sec and subj else subj or "New Lecture")
        self.new_lesson()
        self.title_in.setText(title)
        if subj:
            self.subject_in.setText(subj)
        if sec:
            self.grade_in.setText(sec)
        elif b.get("grade"):
            self.grade_in.setText(str(b["grade"]))
        lines = [f"{sec} · {subj}" if (sec and subj) else (subj or sec or "Lecture")]
        if last:
            lines.append(f"Last time: {last}")
        if hw:
            lines.append(f"Homework to check: {hw}")
        if weak:
            lines.append(f"Quick recap cue: {weak}")
        if nxt:
            lines.append(f"Today: {nxt}")
        if len(lines) > 1:
            self.add_ai_note("\n".join(lines), title=title, animate=False)
        if show_card and hasattr(self, "_period_card"):
            self._period_card.show_brief(b)
        self._flash_status(f"Board ready: {sec} · {subj}".strip(" ·"))

    def _on_period_start(self, brief: dict[str, Any], include_warmup: bool) -> None:
        greeting = build_period_greeting(brief)
        warmup = pick_warmup_for_brief(brief) if include_warmup else None
        if warmup:
            self.canvas.add_page(title=str(warmup.get("title") or "Warm-Up"))
            self._sync_page_label()
            self.add_ai_note(str(warmup["notes"]), title=str(warmup.get("title") or ""), animate=False, skip_page_guard=True)
            cues = list(warmup.get("laser_cues") or [])
            if cues:
                self.canvas.run_laser_cues(cues, wait_for_writing=False)
            self._warmup_bar.start(
                int(warmup.get("seconds") or 60),
                label="SPOT THE BUG" if warmup.get("kind") == "spot_the_bug" else "WARM-UP",
            )
            self._position_floating_bars()
        sec_lbl = str(brief.get("section_name") or brief.get("grade") or "").strip()
        self._flash_status(f"Started {sec_lbl}" if sec_lbl else "Period started")
        self.period_started.emit({
            "brief": dict(brief),
            "greeting": greeting,
            "warmup_kind": warmup["kind"] if warmup else "none",
        })

    def _on_period_spot_bug(self, brief: dict[str, Any]) -> None:
        warmup = pick_warmup_for_brief(brief)
        self.canvas.add_page(title=str(warmup.get("title") or "Spot the Bug"))
        self._sync_page_label()
        self.add_ai_note(str(warmup["notes"]), title=str(warmup.get("title") or ""), animate=False, skip_page_guard=True)
        cues = list(warmup.get("laser_cues") or [])
        if cues:
            self.canvas.run_laser_cues(cues, wait_for_writing=False)
        self._warmup_bar.start(60, label="SPOT THE BUG")
        self._position_floating_bars()
        self._flash_status("60s Spot the Bug challenge live — don't spoil it yet!")
        self.period_started.emit({
            "brief": dict(brief),
            "greeting": build_period_greeting(brief),
            "warmup_kind": "spot_the_bug",
        })

    def _on_period_blank(self) -> None:
        self._warmup_bar.stop()
        self.canvas.clear_page()
        self._flash_status("Blank board ready.")

    def _on_hw_state_changed(self, writing: bool) -> None:
        self._skip_hw_btn.setVisible(bool(writing))
        if not writing and self._pending_auto_save:
            self._pending_auto_save = False
            self.save_current(run_ai=False)

    def _ensure_clean_page_for_ai(self, title: str = "") -> None:
        """Never overwrite existing AI notes/diagrams on the same page — auto-add a blank page."""
        c = self.canvas
        has_content = bool(
            c.page.get("texts") or c.page.get("shapes") or c.page.get("strokes")
            or c._hw_active is not None or c._hw_queue
            or c._diag_active is not None or c._diag_queue
        )
        if has_content:
            c.add_page(title=title or f"Page {len(c.pages) + 1}")
            self._sync_page_label()

    def add_ai_note(self, text: str, title: str = "", animate: bool = False,
                    x: float | None = None, y: float | None = None,
                    w: float | None = None, size: int | None = None,
                    skip_page_guard: bool = False) -> None:
        """Clean markdown, auto-fit into 1 or 2 board columns (zero overflow!), and write live."""
        raw_body = f"{title}\n{text}".strip() if title else str(text or "").strip()
        clean_body, headings = _clean_board_text(raw_body)
        if not clean_body:
            return
        if not skip_page_guard and x is None:
            self._ensure_clean_page_for_ai(title=title)
        hdr_list = sorted(headings)
        if x is not None:
            col_x = float(x)
            col_y = float(y) if y is not None else 68.0
            col_w = float(w) if w is not None else max(280.0, _CANVAS_W - col_x - 56.0)
            safe_h = _CANVAS_H - col_y - 46.0
            chosen_fs = int(size) if size is not None else 23
            if size is None:
                for fs in (26, 24, 22, 20, 18):
                    _, hh = _wrap_board_lines(clean_body, self.canvas.hw_font, fs, col_w, headings=headings, is_ai=True)
                    if hh <= safe_h:
                        chosen_fs = fs
                        break
            self.canvas.add_text_card(
                clean_body,
                x=col_x,
                y=col_y,
                size=chosen_fs,
                w=col_w,
                color="chalk",
                is_ai=True,
                handwritten=True,
                animate=animate,
                headings=hdr_list,
                tilt=0.0,
            )
            return
        safe_x, safe_y = 68.0, 56.0
        safe_h = _CANVAS_H - safe_y - 46.0  # stays strictly inside the 1600x900 chalkboard!

        # 1) Try spacious single-column layout first if concise
        for fs in (28, 25, 23):
            _, h = _wrap_board_lines(clean_body, self.canvas.hw_font, fs, 1440.0, headings=headings, is_ai=True)
            if h <= safe_h:
                self.canvas.add_text_card(
                    clean_body,
                    x=safe_x,
                    y=safe_y,
                    size=fs,
                    w=1440.0,
                    color="chalk",
                    is_ai=True,
                    handwritten=True,
                    animate=animate,
                    headings=hdr_list,
                    tilt=0.0,
                )
                return

        # 2) Detailed derivation / multiple examples -> auto-split into a crisp 2-column classroom board!
        paras = clean_body.split("\n")
        col_w = 696.0
        best_split = max(1, len(paras) // 2)
        for i, ln in enumerate(paras):
            low = ln.strip().lower()
            if i >= 2 and (
                low.startswith("example")
                or low.startswith("worked example")
                or low.startswith("examples")
                or low.startswith("common mistake")
            ):
                best_split = i
                break
        left_txt = "\n".join(paras[:best_split]).strip()
        right_txt = "\n".join(paras[best_split:]).strip()
        chosen_fs = 18
        for fs in (25, 23, 21, 19, 18):
            _, hl = _wrap_board_lines(left_txt, self.canvas.hw_font, fs, col_w, headings=headings, is_ai=True)
            _, hr = _wrap_board_lines(right_txt, self.canvas.hw_font, fs, col_w, headings=headings, is_ai=False)
            if hl <= safe_h and hr <= safe_h:
                chosen_fs = fs
                break

        self.canvas.add_text_card(
            left_txt,
            x=safe_x,
            y=safe_y,
            size=chosen_fs,
            w=col_w,
            color="chalk",
            is_ai=True,
            handwritten=True,
            animate=animate,
            headings=hdr_list,
            tilt=0.0,
        )
        if right_txt:
            # Subtle vertical chalk divider between left derivation & right worked examples
            self.canvas.page["shapes"].append({
                "kind": "line",
                "x1": 792.0, "y1": 72.0, "x2": 792.0, "y2": _CANVAS_H - 58.0,
                "color": "chalk", "width": 1.6,
            })
            self.canvas.invalidate_cache()
            self.canvas.add_text_card(
                right_txt,
                x=824.0,
                y=safe_y + 12.0,
                size=chosen_fs,
                w=col_w,
                color="chalk",
                is_ai=True,
                handwritten=True,
                animate=animate,
                headings=hdr_list,
                tilt=0.0,
            )

    def _toggle_lessons_drawer(self) -> None:
        show = not self._lessons_drawer.isVisible()
        self._lessons_drawer.setVisible(show)
        if show:
            self.refresh_lessons()

    def refresh_lessons(self) -> None:
        q = self._lesson_search.text().strip() if hasattr(self, "_lesson_search") else ""
        items = list_lessons(query=q, limit=60)
        self._lesson_list.clear()
        for e in items:
            meta = " • ".join(p for p in (e.get("subject"), e.get("grade"), f"{e.get('page_count', 1)}p") if p)
            label = f"{e.get('title', 'Untitled')}\n{meta}" if meta else str(e.get("title", "Untitled"))
            it = QListWidgetItem(label)
            it.setData(Qt.ItemDataRole.UserRole, e["id"])
            it.setToolTip(e.get("summary") or e.get("extracted_text") or e.get("folder", ""))
            self._lesson_list.addItem(it)

    def _selected_lesson_id(self) -> str:
        it = self._lesson_list.currentItem()
        return str(it.data(Qt.ItemDataRole.UserRole) or "") if it is not None else ""

    def _open_selected_lesson(self, *_a) -> None:
        lid = self._selected_lesson_id()
        if lid:
            self.load_saved_lesson(lid)

    def _open_selected_folder(self) -> None:
        lid = self._selected_lesson_id() or self.lesson_id
        rec = load_lesson(lid)
        folder = rec.get("folder") if rec else str(lesson_folder(lid))
        if not folder or not Path(folder).is_dir():
            return
        if sys.platform == "win32":
            os.startfile(folder)  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["xdg-open", folder])

    def _ask_selected_lesson(self) -> None:
        lid = self._selected_lesson_id()
        rec = load_lesson(lid) if lid else None
        if not rec:
            return
        title = rec.get("title", "this lesson")
        self.ask_ai_requested.emit(
            f"Using our saved Smart Blackboard lesson '{title}' (id={lid}), summarize the key concepts and give 3 quick revision questions for the class."
        )

    def _delete_selected_lesson(self) -> None:
        lid = self._selected_lesson_id()
        if lid and delete_lesson(lid):
            self.refresh_lessons()

    def _summarize_in_bg(self, lid: str, png_path: str, title: str, subject: str, grade: str) -> None:
        def worker():
            try:
                from core.gemini import FAST, text as g_text
                from google.genai import types as g_types
                raw = Path(png_path).read_bytes()
                prompt = (
                    f"Transcribe handwritten text, equations, or diagrams on this classroom blackboard "
                    f"(title: {title}, subject: {subject or 'general'}, grade: {grade or 'school'}). "
                    f"Then provide a crisp 3-bullet summary students can revise from. Plain text only."
                )
                ans = g_text([prompt, g_types.Part.from_bytes(data=raw, mime_type="image/png")], tier=FAST)
                if ans:
                    update_lesson_summary(lid, ans.strip(), {0: ans.strip()})
                    self._ai_done_sig.emit("summary", f"AI indexed: {title}")
            except Exception:
                self._ai_done_sig.emit("status", "Saved (offline — AI summary skipped)")
        threading.Thread(target=worker, daemon=True).start()

    def _solve_with_ai(self) -> None:
        self.canvas.finish_handwriting()
        png_bytes = self.canvas.render_page_png()
        self._flash_status("Veridic is reading the board...")

        def worker():
            try:
                from core.gemini import FAST, text as g_text
                from google.genai import types as g_types
                prompt = (
                    "Read this classroom blackboard carefully. Solve or explain any handwritten math/science "
                    "problem step by step clearly so students in the back row can follow. "
                    "Keep lines short and clean (plain text only, no markdown stars)."
                )
                ans = g_text([prompt, g_types.Part.from_bytes(data=png_bytes, mime_type="image/png")], tier=FAST)
                self._ai_done_sig.emit("solve", (ans or "").strip() or "No problem detected on the board.")
            except Exception as exc:
                self._ai_done_sig.emit("status", f"AI unavailable: {exc}")
        threading.Thread(target=worker, daemon=True).start()

    def open_input_sheet(self, mode: str, on_submit, *, title: str, hint: str,
                         placeholder: str = "", submit_label: str = "Apply",
                         initial_text: str = "", multiline: bool = False) -> None:
        self._input_sheet.open_sheet(
            mode, on_submit, title=title, hint=hint, placeholder=placeholder,
            submit_label=submit_label, initial_text=initial_text, multiline=multiline,
        )

    def close_input_sheet(self) -> None:
        self._input_sheet.dismiss()

    def _prompt_text_card(self, wx: float, wy: float) -> None:
        self.open_input_sheet(
            "text",
            lambda txt: self.canvas.add_text_card(txt, x=wx, y=wy, handwritten=True),
            title="Add handwritten note",
            hint="Tap a quick chip or type a short classroom note to place on the board.",
            placeholder="Type formula, definition, or reminder...",
            submit_label="Place on board",
            multiline=True,
        )

    def _prompt_write_ai(self) -> None:
        self.open_input_sheet(
            "write_ai",
            self._run_write_ai,
            title="Ask Veridic to write on board",
            hint="Tap a topic preset or enter what Veridic should write step by step.",
            placeholder="e.g. Ohm's Law with worked example",
            submit_label="Write notes",
            multiline=False,
        )

    def _run_write_ai(self, req: str) -> None:
        req = str(req or "").strip()
        if not req:
            return
        self._flash_status("Veridic is preparing notes...")

        def worker():
            try:
                from core.gemini import FAST, text as g_text
                prompt = (
                    f"Write short, crisp classroom blackboard notes for: {req}. "
                    "Include a clear heading, key formula/definition, and 1 short example. "
                    "Max 8 short lines, plain text only, no markdown symbols."
                )
                ans = g_text(prompt, tier=FAST)
                self._ai_done_sig.emit("write", (ans or req).strip())
            except Exception:
                self._ai_done_sig.emit("write", req)
        threading.Thread(target=worker, daemon=True).start()

    def add_side_by_side(self, spec: dict[str, Any] | None, notes_text: str,
                         title: str = "", animate: bool = True) -> None:
        """Place a chalk diagram cleanly on the left half and notes on the right half."""
        self._ensure_clean_page_for_ai(title=title or (spec or {}).get("title") or "Lesson")
        if isinstance(spec, dict) and (spec.get("shapes") or spec.get("strokes") or spec.get("texts")):
            # Scale 1600x900 diagram into the left half [42..768, 110..830]
            sx, sy = 0.455, 0.78
            ox, oy = 32.0, 96.0
            scaled_shapes: list[dict[str, Any]] = []
            for sh in spec.get("shapes") or []:
                s2 = dict(sh)
                if s2.get("kind") == "line":
                    s2["x1"] = ox + float(s2["x1"]) * sx
                    s2["x2"] = ox + float(s2["x2"]) * sx
                    s2["y1"] = oy + float(s2["y1"]) * sy
                    s2["y2"] = oy + float(s2["y2"]) * sy
                else:
                    s2["x"] = ox + float(s2["x"]) * sx
                    s2["y"] = oy + float(s2["y"]) * sy
                    s2["w"] = float(s2["w"]) * sx
                    s2["h"] = float(s2["h"]) * sy
                scaled_shapes.append(s2)
            scaled_strokes: list[dict[str, Any]] = []
            for st in spec.get("strokes") or []:
                s2 = dict(st)
                s2["pts"] = [[ox + float(px) * sx, oy + float(py) * sy] for px, py in (st.get("pts") or [])]
                scaled_strokes.append(s2)
            scaled_texts: list[dict[str, Any]] = []
            for tx in spec.get("texts") or []:
                t2 = dict(tx)
                t2["x"] = ox + float(tx.get("x", 80)) * sx
                t2["y"] = oy + float(tx.get("y", 120)) * sy
                t2["w"] = max(80.0, float(tx.get("w", 220)) * sx)
                t2["size"] = max(16, int(float(tx.get("size", 22)) * 0.78))
                scaled_texts.append(t2)
            left_spec = {
                "title": str(title or spec.get("title") or "").strip(),
                "shapes": scaled_shapes,
                "strokes": scaled_strokes,
                "texts": scaled_texts,
            }
            self.canvas.add_diagram_spec(left_spec, animate=animate)
        elif isinstance(spec, dict) and spec.get("image_path") and Path(str(spec["image_path"])).is_file():
            img_path = str(spec["image_path"])
            pm = QPixmap(img_path)
            if not pm.isNull():
                self.canvas._pixmap_cache[img_path] = pm
                max_w, max_h = 700.0, 680.0
                sc = min(max_w / max(1.0, float(pm.width())), max_h / max(1.0, float(pm.height())))
                dw, dh = float(pm.width()) * sc, float(pm.height()) * sc
                self.canvas.page["images"].append({
                    "path": img_path, "x": 46.0 + (max_w - dw) / 2.0,
                    "y": 118.0 + (max_h - dh) / 2.0, "w": dw, "h": dh,
                })
                self.canvas.invalidate_cache()
        self.canvas.page["shapes"].append({
            "kind": "line", "x1": 792.0, "y1": 76.0, "x2": 792.0, "y2": _CANVAS_H - 54.0,
            "color": "chalk", "width": 1.6,
        })
        self.canvas.invalidate_cache()
        if str(notes_text or "").strip():
            self.add_ai_note(notes_text, title="", animate=animate, x=824.0, y=96.0, w=710.0, skip_page_guard=True)

    def add_ai_diagram(self, spec: dict[str, Any], animate: bool = True) -> None:
        """Draw a chalk vector diagram live OR place a crisp labeled textbook diagram image."""
        self._ensure_clean_page_for_ai(title=str(spec.get("title") or "Diagram"))
        img_path = str(spec.get("image_path") or "").strip()
        if img_path and Path(img_path).is_file():
            pm = QPixmap(img_path)
            if not pm.isNull():
                c = self.canvas
                c._push_undo()
                c._pixmap_cache[img_path] = pm
                title = str(spec.get("title") or "").strip()
                if title:
                    prev = str(c.page.get("ai_text") or "").strip()
                    c.page["ai_text"] = (prev + "\n" + title).strip() if prev else title
                # Aspect-preserved centered fit strictly below the chalk title
                max_w, max_h = 1360.0, 710.0
                scale = min(max_w / max(1.0, float(pm.width())), max_h / max(1.0, float(pm.height())))
                dw, dh = float(pm.width()) * scale, float(pm.height()) * scale
                c.page["images"].append({
                    "path": img_path,
                    "x": (_CANVAS_W - dw) / 2.0,
                    "y": 116.0 + (max_h - dh) / 2.0,
                    "w": dw,
                    "h": dh,
                })
                c.invalidate_cache()
                c.update()
                c.changed.emit()
                if title:
                    c.add_diagram_spec({"title": title, "shapes": [], "strokes": [], "texts": [{
                        "text": "Tip: Draw, highlight, or zoom right over this labeled diagram!",
                        "x": 68.0, "y": _CANVAS_H - 42.0, "w": 900.0, "size": 18,
                        "color": "chalk", "handwritten": True, "is_ai": False,
                    }]}, animate=animate)
                return
        self.canvas.add_diagram_spec(spec, animate=animate)

    def _prompt_draw_ai(self) -> None:
        self.open_input_sheet(
            "draw_ai",
            self._run_draw_ai,
            title="Ask Veridic to draw a diagram",
            hint="Pick a labeled diagram chip or type any figure for live chalk sketching.",
            placeholder="e.g. Concave mirror ray diagram, Series circuit",
            submit_label="Draw diagram",
            multiline=False,
        )

    def _run_draw_ai(self, req: str) -> None:
        req = str(req or "").strip()
        if not req:
            return
        self._flash_status("Veridic is sketching diagram...")

        def worker():
            try:
                from core.board_diagrams import get_diagram
                spec = get_diagram(req)
                if spec:
                    self._ai_done_sig.emit("draw", json.dumps(spec))
                else:
                    self._ai_done_sig.emit("status", f"Could not generate diagram for '{req}' (offline).")
            except Exception as exc:
                self._ai_done_sig.emit("status", f"Diagram error: {exc}")
        threading.Thread(target=worker, daemon=True).start()

    def _on_ai_result(self, mode: str, text: str) -> None:
        if mode == "place_note" and text:
            try:
                info = json.loads(text)
                if isinstance(info, dict) and str(info.get("text") or "").strip():
                    self.add_ai_note(
                        str(info["text"]).strip(),
                        title="",
                        animate=True,
                        x=float(info.get("x", 820.0)),
                        y=float(info.get("y", 120.0)),
                        w=560.0,
                        skip_page_guard=True,
                    )
                    self._flash_status("Added Veridic response beside selection")
                    return
            except Exception:
                pass
        if mode == "draw" and text:
            try:
                spec = json.loads(text)
                if isinstance(spec, dict):
                    self.add_ai_diagram(spec, animate=True)
                    self._flash_status("Veridic is drawing...")
                    return
            except Exception:
                pass
        if mode in ("solve", "write") and text:
            self.add_ai_note(text, animate=True)
            self._flash_status("Veridic is writing...")
            if mode == "solve":
                self.ask_ai_requested.emit(f"I analyzed the blackboard:\n{text}")
        elif mode == "summary":
            self._flash_status(text)
            if self._lessons_drawer.isVisible():
                self.refresh_lessons()
        else:
            self._flash_status(text)
