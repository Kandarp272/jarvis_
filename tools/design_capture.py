"""tools/design_capture.py — capture evidence of the JARVIS window.

Local stand-in for the awwwards-design-md inspection tools: builds the real
window offscreen and records computed-style-equivalent evidence (palette,
font tuples, geometry, component states) as JSON, plus PNG screenshots.

Usage:
    python tools/design_capture.py [out_dir]

Default out_dir is `design-evidence/` in the project root. The JSON artifacts
are the evidence targets referenced by `design-evidence.json` and DESIGN.md.
"""
from __future__ import annotations

import json
import os
import platform
import re
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_LOGGING_RULES", "qt.multimedia.*=false")
os.environ["QT_SCALE_FACTOR"] = "1"
if not os.environ.get("QT_QPA_FONTDIR"):
    _fonts = Path("C:/Windows/Fonts")
    if _fonts.is_dir():
        os.environ["QT_QPA_FONTDIR"] = str(_fonts)

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PyQt6.QtCore import QEventLoop, QPoint, QTimer  # noqa: E402
from PyQt6.QtGui import QFont, QFontInfo  # noqa: E402

from gui.theme import C, _HUE_LINKED  # noqa: E402
from gui import style as gstyle  # noqa: E402
from gui.notice_board import MAX_BOARD_HEIGHT, MAX_ROWS_HEIGHT  # noqa: E402

_HEX = re.compile(r"#[0-9a-fA-F]{6}")


# ── helpers ──────────────────────────────────────────────────────────────────
def _settle(app, ms: int = 250) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()
    app.processEvents()


def _rect(win, w) -> dict:
    pt = w.mapTo(win, QPoint(0, 0))
    return {"x": pt.x(), "y": pt.y(), "w": w.width(), "h": w.height()}


def _font(f: QFont) -> dict:
    info = QFontInfo(f)
    weight = int(f.weight().value) if hasattr(f.weight(), "value") else int(f.weight())
    return {
        "requestedFamilies": list(f.families()),
        "resolvedFamily": info.family(),
        "pixelSize": info.pixelSize(),
        "pointSize": round(float(f.pointSizeF()), 2),
        "weight": weight,
        "italic": bool(f.italic()),
        "letterSpacingPx": round(float(f.letterSpacing()), 2),
    }


def _qlabel(win, label) -> dict:
    ss = label.styleSheet() or ""
    colour = _HEX.search(ss)
    out = {
        "text": label.text(),
        "geometry": _rect(win, label),
        "font": _font(label.font()),
        "styleSheet": ss,
        "colour": colour.group(0) if colour else None,
    }
    return out


def _contrast(a: str, b: str) -> float:
    def _lum(h: str) -> float:
        h = h.lstrip("#")
        vals = [int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
        lin = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in vals]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return round((la + 0.05) / (lb + 0.05), 2)


def _layout_metrics(layout) -> dict:
    if layout is None:
        return {}
    m = layout.contentsMargins()
    return {
        "margins": [m.left(), m.top(), m.right(), m.bottom()],
        "spacing": layout.spacing(),
    }


def _visible_in(widget, viewport) -> bool:
    """Is any part of widget inside the viewport's rect (viewport parent space)?"""
    if not widget.isVisible():
        return False
    top_left = widget.mapTo(viewport.parentWidget(), QPoint(0, 0))
    vp = viewport.geometry()
    return (top_left.x() < vp.right() and top_left.x() + widget.width() > vp.left()
            and top_left.y() < vp.bottom() and top_left.y() + widget.height() > vp.top())


# ── token capture ────────────────────────────────────────────────────────────
_PALETTE_ROLES = {
    "BG": "ink ground (window and stage well)",
    "PANEL": "flat panel fill",
    "PANEL2": "raised panel step",
    "BORDER": "quiet brass hairline",
    "BORDER_A": "brass hairline, strong",
    "BORDER_B": "brass hairline, accent edge",
    "PRI": "warm ivory primary",
    "PRI_DIM": "ivory dim",
    "PRI_GHO": "ivory ghost fill (selected / focus chip)",
    "ACC": "vermilion, live/attention only",
    "ACC2": "amber, degraded/attention",
    "AMB": "amber, codes and figures",
    "GREEN": "state green",
    "GREEN_D": "state green, dim",
    "RED": "state red",
    "MUTED_C": "muted / interrupt red",
    "TEXT": "primary text",
    "TEXT_MED": "secondary text",
    "TEXT_DIM": "dim text (hints, timestamps)",
    "WHITE": "bright text and marks",
    "DARK": "deep well",
    "BAR_BG": "bar ground",
}

