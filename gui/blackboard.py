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
    QPolygonF,
    QRegion,
)
from PyQt6.QtWidgets import (
    QApplication,
    QColorDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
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
from gui.board_templates import BOARD_BACKGROUNDS, build_template, subject_kits
from gui.icons import paint_icon
from gui.style import input_css, px_font, scroll_css, slider_css
from gui.theme import C, qcol
from gui.workspace import PillActionButton

_CANVAS_W = 1600.0
_CANVAS_H = 900.0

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


def _wrap_board_lines(text: str, font_family: str, size: int, max_w: float,
                      headings: set[str] | None = None,
                      is_ai: bool = False) -> tuple[list[dict[str, Any]], float]:
    """Wrap clean text to ``max_w`` with organic per-line wobble; return ``(lines, total_h)``."""
    font = QFont(font_family)
    font.setPixelSize(max(16, int(size)))
    fm = QFontMetricsF(font)
    lh = fm.lineSpacing() * 1.18
    hdrs = headings or set()
    lines: list[dict[str, Any]] = []
    cur_y = 0.0
    paras = str(text or "").split("\n")
    for p_idx, para in enumerate(paras):
        stripped = para.strip()
        if not stripped:
            cur_y += lh * 0.56
            continue
        is_title = bool(is_ai and p_idx == 0 and len(paras) > 1)
        is_heading = (not is_title) and (stripped.lower() in hdrs)
        words = stripped.split(" ")
        line = ""
        first_chunk = True
        use_fm = fm
        if is_title:
            tf = QFont(font)
            tf.setPixelSize(max(18, int(size * 1.12)))
            use_fm = QFontMetricsF(tf)
        for word in words:
            cand = word if not line else line + " " + word
            if line and use_fm.horizontalAdvance(cand) > max_w:
                adv = use_fm.horizontalAdvance(line)
                seed = len(lines) * 1.73 + (ord(line[0]) % 7) * 0.31
                lines.append({
                    "text": line,
                    "y": cur_y + use_fm.ascent(),
                    "dx": math.sin(seed) * 1.4,
                    "dy": math.cos(seed * 1.3) * 0.65,
                    "adv": adv,
                    "is_title": is_title and first_chunk,
                    "is_heading": is_heading and first_chunk,
                })
                cur_y += lh * (1.12 if is_title else 1.0)
                line = word
                first_chunk = False
            else:
                line = cand
        if line:
            adv = use_fm.horizontalAdvance(line)
            seed = len(lines) * 1.73 + (ord(line[0]) % 7) * 0.31
            lines.append({
                "text": line,
                "y": cur_y + use_fm.ascent(),
                "dx": math.sin(seed) * 1.4,
                "dy": math.cos(seed * 1.3) * 0.65,
                "adv": adv,
                "is_title": is_title and first_chunk,
                "is_heading": is_heading and first_chunk,
            })
            cur_y += lh * (1.30 if (is_title or is_heading) else 1.0)
    return lines, cur_y


def _empty_page(title: str = "") -> dict[str, Any]:
    return {
        "title": title,
        "strokes": [],
        "shapes": [],
        "texts": [],
        "images": [],
        "ai_text": "",
        "bg_image": "",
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

        # Pan / zoom & touch gesture state
        self.zoom = 1.0
        self.pan_x = 0.0
        self.pan_y = 0.0
        self._touch_dist0 = 0.0
        self._touch_zoom0 = 1.0
        self._touch_mid0 = QPointF()
        self._touch_pan0 = (0.0, 0.0)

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

        # Fading laser pointer
        self._laser_trail: list[tuple[float, float, float]] = []
        self._laser_tmr = QTimer(self)
        self._laser_tmr.setInterval(28)
        self._laser_tmr.timeout.connect(self._tick_laser)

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
        self._push_undo()
        title = self.page.get("title", "")
        self.pages[self.page_idx] = _empty_page(title)
        self.invalidate_cache()
        self.update()
        self.changed.emit()

    def add_page(self, duplicate: bool = False, title: str = "", bg_image: str = "") -> int:
        self.finish_handwriting()
        if duplicate:
            np_pg = copy.deepcopy(self.page)
            np_pg["title"] = title or f"Page {len(self.pages) + 1}"
        else:
            np_pg = _empty_page(title or f"Page {len(self.pages) + 1}")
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
        self.update()

    def zoom_by(self, factor: float) -> None:
        self.zoom = max(0.5, min(3.5, self.zoom * float(factor)))
        self.invalidate_cache()
        self.update()
        self.invalidate_cache()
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

    def finish_handwriting(self) -> None:
        """Immediately finish any running Veridic handwriting animation."""
        changed = False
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

    # ── Touch pinch-zoom & two-finger pan ────────────────────────────────────
    def event(self, ev):
        if ev.type() in (QEvent.Type.TouchBegin, QEvent.Type.TouchUpdate, QEvent.Type.TouchEnd):
            pts = ev.points()
            if len(pts) >= 2:
                p0, p1 = pts[0].position(), pts[1].position()
                dist = max(10.0, math.hypot(p1.x() - p0.x(), p1.y() - p0.y()))
                mid = QPointF((p0.x() + p1.x()) * 0.5, (p0.y() + p1.y()) * 0.5)
                if ev.type() == QEvent.Type.TouchBegin or self._touch_dist0 <= 0.0:
                    self._active_pts.clear()
                    self._touch_dist0 = dist
                    self._touch_zoom0 = self.zoom
                    self._touch_mid0 = mid
                    self._touch_pan0 = (self.pan_x, self.pan_y)
                else:
                    self.zoom = max(0.5, min(3.5, self._touch_zoom0 * (dist / self._touch_dist0)))
                    self.pan_x = self._touch_pan0[0] + (mid.x() - self._touch_mid0.x())
                    self.pan_y = self._touch_pan0[1] + (mid.y() - self._touch_mid0.y())
                    self.invalidate_cache()
                    self.update()
                ev.accept()
                return True
            if ev.type() == QEvent.Type.TouchEnd:
                self._touch_dist0 = 0.0
        return super().event(ev)

    def mousePressEvent(self, ev) -> None:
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

        if ev.button() == Qt.MouseButton.MiddleButton or self.tool == "pan":
            wx, wy = self._to_world(pos)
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
        wx, wy = self._to_world(pos)
        if self.tool == "text":
            txt, ok = QInputDialog.getMultiLineText(self, "Add handwritten text", "Text:")
            if ok and txt.strip():
                self.add_text_card(txt.strip(), x=max(24.0, wx), y=max(24.0, wy), handwritten=True)
            return
        if self.tool == "laser":
            self._laser_trail.append((wx, wy, time.monotonic()))
            if not self._laser_tmr.isActive():
                self._laser_tmr.start()
            self.update()
            return
        if self.tool == "eraser":
            self._push_undo()
            if self._erase_at(wx, wy):
                self.update()
                self.changed.emit()
            return

        self._push_undo()
        self._active_pts = [(wx, wy, 1.0)]
        self._last_pt_t = time.perf_counter()
        self._last_world = (wx, wy)
        # Draw starting dot directly onto cache? Keep preview lightweight via dirty rect.
        self._update_segment_rect(wx, wy, wx, wy)

    def _jump_via_minimap(self, pos: QPointF) -> None:
        mr = self._minimap_rect()
        nx = max(0.0, min(1.0, (pos.x() - mr.x()) / max(1.0, mr.width())))
        ny = max(0.0, min(1.0, (pos.y() - mr.y()) / max(1.0, mr.height())))
        scale = min(max(1.0, self.width()) / _CANVAS_W, max(1.0, self.height()) / _CANVAS_H) * self.zoom
        self.pan_x = (0.5 - nx) * _CANVAS_W * scale
        self.pan_y = (0.5 - ny) * _CANVAS_H * scale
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
        if self.tool == "laser" and (ev.buttons() & Qt.MouseButton.LeftButton):
            self._laser_trail.append((wx, wy, time.monotonic()))
            if not self._laser_tmr.isActive():
                self._laser_tmr.start()
            self.update()
            return
        if self.tool == "eraser" and (ev.buttons() & Qt.MouseButton.LeftButton):
            if self._erase_at(wx, wy):
                self.update()
                self.changed.emit()
            return
        if self._active_pts:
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
        pts = list(self._active_pts)
        self._active_pts.clear()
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
        stroke = {
            "pts": [[round(x, 1), round(y, 1)] for x, y in raw_xy],
            "color": self.ink,
            "width": round(width * avg_wm, 2),
            "alpha": 0.34 if brush == "highlighter" else (0.90 if brush == "chalk" else 1.0),
            "brush": brush,
        }
        self.page["strokes"].append(stroke)
        # Incremental O(stroke) commit straight into cached layer — zero lag!
        self._commit_stroke_to_cache(stroke)
        self.update()
        self.changed.emit()

    def wheelEvent(self, ev) -> None:
        delta = ev.angleDelta().y()
        if delta == 0:
            return
        if self.spotlight_on:
            self.spot_r = max(55.0, min(320.0, self.spot_r + (18.0 if delta > 0 else -18.0)))
            self.update()
            return
        factor = 1.12 if delta > 0 else (1.0 / 1.12)
        new_zoom = max(0.5, min(3.5, self.zoom * factor))
        if abs(new_zoom - self.zoom) > 1e-3:
            self.zoom = new_zoom
            self.invalidate_cache()
            self.update()

    # ── Offscreen layer caching ──────────────────────────────────────────────
    def _ensure_cache(self) -> QPixmap:
        W, H = max(2, self.width()), max(2, self.height())
        key = (W, H, self.page_idx, self.bg_mode, self.custom_bg_rgb,
               round(self.zoom, 3), round(self.pan_x, 1), round(self.pan_y, 1))
        if (not self._cache_dirty) and self._cache_pm is not None and self._cache_key == key:
            return self._cache_pm
        pm = QPixmap(W, H)
        pm.fill(qcol(C.PANEL))
        p = QPainter(pm)
        if p.isActive():
            scale, ox, oy = self._fit_transform()
            self.render_page_to(p, self.page, QRectF(ox, oy, _CANVAS_W * scale, _CANVAS_H * scale))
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
                # Soft neutral backdrop behind portrait/non-16:9 PDF slides, ZERO stretching!
                p.fillRect(rect, qcol(C.SURFACE))
                pw, ph = max(1.0, float(pm.width())), max(1.0, float(pm.height()))
                fit = min(rect.width() / pw, rect.height() / ph)
                dw, dh = pw * fit, ph * fit
                dx = rect.x() + (rect.width() - dw) / 2.0
                dy = rect.y() + (rect.height() - dh) / 2.0
                target = QRectF(dx, dy, dw, dh)
                p.save()
                p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
                p.drawPixmap(target, pm, QRectF(pm.rect()))
                p.setPen(QPen(qcol(C.BORDER), 1.0))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRect(target)
                p.restore()
                return bg_c, line_c, True

        if self.bg_mode == "ruled":
            p.setPen(QPen(line_c, 1.4))
            y = 72.0
            while y < _CANVAS_H:
                p.drawLine(QPointF(0, y), QPointF(_CANVAS_W, y))
                y += 56.0
            margin_c = qcol(C.RED)
            margin_c.setAlphaF(0.32)
            p.setPen(QPen(margin_c, 1.6))
            p.drawLine(QPointF(110, 0), QPointF(110, _CANVAS_H))
        elif self.bg_mode == "english_4line":
            blue_l = QColor.fromRgb(130, 168, 224)
            red_l = QColor.fromRgb(218, 128, 134)
            y = 84.0
            while y + 84 < _CANVAS_H:
                p.setPen(QPen(red_l, 1.3))
                p.drawLine(QPointF(40, y), QPointF(_CANVAS_W - 40, y))
                p.setPen(QPen(blue_l, 1.1))
                p.drawLine(QPointF(40, y + 26), QPointF(_CANVAS_W - 40, y + 26))
                p.drawLine(QPointF(40, y + 52), QPointF(_CANVAS_W - 40, y + 52))
                p.setPen(QPen(red_l, 1.3))
                p.drawLine(QPointF(40, y + 78), QPointF(_CANVAS_W - 40, y + 78))
                y += 126.0
        elif self.bg_mode in ("grid", "graph"):
            p.setPen(QPen(line_c, 1.0))
            step = 50.0
            x = step
            while x < _CANVAS_W:
                p.drawLine(QPointF(x, 0), QPointF(x, _CANVAS_H))
                x += step
            y = step
            while y < _CANVAS_H:
                p.drawLine(QPointF(0, y), QPointF(_CANVAS_W, y))
                y += step
            if self.bg_mode == "graph":
                axis_c = _resolve_ink("chalk", is_light)
                axis_c.setAlphaF(0.65)
                p.setPen(QPen(axis_c, 2.2))
                p.drawLine(QPointF(0, _CANVAS_H / 2.0), QPointF(_CANVAS_W, _CANVAS_H / 2.0))
                p.drawLine(QPointF(_CANVAS_W / 2.0, 0), QPointF(_CANVAS_W / 2.0, _CANVAS_H))
        elif self.bg_mode == "dots":
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(line_c))
            x = 40.0
            while x < _CANVAS_W:
                y = 40.0
                while y < _CANVAS_H:
                    p.drawEllipse(QPointF(x, y), 2.4, 2.4)
                    y += 40.0
                x += 40.0
        elif self.bg_mode == "music":
            p.setPen(QPen(QColor.fromRgb(140, 148, 166), 1.4))
            y = 100.0
            while y + 80 < _CANVAS_H:
                for k in range(5):
                    p.drawLine(QPointF(60, y + k * 18), QPointF(_CANVAS_W - 60, y + k * 18))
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
                p.setFont(tf)
            else:
                p.setFont(font)

            if remaining is None or remaining >= adv + ul_budget:
                p.setPen(QPen(line_col))
                p.drawText(QPointF(lx, ly), ltext)
                if has_ul:
                    p.setPen(QPen(ul_col, 2.4 if ln["is_title"] else 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                    # Hand-drawn slight curve underline
                    up = QPainterPath(QPointF(lx, ly + 6.0))
                    up.quadTo(QPointF(lx + ln["adv"] * 0.5, ly + 8.5), QPointF(lx + ln["adv"], ly + 4.5))
                    p.drawPath(up)
                if remaining is not None:
                    remaining -= (adv + ul_budget)
                nib_pt = QPointF(lx + ln["adv"], ly - fm.ascent() * 0.25)
            elif remaining <= adv:
                # Continuous slanted ink-sweep clip — flows smoothly through glyph strokes!
                edge_x = lx + remaining
                slant = fm.ascent() * 0.28
                clip = QPolygonF([
                    QPointF(lx - 8.0, ly - fm.ascent() * 1.35),
                    QPointF(edge_x + slant, ly - fm.ascent() * 1.35),
                    QPointF(edge_x - slant * 0.35, ly + fm.descent() * 1.65),
                    QPointF(lx - 8.0, ly + fm.descent() * 1.65),
                ])
                p.save()
                cp = QPainterPath()
                cp.addPolygon(clip)
                p.setClipPath(cp)
                p.setPen(QPen(line_col))
                p.drawText(QPointF(lx, ly), ltext)
                p.restore()
                # Organic up-and-down hand-writing motion following the active pen tip
                wave = math.sin(remaining * 0.28) * (fm.ascent() * 0.22) + math.cos(remaining * 0.53) * 2.2
                nib_pt = QPointF(edge_x, ly - fm.ascent() * 0.26 + wave)
                break
            else:
                # Text finished, now drawing the chalk underline stroke live!
                p.setPen(QPen(line_col))
                p.drawText(QPointF(lx, ly), ltext)
                frac = max(0.0, min(1.0, (remaining - adv) / max(1.0, ul_budget)))
                end_x = lx + ln["adv"] * frac
                p.setPen(QPen(ul_col, 2.4 if ln["is_title"] else 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawLine(QPointF(lx, ly + 6.0), QPointF(end_x, ly + 6.0 + math.sin(frac * math.pi) * 2.0))
                nib_pt = QPointF(end_x, ly + 6.0)
                break

        p.restore()
        return nib_pt

    def render_page_to(self, p: QPainter, page: dict[str, Any], rect: QRectF) -> None:
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.translate(rect.topLeft())
        p.scale(rect.width() / _CANVAS_W, rect.height() / _CANVAS_H)

        _bg, _ln, is_light = self._draw_background(p, QRectF(0, 0, _CANVAS_W, _CANVAS_H), page)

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

    def export_pdf(self, pdf_path: Path) -> bool:
        writer = QPdfWriter(str(pdf_path))
        writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
        writer.setPageOrientation(QPageLayout.Orientation.Landscape)
        writer.setResolution(150)
        p = QPainter(writer)
        if not p.isActive():
            return False
        pw, ph = writer.width(), writer.height()
        for i, pg in enumerate(self.pages):
            if i > 0:
                writer.newPage()
            scale = min(pw / _CANVAS_W, ph / _CANVAS_H)
            dw, dh = _CANVAS_W * scale, _CANVAS_H * scale
            self.render_page_to(p, pg, QRectF((pw - dw) / 2.0, (ph - dh) / 2.0, dw, dh))
        p.end()
        return pdf_path.is_file()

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

        # 1) Instant single-blit from cached board layer!
        pm = self._ensure_cache()
        dirty = ev.rect()
        p.drawPixmap(dirty, pm, dirty)

        scale, ox, oy = self._fit_transform()
        _bg, _ln, is_light = _bg_colors(self.bg_mode, self.custom_bg_rgb)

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
            self._draw_stroke(p, raw_xy, self.ink, w, alpha, is_light, brush=brush)
            p.restore()

        # 3) Live Veridic handwriting animation + slanted chalk stick & chalk dust!
        if self._hw_active is not None:
            p.save()
            p.translate(ox, oy)
            p.scale(scale, scale)
            nib = self._draw_text_item(p, self._hw_active, is_light, reveal_px=self._hw_reveal_px)
            if nib is not None:
                if self._hw_pause <= 0.0 and len(self._hw_dust) < 22 and random.random() < 0.65:
                    self._hw_dust.append([
                        nib.x() + random.uniform(-2.0, 2.0),
                        nib.y() + random.uniform(-1.5, 2.0),
                        random.uniform(-22.0, 18.0),
                        random.uniform(-18.0, 12.0),
                        0.0,
                        random.uniform(0.32, 0.65),
                    ])
                # Render drifting chalk dust motes
                dust_base = QColor.fromRgb(235, 240, 245) if not is_light else qcol(C.PRI)
                p.setPen(Qt.PenStyle.NoPen)
                for dx, dy, _vx, _vy, age, life in self._hw_dust:
                    dc = QColor(dust_base)
                    dc.setAlphaF(max(0.0, (1.0 - age / max(0.05, life)) * 0.55))
                    p.setBrush(QBrush(dc))
                    p.drawEllipse(QPointF(dx, dy), 2.1, 2.1)

                # Slanted chalk / stylus stick following the live writing tip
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

        # 7) Note3 Mini Navigation Map (ONLY when toggled ON; renders live page thumbnail).
        if self.show_minimap:
            mr = self._minimap_rect()
            p.save()
            p.setBrush(QBrush(qcol(C.PANEL)))
            p.setPen(QPen(qcol(C.BORDER_A), 1.0))
            p.drawRoundedRect(mr, 12.0, 12.0)
            inner = mr.adjusted(6, 6, -6, -6)
            bg_c, _, _ = _bg_colors(self.bg_mode, self.custom_bg_rgb)
            p.fillRect(inner, bg_c)
            if self._cache_pm is not None and not self._cache_pm.isNull():
                p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
                p.drawPixmap(inner, self._cache_pm, QRectF(self._cache_pm.rect()))
            # Viewport box relative to logical 1600×900 board
            vx0 = (0.0 - ox) / max(1e-4, scale) / _CANVAS_W
            vy0 = (0.0 - oy) / max(1e-4, scale) / _CANVAS_H
            vw = (W / max(1e-4, scale)) / _CANVAS_W
            vh = (H / max(1e-4, scale)) / _CANVAS_H
            vp = QRectF(
                inner.x() + max(0.0, vx0) * inner.width(),
                inner.y() + max(0.0, vy0) * inner.height(),
                min(1.0, vw) * inner.width(),
                min(1.0, vh) * inner.height(),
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
        self.setCheckable(True)
        self.setFixedSize(40, 40)   # touch-panel friendly 40×40 target
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(label)
        self.setAccessibleName(label)
        self.clicked.connect(lambda: on_pick(tool))
        self.setStyleSheet("QPushButton { background: transparent; border: none; }")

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
            p.drawRoundedRect(QRectF(0.5, 0.5, W - 1.0, H - 1.0), 12.0, 12.0)
        col = qcol(C.TEXT if (on or hot) else C.TEXT_MED)
        paint_icon(p, self._icon, QRectF((W - 18) / 2.0, (H - 18) / 2.0, 18, 18), col)
        p.end()


class _ColorDot(QPushButton):
    def __init__(self, key: str, token: str, on_pick, parent=None):
        super().__init__(parent)
        self._key = key
        self._token = token
        self.setCheckable(True)
        self.setFixedSize(28, 28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(key.title())
        self.clicked.connect(lambda: on_pick(key))
        self.setStyleSheet("QPushButton { background: transparent; border: none; }")

    def paintEvent(self, _ev) -> None:
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        col = qcol(getattr(C, self._token, C.TEXT))
        if self.isChecked():
            p.setPen(QPen(qcol(C.TEXT), 2.0))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QRectF(2, 2, 24, 24))
        p.setPen(QPen(qcol(C.BORDER_A), 0.9))
        p.setBrush(QBrush(col))
        p.drawEllipse(QRectF(6, 6, 16, 16))
        p.end()


class SmartBlackboard(QFrame):
    """Full touchscreen-first Note3 + SenseEDGE 2.0 Smart Blackboard."""

    lesson_saved = pyqtSignal(dict)
    ask_ai_requested = pyqtSignal(str)
    back_to_avatar = pyqtSignal()
    _ai_done_sig = pyqtSignal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("SmartBlackboard")
        self.setStyleSheet("QFrame#SmartBlackboard { background: transparent; border: none; }")
        self.lesson_id = new_lesson_id("Lesson")
        self._dirty = False
        self._pending_auto_save = False
        self._timer_left = 0
        self._timer_running = False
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
        self.grade_in.setMaximumWidth(78)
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
        self._timer_lbl.setFont(px_font(13, QFont.Weight.DemiBold, mono=True))
        self._timer_lbl.setStyleSheet(f"color: {C.AMB}; background: transparent; border: none;")
        self._timer_lbl.hide()
        tb.addWidget(self._timer_lbl)

        self._lessons_btn = PillActionButton("Lessons", self._toggle_lessons_drawer, icon="history", height=36, radius=12, ghost=True)
        self._lessons_btn.setToolTip("Open saved blackboard lessons")
        tb.addWidget(self._lessons_btn)

        self._save_btn = PillActionButton("Save", lambda: self.save_current(run_ai=True), icon="check", height=38, radius=12)
        self._save_btn.setToolTip("Save lesson JSON, PNG pages, PDF, and index for AI context")
        tb.addWidget(self._save_btn)
        main_col.addWidget(top_bar)

        # ── Ultra-fast Cached Drawing Canvas ─────────────────────────────────
        self.canvas = _BoardCanvas()
        self.canvas.changed.connect(self._mark_dirty)
        self.canvas.status_msg.connect(self._flash_status)
        self.canvas.hw_state_changed.connect(self._on_hw_state_changed)
        main_col.addWidget(self.canvas, 1)

        # ── Clean, Zero-Scroll Classroom Bottom Dock (everything handy at 1280px+) ─
        bot_bar = QFrame()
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

        undo_btn = _mini_btn("", "Undo (Ctrl+Z)", self.canvas.undo, 34, glyph="undo")
        redo_btn = _mini_btn("", "Redo (Ctrl+Y)", self.canvas.redo, 34, glyph="redo")
        bb.addWidget(undo_btn)
        bb.addWidget(redo_btn)

        bb.addStretch(1)

        # Center: BIG visible Page Navigation + Zoom/Fit (never clipped!)
        prev_b = _mini_btn("", "Previous page (PageUp)", lambda: self._go_page(self.canvas.page_idx - 1), 36, glyph="prev")
        self._page_lbl = QLabel("1 / 1")
        self._page_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._page_lbl.setMinimumWidth(46)
        self._page_lbl.setFont(px_font(12, QFont.Weight.DemiBold, mono=True))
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
        self._zoom_btn.setToolTip("Reset zoom & center page (Fit)")
        self._zoom_btn.setFont(px_font(11, QFont.Weight.Medium, mono=True))
        self._zoom_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {C.TEXT_MED};"
            f" border: 1px solid {C.BORDER}; border-radius: 10px; padding: 0 6px; }}"
            f"QPushButton:hover {{ background: {C.HOVER}; color: {C.TEXT}; }}"
        )
        self._zoom_btn.clicked.connect(lambda: self._zoom(0.0))
        zoom_in = _mini_btn("", "Zoom in (great for exam questions)", lambda: self._zoom(1.2), 32, glyph="plus")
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

        # Auto-save every 60 seconds.
        self._autosave_tmr = QTimer(self)
        self._autosave_tmr.setInterval(60000)
        self._autosave_tmr.timeout.connect(self._autosave)
        self._autosave_tmr.start()

        self._countdown_tmr = QTimer(self)
        self._countdown_tmr.setInterval(1000)
        self._countdown_tmr.timeout.connect(self._tick_timer)

        self._sync_page_label()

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
        return (
            f"QMenu {{ background: {C.CARD_BG}; color: {C.TEXT};"
            f" border: 1px solid {C.BORDER_A}; border-radius: 16px; padding: 6px; }}"
            f"QMenu::item {{ padding: 9px 14px; border-radius: 10px; }}"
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

    def _zoom(self, factor: float) -> None:
        if factor == 0.0:
            self.canvas.reset_view()
        else:
            self.canvas.zoom_by(factor)
        self._zoom_btn.setText(f"{int(round(self.canvas.zoom * 100))}%")

    def _open_tools_menu(self) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(self._menu_css())

        # Extra drawing modes
        extra = menu.addMenu("Extra pens & pointers")
        extra.setStyleSheet(self._menu_css())
        for key, label in (("chalk", "Chalk Brush"), ("magic", "Magic Pen (snap shapes)"), ("laser", "Laser Pointer")):
            act = extra.addAction(("✓ " if self.canvas.tool == key else "") + label)
            act.triggered.connect(lambda _=False, k=key: self._select_tool(k))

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

    def _select_tool(self, tool: str) -> None:
        self.canvas.tool = tool
        for k, b in self._tool_btns.items():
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

    def _sync_page_label(self) -> None:
        self._page_lbl.setText(f"{self.canvas.page_idx + 1} / {len(self.canvas.pages)}")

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

    def save_current(self, run_ai: bool = False, root: Path | None = None) -> dict[str, Any]:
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

        pdf_out = folder / pdf_filename(title)
        pdf_ok = False
        try:
            pdf_ok = self.canvas.export_pdf(pdf_out)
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

    def _on_hw_state_changed(self, writing: bool) -> None:
        self._skip_hw_btn.setVisible(bool(writing))
        if not writing and self._pending_auto_save:
            self._pending_auto_save = False
            self.save_current(run_ai=False)

    def add_ai_note(self, text: str, title: str = "", animate: bool = False) -> None:
        """Clean markdown, auto-fit into 1 or 2 board columns (zero overflow!), and write live."""
        raw_body = f"{title}\n{text}".strip() if title else str(text or "").strip()
        clean_body, headings = _clean_board_text(raw_body)
        if not clean_body:
            return
        hdr_list = sorted(headings)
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

    def _prompt_write_ai(self) -> None:
        topic, ok = QInputDialog.getText(
            self, "Ask Veridic to write on board",
            "What should Veridic write by hand? (e.g. Ohm's Law with example)"
        )
        if not ok or not topic.strip():
            return
        req = topic.strip()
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

    def _on_ai_result(self, mode: str, text: str) -> None:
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