_CONTRAST_PAIRS = (
    ("TEXT", "BG"), ("TEXT", "PANEL"), ("TEXT_MED", "PANEL"), ("TEXT_MED", "BG"),
    ("TEXT_DIM", "PANEL"), ("TEXT_DIM", "BG"), ("PRI", "PANEL"), ("PRI", "BG"),
    ("WHITE", "PANEL"), ("GREEN", "PANEL"), ("ACC", "PANEL"), ("AMB", "PANEL"),
    ("PRI_DIM", "BG"), ("TEXT_DIM", "PRI_GHO"), ("TEXT_MED", "PANEL2"),
)


def capture_tokens(win) -> dict:
    palette = {}
    for name in sorted(vars(C)):
        val = getattr(C, name)
        if not (name.isupper() and isinstance(val, str) and _HEX.fullmatch(val)):
            continue
        palette[name] = {
            "value": val,
            "role": _PALETTE_ROLES.get(name, ""),
            "hueLinked": name in _HUE_LINKED,
        }

    def _slug(s: str) -> str:
        return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")

    roles = {}
    painted_roles = {
        "panel-title": ("display", gstyle.px_font(12, QFont.Weight.DemiBold, spacing=2.2), "gui/widgets.py HoloPanel._paint_hud"),
        "panel-code": ("mono", gstyle.px_font(10, mono=True), "gui/widgets.py HoloPanel._paint_hud"),
        "notice-header": ("display", gstyle.px_font(12, QFont.Weight.DemiBold, spacing=2.2), "gui/notice_board.py NoticeBoard.__init__"),
        "notice-count": ("mono", gstyle.px_font(10, mono=True), "gui/notice_board.py NoticeBoard.__init__"),
        "dock-button-label": ("display", gstyle.px_font(9, QFont.Weight.DemiBold, spacing=1.4), "gui/look.py DockButton.paintEvent"),
        "dock-status-and-hint": ("display", gstyle.px_font(9, QFont.Weight.DemiBold, spacing=1.3), "gui/look.py Dock.paintEvent"),
        "icon-button-label": ("display", gstyle.px_font(11, QFont.Weight.DemiBold, spacing=1.6), "gui/widgets.py IconButton.paintEvent"),
        "state-chip-label": ("display", gstyle.px_font(12, QFont.Weight.DemiBold, spacing=2.6), "gui/widgets.py StateChip.paintEvent"),
        "input-prompt": ("display", gstyle.px_font(20, QFont.Weight.Light), "gui/window.py _build_input_row"),
        "chat-label": ("display", gstyle.px_font(10, QFont.Weight.DemiBold, spacing=1.6), "gui/widgets.py ChatLogWidget.append_line"),
        "chat-timestamp": ("mono", gstyle.px_font(9, mono=True), "gui/widgets.py ChatLogWidget.append_line"),
        "chat-empty": ("serif", gstyle.serif_font(11, italic=True), "gui/widgets.py ChatLogWidget.__init__"),
        "notice-title": ("serif", gstyle.serif_font(11, italic=True), "gui/notice_board.py NoticeRow.__init__"),
        "notice-time": ("mono", gstyle.px_font(9, mono=True), "gui/notice_board.py NoticeRow.__init__"),
        "notice-body": ("display", gstyle.px_font(12), "gui/notice_board.py NoticeRow.__init__"),
        "notice-empty": ("serif", gstyle.serif_font(11, italic=True), "gui/notice_board.py NoticeBoard.__init__"),
    }
    for slug, (family, font, source) in painted_roles.items():
        roles[slug] = {"familyRole": family, **_font(font), "source": source}

    runtime_roles = {
        "masthead-name": getattr(win, "_title_lbl", None),
        "masthead-subtitle": getattr(win, "_sub_lbl", None),
        "masthead-clock": getattr(win, "_clock_lbl", None),
        "masthead-date": getattr(win, "_date_lbl", None),
        "chat-body": getattr(win, "_chat", None),
        "command-input": getattr(win, "_input", None),
    }
    nav = getattr(win, "_nav_rail", None)
    if nav is not None and nav.buttons:
        runtime_roles["nav-item"] = nav.buttons["activity"]
    for slug, w in runtime_roles.items():
        if w is None:
            continue
        roles[slug] = {"familyRole": "runtime", **_font(w.font()),
                       "source": f"runtime: {type(w).__name__}"}

    typography = {
        "families": {
            "display": gstyle.DISPLAY_FAMILIES,
            "mono": gstyle.MONO_FAMILIES,
            "serif": gstyle.SERIF_FAMILIES,
        },
        "resolved": {
            "display": QFontInfo(gstyle.hud_font(10)).family(),
            "mono": QFontInfo(gstyle.mono_font(10)).family(),
            "serif": QFontInfo(gstyle.serif_font(10)).family(),
        },
        "roles": roles,
    }

    spacing = {
        "window": {"default": [980, 700], "minimum": [820, 580]},
        "mastheadHeightPx": win._header.height() if hasattr(win, "_header") else None,
        "bodyMarginsPx": (lambda root_lay: _layout_metrics(root_lay.itemAt(1).layout()) if root_lay is not None and root_lay.count() > 1 else {})(
            win.centralWidget().layout()),
        "bodyGapPx": 10,
        "navRailWidthPx": win._nav_rail.width() if hasattr(win, "_nav_rail") else None,
        "rightRailWidthPx": win._right_panel.width() if hasattr(win, "_right_panel") else None,
        "footerHeightPx": win._dock.height() if hasattr(win, "_dock") else None,
        "chatDockHeightPx": win._chat_dock.height() if hasattr(win, "_chat_dock") else None,
        "noticeBoard": _layout_metrics(win._notice_board.layout()) if hasattr(win, "_notice_board") else {},
        "chatDock": _layout_metrics(win._chat_dock.layout()) if hasattr(win, "_chat_dock") else {},
        "rightRail": _layout_metrics(win._right_panel.layout()) if hasattr(win, "_right_panel") else {},
        "centerColumn": _layout_metrics(win._center_col.layout()) if hasattr(win, "_center_col") else {},
        "noticeBoardMaxHeightPx": MAX_BOARD_HEIGHT,
        "noticeRowsMaxHeightPx": MAX_ROWS_HEIGHT,
        "navItemHeightPx": win._nav_rail.buttons["activity"].height() if hasattr(win, "_nav_rail") else None,
        "commandInputFontPx": win._input.font().pixelSize() if hasattr(win, "_input") else None,
    }

    contrast = {}
    for a, b in _CONTRAST_PAIRS:
        contrast[f"{a}-on-{b}"] = _contrast(getattr(C, a), getattr(C, b))

    shapes = {
        "panelRadiusPx": 0,
        "panelFramePx": 1,
        "stateChipChamferPx": 9,
        "noticeRowLeftRulePx": 3,
        "buttonLeftRulePx": 3,
        "buttonRadiusPx": 0,
        "dockButtonBoxPx": 26,
        "dockButtonTouchPx": [66, 52],
        "navActiveRulePx": 2,
        "navRulePx": 1,
        "statusDotRadiusPx": 2.6,
        "floatingPanelBorderAlpha": 0.25,
        "arcLogoPx": [34, 34],
        "scrollbarWidthPx": 6,
    }

    return {
        "source": {
            "kind": "local-app",
            "app": "JARVIS",
            "appVersion": "MARK LVIII",
            "method": "Qt runtime introspection of the offscreen MainWindow plus source constants",
            "qtPlatform": os.environ.get("QT_QPA_PLATFORM"),
            "os": platform.system(),
            "scale": 1.0,
        },
        "palette": palette,
        "typography": typography,
        "spacing": spacing,
        "shapes": shapes,
        "contrast": contrast,
    }


# ── structure capture ────────────────────────────────────────────────────────
_BANDS = (
    ("masthead", lambda w: getattr(w, "_header", None)),
    ("navRail", lambda w: getattr(w, "_nav_rail", None)),
    ("stageWell", lambda w: getattr(w, "_stage_well", None)),
    ("chatDock", lambda w: getattr(w, "_chat_dock", None)),
    ("rightRail", lambda w: getattr(w, "_right_panel", None)),
    ("noticeBoard", lambda w: getattr(w, "_notice_board", None)),
    ("railStack", lambda w: getattr(w, "_rail_stack", None)),
    ("commandPanel", lambda w: getattr(w, "_cmd_panel", None)),
    ("footerDock", lambda w: getattr(w, "_dock", None)),
)


def _bands(win) -> dict:
    out = {}
    for name, getter in _BANDS:
        w = getter(win)
        if w is None:
            continue
        out[name] = {
            "class": type(w).__name__,
            "objectName": w.objectName(),
            "geometry": _rect(win, w),
            "visible": bool(w.isVisible()),
        }
    return out


def _notice_state(win, win_widget) -> dict:
    board = win._notice_board
    rows = board.rows()
    vp = board._scroll.viewport()
    row_info = []
    for r in rows:
        row_info.append({
            "title": r.title,
            "unread": r.unread,
            "expanded": r.expanded,
            "geometry": _rect(win_widget, r),
            "inScrollViewport": _visible_in(r, vp),
        })
    return {
        "height": board.height(),
        "geometry": _rect(win_widget, board),
        "rowsTotal": len(rows),
        "rowsInViewport": sum(1 for r in row_info if r["inScrollViewport"]),
        "rowHeights": [r.height() for r in rows],
        "scrollViewportHeight": vp.height(),
        "scrollViewportGeometry": _rect(win_widget, vp),
        "emptyStateVisible": bool(board._empty.isVisible()),
        "rows": row_info,
    }


def capture_structure(win, app) -> dict:
    win.resize(980, 700)
    _settle(app)
    desktop = {
        "windowTitle": win.windowTitle(),
        "windowSize": {"w": win.width(), "h": win.height()},
        "minimumSize": {"w": win.minimumWidth(), "h": win.minimumHeight()},
        "bands": _bands(win),
    }

    # Startup nav state (default rail page is activity).
    startup_selected = [p for p, b in win._nav_rail.buttons.items() if b.isChecked()]
    nav_unselected_style = win._nav_rail.buttons["activity"].styleSheet()

    # Notice board states: empty, then two rows, one acknowledged.
    empty_board = _notice_state(win, win)
    win._show_notice("Morning briefing", "Three headlines from your sources are ready.")
    win._show_notice("Build finished", "The coding task 'refactor theme tokens' passed its checks.")
    _settle(app)
    two_rows = _notice_state(win, win)
    if len(win._notice_board.rows()) > 1:
        win._notice_board.rows()[-1].acknowledge()
    _settle(app)
    one_ack = _notice_state(win, win)

    win.show_rail_page("systems")
    _settle(app)
    selected_after = [p for p, b in win._nav_rail.buttons.items() if b.isChecked()]
    nav_selected_style = win._nav_rail.buttons["systems"].styleSheet()
    win.show_rail_page("activity")
    _settle(app)

    chat_empty_hint = {
        "placeholder": win._chat._empty_lbl.text(),
        "visible": bool(win._chat._empty_lbl.isVisible()),
        "font": _font(win._chat._empty_lbl.font()),
    }

    # Populated chat dock.
    win._apply_state("LISTENING")
    win._log_sig.emit("You: Jarvis, what is on my schedule today?")
    win._log_sig.emit("JARVIS: You have a design review at 15:30 and a call with the studio at 17:00.")
    win._apply_caption("Good evening. All systems are nominal. Two messages are waiting for your attention.")
    _settle(app)
    chat_entries = len(win._chat._entries)

    compact_win = win.width()
    win.resize(820, 580)
    _settle(app)
    compact = {
        "windowSize": {"w": win.width(), "h": win.height()},
        "bands": _bands(win),
        "chatEntries": len(win._chat._entries),
    }

    # Content panel open at the default size.
    win.resize(980, 700)
    _settle(app)
    win._show_content("MORNING BRIEFING",
                      "Three headlines from your sources are ready.\n\n"
                      "1. Design systems in 2027\n2. The quiet return of print")
    _settle(app)
    content_open = {
        "bands": _bands(win),
        "contentVisible": bool(win._content_panel.isVisible()),
        "splitterSizes": list(win._center_split.sizes()),
        "contentGeometry": _rect(win, win._content_panel),
        "chatDockGeometry": _rect(win, win._chat_dock),
    }
    win._content_panel.hide()
    win.resize(980, 700)
    _settle(app)

    nav_rules = [c for c in win._nav_rail.findChildren(object)
                 if type(c).__name__ == "QFrame" and c.objectName() == "NavRule"]
    navigation = {
        "destinations": list(win._nav_rail.buttons.keys()),
        "count": len(win._nav_rail.buttons),
        "groupRules": len(nav_rules),
    }

    return {
        "navigation": navigation,
        "desktop": desktop,
        "compact": compact,
        "states": {
            "navStartup": {
                "railPage": win._rail_page,
                "selected": startup_selected,
                "selectedCount": len(startup_selected),
            },
            "navAfterSelectSystems": {
                "selected": selected_after,
                "selectedStyle": nav_selected_style,
                "unselectedStyle": nav_unselected_style,
            },
            "noticeBoardEmpty": empty_board,
            "noticeBoardTwoRows": two_rows,
            "noticeBoardOneAcknowledged": one_ack,
            "chatDockEmpty": chat_empty_hint,
            "chatDockPopulated": {"entries": chat_entries, "windowWidth": compact_win},
            "contentOpen": content_open,
        },
    }


# ── component captures ───────────────────────────────────────────────────────
def capture_masthead(win) -> dict:
    header = win._header
    children = {
        "logo": (lambda lw: {"class": "ArcLogo", "geometry": _rect(win, lw)} if lw is not None else None)(
            next((c for c in header.findChildren(object) if type(c).__name__ == "ArcLogo"), None)),
        "name": _qlabel(win, win._title_lbl),
        "subtitle": _qlabel(win, win._sub_lbl),
        "stateChip": {"class": "StateChip", "geometry": _rect(win, win._state_chip),
                      "font": _font(gstyle.px_font(12, QFont.Weight.DemiBold, spacing=2.6)),
                      "currentState": win._state_chip._state},
        "clock": _qlabel(win, win._clock_lbl),
        "date": _qlabel(win, win._date_lbl),
    }
    # Resolve the state-chip colour map against the palette.
    chip = win._state_chip
    state_colours = {}
    for state in ("INITIALISING", "LISTENING", "SPEAKING", "THINKING", "PROCESSING", "MUTED"):
        key = chip._COLOURS.get(state, "PRI")
        state_colours[state] = {"token": key, "value": getattr(C, key)}
    return {
        "root": {
            "class": "HeaderBar",
            "objectName": header.objectName(),
            "selectorNote": "MainWindow._header (HeaderBar, constructed in gui/window.py _build_header)",
            "geometry": _rect(win, header),
            "layout": _layout_metrics(header.layout()),
            "fixedHeightPx": header.height(),
        },
        "children": children,
        "colors": {
            "ground": C.BG,
            "bottomRule": C.BORDER_B,
            "name": C.PRI,
            "subtitle": C.TEXT_DIM,
            "clock": C.TEXT,
            "date": C.TEXT_DIM,
            "stateChipByState": state_colours,
        },
        "statesSeen": {
            "default": "INITIALISING",
            "listening": "LISTENING",
        },
    }


def capture_noticeboard(win) -> dict:
    board = win._notice_board
    rows = board.rows()
    row_json = []
    for r in rows:
        row_json.append({
            "title": r.title,
            "unread": r.unread,
            "expanded": r.expanded,
            "geometry": _rect(win, r),
            "layout": _layout_metrics(r.layout()),
            "titleLabel": _qlabel(win, r._title_lbl),
            "timeLabel": _qlabel(win, r._time_lbl),
            "bodyLabel": {
                "text": r._body_lbl.text(),
                "geometry": _rect(win, r._body_lbl),
                "font": _font(r._body_lbl.font()),
                "styleSheet": r._body_lbl.styleSheet(),
                "visible": bool(r._body_lbl.isVisible()),
            },
            "styleSheet": r.styleSheet(),
        })
    vp = board._scroll.viewport()
    return {
        "root": {
            "class": "NoticeBoard",
            "objectName": board.objectName(),
            "selectorNote": "MainWindow._notice_board (NoticeBoard in gui/notice_board.py)",
            "geometry": _rect(win, board),
            "layout": _layout_metrics(board.layout()),
            "maximumHeightPx": board.maximumHeight(),
            "styleSheet": board.styleSheet(),
        },
        "header": {
            "text": board._title_lbl.text(),
            "position": "top of the right rail",
            "label": _qlabel(win, board._title_lbl),
            "countLabel": _qlabel(win, board._count_lbl),
        },
        "emptyState": {
            "text": board._empty.text(),
            "geometry": _rect(win, board._empty),
            "font": _font(board._empty.font()),
            "visible": bool(board._empty.isVisible()),
            "colour": C.TEXT_DIM,
        },
        "scroll": {
            "geometry": _rect(win, vp),
            "maximumHeightPx": board._scroll.maximumHeight(),
            "rowGeometry": [r.height() for r in rows],
            "rowsInViewport": sum(1 for r in rows if _visible_in(r, vp)),
        },
        "rows": row_json,
        "limits": {
            "maxNotices": 50,
            "titleMaxChars": 64,
            "bodyMaxChars": 2000,
            "boardMaximumHeightPx": board.maximumHeight(),
        },
    }


def capture_chatdock(win) -> dict:
    dock = win._chat_dock
    chat = win._chat
    box = win._input.parentWidget()
    send = None
    for child in dock.findChildren(object):
        if type(child).__name__ == "IconButton":
            send = child
            break
    return {
        "root": {
            "class": "QFrame",
            "objectName": dock.objectName(),
            "selectorNote": "MainWindow._chat_dock (ChatDock frame in gui/window.py _build_chat_dock)",
            "geometry": _rect(win, dock),
            "fixedHeightPx": dock.maximumHeight(),
            "layout": _layout_metrics(dock.layout()),
            "styleSheet": dock.styleSheet(),
        },
        "chat": {
            "class": "ChatLogWidget",
            "geometry": _rect(win, chat),
            "font": _font(chat.font()),
            "entries": len(chat._entries),
            "plainText": chat.toPlainText(),
            "styleSheet": chat.styleSheet(),
            "labelFont": _font(gstyle.px_font(10, QFont.Weight.DemiBold, spacing=1.6)),
            "timestampFont": _font(gstyle.px_font(9, mono=True)),
            "emptyLabel": {
                "text": chat._empty_lbl.text(),
                "geometry": _rect(win, chat._empty_lbl),
                "font": _font(chat._empty_lbl.font()),
                "visible": bool(chat._empty_lbl.isVisible()),
                "colour": C.TEXT_DIM,
            },
        },
        "inputFrame": {
            "class": "CommandFrame",
            "geometry": _rect(win, box),
            "fixedHeightPx": box.maximumHeight(),
            "chamferCutPx": 8,
        },
        "input": {
            "class": "QLineEdit",
            "geometry": _rect(win, win._input),
            "font": _font(win._input.font()),
            "placeholder": win._input.placeholderText(),
            "text": win._input.text(),
            "styleSheet": win._input.styleSheet(),
        },
        "prompt": {
            "text": "›",
            "font": _font(gstyle.px_font(20, QFont.Weight.Light)),
            "colour": C.PRI,
        },
        "send": None if send is None else {
            "class": type(send).__name__,
            "geometry": _rect(win, send),
            "sizePx": [send.width(), send.height()],
        },
    }


# ── screenshots ──────────────────────────────────────────────────────────────
def _clear_populated(win) -> None:
    for r in list(win._notice_board.rows()):
        win._notice_board._remove_row(r)
    win._chat.clear()
    win._chat._entries.clear()
    try:
        log = win._log
        log._queue.clear()
        log._typing = False
        log.clear()
    except Exception:
        pass
    win._input.clear()
    win._apply_caption("")


def _reset_for_empty(win, app) -> None:
    win._state_chip.set_state("INITIALISING")
    win._apply_state("INITIALISING")
    _clear_populated(win)
    win._content_panel.hide()
    _settle(app)


def _grab(win, app, path: Path, w: int, h: int) -> list:
    win.resize(w, h)
    _settle(app, 350)
    pix = win.grab()
    if pix.isNull() or not pix.save(str(path), "PNG"):
        raise RuntimeError(f"could not write {path}")
    return [pix.width(), pix.height()]


def main(argv: list[str]) -> int:
    out = Path(argv[1]) if len(argv) > 1 else ROOT / "design-evidence"
    out.mkdir(parents=True, exist_ok=True)
    shots = out / "screenshots"
    shots.mkdir(parents=True, exist_ok=True)

    from ui import JarvisUI

    ui = JarvisUI(str(ROOT / "face.png"))
    win = ui._win
    ov = getattr(win, "_overlay", None)
    if ov is not None and ov.isVisible():
        ov.hide()
    app = ui._app

    # Empty (startup) screenshots at three sizes.
    _reset_for_empty(win, app)
    shots_info = {}
    shots_info["window-empty-980x700.png"] = _grab(win, app, shots / "window-empty-980x700.png", 980, 700)
    shots_info["window-empty-820x580.png"] = _grab(win, app, shots / "window-empty-820x580.png", 820, 580)
    shots_info["window-empty-1400x900.png"] = _grab(win, app, shots / "window-empty-1400x900.png", 1400, 900)

    # Structure + component evidence (starts from the empty default state).
    _reset_for_empty(win, app)
    structure = capture_structure(win, app)

    # Populate for the component captures and populated screenshots.
    _clear_populated(win)
    win.resize(980, 700)
    _settle(app)
    win._apply_state("LISTENING")
    win._log_sig.emit("You: Jarvis, what is on my schedule today?")
    win._log_sig.emit("JARVIS: You have a design review at 15:30 and a call with the studio at 17:00.")
    win._input.setText("What is on my schedule today?")
    win._show_notice("Morning briefing", "Three headlines from your sources are ready.")
    win._show_notice("Build finished", "The coding task 'refactor theme tokens' passed its checks.")
    _settle(app)
    if len(win._notice_board.rows()) > 1:
        win._notice_board.rows()[-1].acknowledge()
    win._apply_caption("")
    _settle(app)

    masthead = capture_masthead(win)
    noticeboard = capture_noticeboard(win)
    chatdock = capture_chatdock(win)

    _settle(app, 1400)
    shots_info["window-populated-980x700.png"] = _grab(win, app, shots / "window-populated-980x700.png", 980, 700)
    shots_info["window-populated-820x580.png"] = _grab(win, app, shots / "window-populated-820x580.png", 820, 580)

    # Content panel open (briefing) at the default size.
    win.resize(980, 700)
    _settle(app)
    win._show_content("MORNING BRIEFING",
                      "Three headlines from your sources are ready.\n\n"
                      "1. Design systems in 2027\n2. The quiet return of print\n"
                      "3. Why desktop apps feel fast again")
    _settle(app)
    shots_info["window-content-980x700.png"] = _grab(
        win, app, shots / "window-content-980x700.png", 980, 700)
    win._content_panel.hide()
    _settle(app)

    tokens = capture_tokens(win)

    artifacts = {
        "tokens.json": tokens,
        "structure.json": structure,
        "component-masthead.json": masthead,
        "component-noticeboard.json": noticeboard,
        "component-chatdock.json": chatdock,
    }
    for name, data in artifacts.items():
        with (out / name).open("w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        print("capture: wrote", out / name)
    print("capture: wrote", len(shots_info), "screenshots to", shots)
    with (out / "screenshots.json").open("w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps({"capturedAt": int(time.time() * 1000), "screenshots": shots_info}, indent=2) + "\n")
    win.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
