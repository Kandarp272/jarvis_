"""gui/math_text.py — Handwritten textbook math typesetter for Veridic Smart Blackboard.

Converts plain stored notation (keeping raw strings 100% untouched for laser
cues, tests, and quiz grounding!) into a recursive layout tree supporting:
  - Raised superscripts:  x^2, (-7)^2, 10^-3, e^-x, a^(n+1), x^{2k+1}, x^2y
  - Lowered subscripts:   H_2O, CO_2, x_1, v_0, a_n, a_{n-1} (ignores snake_case!)
  - Hand-drawn radicals:  sqrt(b^2 - 4ac), sqrt(D), cbrt(8), nested roots
  - Stacked fractions:    \\frac{a}{b}, [-b +/- sqrt(b^2 - 4ac)] / 2a, (-7 +/- 5) / 4,
                          b/2a, c/a, 1/f, 1/2, V^2/R (ignores dates, URLs, units, prose!)
  - Safe chalk symbols:   +/- -> ± (native glyph), != -> vector ≠, >= -> ≥, <= -> ≤
                          (avoids missing glyphs in Ink Free!)

Zero hardcoded hex colors: always paints with the caller's active QPen color.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QFont, QFontMetricsF, QPainter, QPainterPath, QPen

SUP_SCALE = 0.64
SUP_LIFT = 0.42
SUB_SCALE = 0.64
SUB_DROP = 0.20
FRAC_SCALE = 0.80
_SKIP_PROSE_FRACS = {
    "m/s", "km/h", "km/hr", "cm/s", "m/min", "w/o", "a/c", "i/o", "p/a",
    "and/or", "yes/no", "on/off", "true/false", "either/or", "am/pm",
}
_COMPACT_TERM_RE = re.compile(
    r"(?:\d*[A-Za-z](?:\^(?:\{[^}]+\}|\([^)]+\)|[-+]?(?:\d+|[A-Za-z]))|_(?:\{[^}]+\}|\([^)]+\)|\d+|[A-Za-z]))*|\d+)"
)


def _font_px(font: QFont) -> float:
    px = font.pixelSize()
    if px > 0:
        return float(px)
    return max(12.0, float(font.pointSizeF()) * 1.33)


def _scaled_font(base: QFont, scale: float, min_px: int = 10) -> QFont:
    f = QFont(base)
    f.setPixelSize(max(min_px, int(round(_font_px(base) * scale))))
    return f


# ── Parsing Helpers ─────────────────────────────────────────────────────────

def _find_matching(s: str, open_idx: int, open_ch: str, close_ch: str) -> int:
    depth = 0
    for i in range(open_idx, len(s)):
        c = s[i]
        if c == open_ch:
            depth += 1
        elif c == close_ch:
            depth -= 1
            if depth == 0:
                return i
    return -1


def _strip_outer_group(s: str) -> tuple[str, int]:
    """Strip a single wrapping `(...)`, `[...]`, or `{...}` if it encloses all of `s`."""
    pairs = {"(": ")", "[": "]", "{": "}"}
    if len(s) >= 2 and s[0] in pairs and _find_matching(s, 0, s[0], pairs[s[0]]) == len(s) - 1:
        return s[1:-1], 1
    return s, 0


def _looks_like_math_term(tok: str) -> bool:
    t = tok.strip()
    if not t:
        return False
    if any(ch in t for ch in ("^", "_", "0", "1", "2", "3", "4", "5", "6", "7", "8", "9")):
        return True
    if len(t) == 1 and t.isalpha():
        return True
    if t.lower() in ("dx", "dy", "dt", "du", "dv"):
        return True
    return False


def _looks_like_bracketed_math(inner: str) -> bool:
    t = inner.strip()
    if not t:
        return False
    return bool(re.search(r"[+\-=^_*/0-9]|sqrt|cbrt|√", t))


@dataclass
class _Node:
    kind: str  # text | sup | sub | sqrt | cbrt | frac | op | seq
    raw_start: int
    raw_end: int
    text: str = ""
    children: list[_Node] = field(default_factory=list)
    num: list[_Node] = field(default_factory=list)
    den: list[_Node] = field(default_factory=list)
    # Populated by _layout()
    w: float = 0.0
    asc: float = 0.0
    desc: float = 0.0
    x: float = 0.0
    y: float = 0.0  # baseline relative to parent baseline
    font: QFont | None = None
    extra: dict[str, Any] = field(default_factory=dict)


_SUP_BODY_RE = re.compile(r"\^(?:\{([^}]+)\}|\(([^)]+)\)|([-+]?(?:\d+|[A-Za-z])))")
_SUB_BODY_RE = re.compile(r"_(?:\{([^}]+)\}|\(([^)]+)\)|(\d+|[A-Za-z](?![A-Za-z_])))")
_SCRIPT_RE_ANY_OP = re.compile(r"(\+/-|!=|>=|<=)")


def _parse_expr(s: str, offset: int = 0) -> list[_Node]:
    """Parse `s` into a sequence of layout AST nodes preserving raw indices."""
    nodes: list[_Node] = []
    n = len(s)
    i = 0
    buf_start = 0

    def _flush_text(end_i: int) -> None:
        if end_i > buf_start:
            nodes.append(_Node("text", offset + buf_start, offset + end_i, text=s[buf_start:end_i]))

    def _try_parse_compact_frac_end() -> tuple[int, int, str, int, int, str] | None:
        return None

    while i < n:
        ch = s[i]

        # 1) \frac{num}{den}
        if s.startswith("\\frac{", i):
            num_close = _find_matching(s, i + 5, "{", "}")
            if num_close > 0 and num_close + 1 < n and s[num_close + 1] == "{":
                den_close = _find_matching(s, num_close + 1, "{", "}")
                if den_close > 0:
                    _flush_text(i)
                    num_nodes = _parse_expr(s[i + 6:num_close], offset + i + 6)
                    den_nodes = _parse_expr(s[num_close + 2:den_close], offset + num_close + 2)
                    nodes.append(_Node("frac", offset + i, offset + den_close + 1, num=num_nodes, den=den_nodes))
                    i = den_close + 1
                    buf_start = i
                    continue

        # 2) Inline vector math operators (avoid missing glyphs in Ink Free)
        if s.startswith("+/-", i):
            _flush_text(i)
            nodes.append(_Node("text", offset + i, offset + i + 3, text="±"))
            i += 3
            buf_start = i
            continue
        if s.startswith("!=", i) and (i == 0 or s[i - 1] != "!"):
            _flush_text(i)
            nodes.append(_Node("op", offset + i, offset + i + 2, text="≠"))
            i += 2
            buf_start = i
            continue
        if s.startswith(">=", i):
            _flush_text(i)
            nodes.append(_Node("op", offset + i, offset + i + 2, text="≥"))
            i += 2
            buf_start = i
            continue
        if s.startswith("<=", i):
            _flush_text(i)
            nodes.append(_Node("op", offset + i, offset + i + 2, text="≤"))
            i += 2
            buf_start = i
            continue

        # 3) sqrt(...) / cbrt(...) / √(...) / √x
        rad_kind = ""
        rad_len = 0
        if s.startswith("sqrt(", i) or s.startswith("sqrt{", i):
            rad_kind, rad_len = "sqrt", 4
        elif s.startswith("cbrt(", i) or s.startswith("cbrt{", i):
            rad_kind, rad_len = "cbrt", 4
        elif ch == "√" and i + 1 < n and s[i + 1] in "({":
            rad_kind, rad_len = "sqrt", 1
        elif ch == "√" and i + 1 < n and s[i + 1].isalnum():
            # Simple √D or √2 without parens
            j = i + 1
            while j < n and (s[j].isalnum() or s[j] in "^_"):
                j += 1
            _flush_text(i)
            inner_nodes = _parse_expr(s[i + 1:j], offset + i + 1)
            rad = _Node("sqrt", offset + i, offset + j, children=inner_nodes)
            # Check if immediately followed by ` / den`
            frac_node, next_i = _maybe_consume_trailing_frac(s, offset, rad, j)
            if frac_node is not None:
                nodes.append(frac_node)
                i = next_i
            else:
                nodes.append(rad)
                i = j
            buf_start = i
            continue

        if rad_kind:
            open_pos = i + rad_len
            close_ch = ")" if s[open_pos] == "(" else "}"
            close_pos = _find_matching(s, open_pos, s[open_pos], close_ch)
            if close_pos > open_pos:
                _flush_text(i)
                inner = _parse_expr(s[open_pos + 1:close_pos], offset + open_pos + 1)
                rad = _Node(rad_kind, offset + i, offset + close_pos + 1, children=inner)
                frac_node, next_i = _maybe_consume_trailing_frac(s, offset, rad, close_pos + 1)
                if frac_node is not None:
                    nodes.append(frac_node)
                    i = next_i
                else:
                    nodes.append(rad)
                    i = close_pos + 1
                buf_start = i
                continue

        # 4) Bracketed fraction numerator: `(expr) / den` or `[expr] / den`
        if ch in "([":
            close_ch = ")" if ch == "(" else "]"
            close_pos = _find_matching(s, i, ch, close_ch)
            if close_pos > i + 1:
                inner_txt = s[i + 1:close_pos]
                # Check if followed by optional spaces + `/` + denominator
                after = close_pos + 1
                while after < n and s[after] == " ":
                    after += 1
                if after < n and s[after] == "/" and _looks_like_bracketed_math(inner_txt):
                    # Avoid `://` and `+/-`
                    if (after + 1 >= n or s[after + 1] != "/") and not (after > 0 and s[after - 1] == "+"):
                        den_start = after + 1
                        while den_start < n and s[den_start] == " ":
                            den_start += 1
                        den_parsed = _consume_den(s, den_start)
                        if den_parsed is not None:
                            d_raw_s, d_raw_e, d_inner_s, d_inner_e = den_parsed
                            # Make sure it's not a chained slash `a / b / c`
                            chk = d_raw_e
                            while chk < n and s[chk] == " ":
                                chk += 1
                            if chk >= n or s[chk] != "/":
                                _flush_text(i)
                                num_nodes = _parse_expr(inner_txt, offset + i + 1)
                                den_nodes = _parse_expr(s[d_inner_s:d_inner_e], offset + d_inner_s)
                                nodes.append(_Node(
                                    "frac", offset + i, offset + d_raw_e,
                                    num=num_nodes, den=den_nodes,
                                ))
                                i = d_raw_e
                                buf_start = i
                                continue
                # Even without `/`, check if `(expr)` is right before `^` so `(b/2a)^2` works cleanly!
                if close_pos + 1 < n and s[close_pos + 1] in "^_":
                    pass  # fall through so inner `/` still stacks naturally

        # 5) Superscript `^` attached to a non-space base
        if ch == "^" and i > 0 and not s[i - 1].isspace():
            m = _SUP_BODY_RE.match(s, i)
            if m:
                _flush_text(i)
                exp_txt = next(g for g in m.groups() if g is not None)
                g_idx = next(idx for idx, g in enumerate(m.groups(), 1) if g is not None)
                inner_off = 2 if g_idx in (1, 2) else 1
                sub_nodes = _parse_expr(exp_txt, offset + i + inner_off)
                nodes.append(_Node("sup", offset + i, offset + m.end(), children=sub_nodes))
                i = m.end()
                buf_start = i
                continue

        # 6) Subscript `_` (school-safe: skips snake_case identifiers!)
        if ch == "_" and i > 0 and (s[i - 1].isalnum() or s[i - 1] in ")}"):
            m = _SUB_BODY_RE.match(s, i)
            if m:
                _flush_text(i)
                sub_txt = next(g for g in m.groups() if g is not None)
                g_idx = next(idx for idx, g in enumerate(m.groups(), 1) if g is not None)
                inner_off = 2 if g_idx in (1, 2) else 1
                sub_nodes = _parse_expr(sub_txt, offset + i + inner_off)
                nodes.append(_Node("sub", offset + i, offset + m.end(), children=sub_nodes))
                i = m.end()
                buf_start = i
                continue

        # 7) Compact unbracketed fraction `num/den` (e.g. `1/2`, `b/2a`, `c/a`, `V^2/R`, `1/f`)
        if ch == "/" and i > 0 and i + 1 < n:
            prev_ch, next_ch = s[i - 1], s[i + 1]
            # Never stack `+/-`, `://`, `//`, spaced prose slashes
            if prev_ch != "+" and next_ch != "-" and prev_ch != ":" and next_ch != "/" and prev_ch != "/":
                if not prev_ch.isspace() and not next_ch.isspace():
                    # Walk backward for numerator token (even across already-parsed `sup`/`sub` nodes like `V^2/R`!)
                    ns = i
                    while ns > 0 and s[ns - 1] not in " \t()[]{}+-=,;:!?/":
                        ns -= 1
                    # Walk forward for denominator token
                    de = i + 1
                    while de < n and s[de] not in " \t()[]{}+-=,;:!?/":
                        de += 1
                    # Reject chained date/path `12/05/2026` or `a/b/c`
                    is_chain = (de < n and s[de] == "/") or (ns > 0 and s[ns - 1] == "/")
                    num_txt = s[ns:i]
                    den_txt = s[i + 1:de]
                    pair_low = f"{num_txt}/{den_txt}".lower()
                    if (
                        not is_chain
                        and num_txt
                        and den_txt
                        and pair_low not in _SKIP_PROSE_FRACS
                        and _looks_like_math_term(num_txt)
                        and _looks_like_math_term(den_txt)
                        and _COMPACT_TERM_RE.fullmatch(num_txt)
                        and _COMPACT_TERM_RE.fullmatch(den_txt)
                    ):
                        raw_ns = offset + ns
                        if ns >= buf_start:
                            _flush_text(ns)
                        else:
                            # Rewind any trailing text/sup/sub nodes belonging to `num_txt`
                            while nodes and nodes[-1].raw_start >= raw_ns:
                                nodes.pop()
                            if nodes and nodes[-1].kind == "text" and nodes[-1].raw_end > raw_ns:
                                prev_nd = nodes[-1]
                                keep_len = raw_ns - prev_nd.raw_start
                                if keep_len > 0:
                                    prev_nd.text = prev_nd.text[:keep_len]
                                    prev_nd.raw_end = raw_ns
                                else:
                                    nodes.pop()
                        num_nodes = _parse_expr(num_txt, raw_ns)
                        den_nodes = _parse_expr(den_txt, offset + i + 1)
                        nodes.append(_Node(
                            "frac", raw_ns, offset + de,
                            num=num_nodes, den=den_nodes,
                        ))
                        i = de
                        buf_start = i
                        continue

        i += 1

    _flush_text(n)
    return nodes


def _consume_den(s: str, start: int) -> tuple[int, int, int, int] | None:
    """Parse denominator after `/` -> ``(raw_s, raw_e, inner_s, inner_e)``."""
    n = len(s)
    if start >= n:
        return None
    if s[start] in "([":
        close_ch = ")" if s[start] == "(" else "]"
        close_pos = _find_matching(s, start, s[start], close_ch)
        if close_pos > start + 1:
            return (start, close_pos + 1, start + 1, close_pos)
        return None
    if s.startswith("sqrt(", start) or s.startswith("cbrt(", start):
        close_pos = _find_matching(s, start + 4, "(", ")")
        if close_pos > start + 5:
            return (start, close_pos + 1, start, close_pos + 1)
        return None
    j = start
    while j < n and s[j] not in " \t()[]{}+-=,;:!?/":
        j += 1
    if j > start and _looks_like_math_term(s[start:j]):
        return (start, j, start, j)
    return None


def _maybe_consume_trailing_frac(s: str, offset: int, rad: _Node, after_idx: int) -> tuple[_Node | None, int]:
    """Turn `sqrt(b^2 - 4ac) / 2a` into a stacked fraction cleanly."""
    n = len(s)
    k = after_idx
    while k < n and s[k] == " ":
        k += 1
    if k < n and s[k] == "/" and (k + 1 >= n or s[k + 1] != "/"):
        ds = k + 1
        while ds < n and s[ds] == " ":
            ds += 1
        den_parsed = _consume_den(s, ds)
        if den_parsed is not None:
            d_raw_s, d_raw_e, d_inner_s, d_inner_e = den_parsed
            den_nodes = _parse_expr(s[d_inner_s:d_inner_e], offset + d_inner_s)
            frac = _Node("frac", rad.raw_start, offset + d_raw_e, num=[rad], den=den_nodes)
            return frac, d_raw_e
    return None, after_idx


def has_rich_math(text: str) -> bool:
    s = str(text or "")
    return any(tok in s for tok in ("^", "_", "/", "sqrt", "cbrt", "√", "!=", ">=", "<=", "\\frac"))


# ── Recursive Layout Engine ─────────────────────────────────────────────────

def _layout_seq(nodes: list[_Node], font: QFont, x0: float = 0.0, y0: float = 0.0) -> tuple[float, float, float]:
    """Position `nodes` horizontally starting at `(x0, y0)`; return ``(width, asc, desc)``."""
    base_px = _font_px(font)
    fm = QFontMetricsF(font)
    cx = x0
    max_asc = fm.ascent()
    max_desc = fm.descent()

    for nd in nodes:
        nd.font = font
        if nd.kind == "text":
            nd.x, nd.y = cx, y0
            nd.w = fm.horizontalAdvance(nd.text)
            nd.asc = fm.ascent()
            nd.desc = fm.descent()
        elif nd.kind == "op":
            nd.x, nd.y = cx, y0
            nd.w = max(base_px * 0.56, fm.horizontalAdvance("=") + 2.0)
            nd.asc = fm.ascent()
            nd.desc = fm.descent()
        elif nd.kind == "sup":
            sf = _scaled_font(font, SUP_SCALE)
            lift = base_px * SUP_LIFT
            cw, ca, cd = _layout_seq(nd.children, sf, cx, y0 - lift)
            nd.x, nd.y = cx, y0 - lift
            nd.w = cw + 1.0
            nd.asc = max(fm.ascent(), lift + ca)
            nd.desc = max(0.0, cd - lift)
        elif nd.kind == "sub":
            sf = _scaled_font(font, SUB_SCALE)
            drop = base_px * SUB_DROP
            cw, ca, cd = _layout_seq(nd.children, sf, cx, y0 + drop)
            nd.x, nd.y = cx, y0 + drop
            nd.w = cw + 1.0
            nd.asc = max(0.0, ca - drop)
            nd.desc = max(fm.descent(), drop + cd)
        elif nd.kind in ("sqrt", "cbrt"):
            hook_w = base_px * (0.64 if nd.kind == "sqrt" else 0.78)
            pad_l = 3.0
            pad_r = 4.0
            cw, ca, cd = _layout_seq(nd.children, font, cx + hook_w + pad_l, y0)
            roof_pad = max(3.5, base_px * 0.14)
            nd.x, nd.y = cx, y0
            nd.w = hook_w + pad_l + cw + pad_r
            nd.asc = ca + roof_pad + 1.5
            nd.desc = max(cd, fm.descent())
            nd.extra = {
                "hook_w": hook_w,
                "roof_y": y0 - ca - roof_pad,
                "inner_end_x": cx + hook_w + pad_l + cw + pad_r,
            }
        elif nd.kind == "frac":
            ff = _scaled_font(font, FRAC_SCALE)
            ffm = QFontMetricsF(ff)
            # Fraction bar sits right at the math axis (~middle of lowercase x / `=` bar)
            axis_y = y0 - fm.ascent() * 0.34
            gap_above = max(4.0, base_px * 0.16)
            gap_below = max(4.5, base_px * 0.18)
            pad_x = max(5.0, base_px * 0.22)
            nw, na, nd_ = _layout_seq(nd.num, ff, 0.0, 0.0)
            dw, da, dd = _layout_seq(nd.den, ff, 0.0, 0.0)
            bar_w = max(nw, dw) + pad_x * 2.0
            num_x = cx + (bar_w - nw) / 2.0
            den_x = cx + (bar_w - dw) / 2.0
            num_base = axis_y - gap_above - nd_
            den_base = axis_y + gap_below + da
            # Re-layout cleanly at final coordinates
            _layout_seq(nd.num, ff, num_x, num_base)
            _layout_seq(nd.den, ff, den_x, den_base)
            nd.x, nd.y = cx, y0
            nd.w = bar_w + 4.0  # tiny breathing space beside neighbors
            nd.asc = max(fm.ascent(), y0 - (num_base - na) + 2.0)
            nd.desc = max(fm.descent(), (den_base + dd) - y0 + 2.0)
            nd.extra = {
                "bar_x0": cx + 2.0,
                "bar_x1": cx + 2.0 + bar_w,
                "bar_y": axis_y,
                "bar_w": bar_w,
                "ff": ff,
                "ffm": ffm,
            }
        cx += nd.w
        max_asc = max(max_asc, nd.asc)
        max_desc = max(max_desc, nd.desc)

    return max(0.0, cx - x0), max_asc, max_desc


@dataclass
class MathLineLayout:
    raw_text: str
    nodes: list[_Node]
    width: float
    ascent: float
    descent: float


def layout_math_line(text: str, font: QFont) -> MathLineLayout:
    s = str(text or "")
    if not s:
        fm = QFontMetricsF(font)
        return MathLineLayout("", [], 0.0, fm.ascent(), fm.descent())
    nodes = _parse_expr(s, 0)
    w, asc, desc = _layout_seq(nodes, font, 0.0, 0.0)
    return MathLineLayout(s, nodes, w, asc, desc)


# ── Painting ────────────────────────────────────────────────────────────────

def _draw_op_glyph(p: QPainter, nd: _Node, stroke_w: float) -> None:
    """Hand-draw `≠`, `≥`, `≤` so they never disappear in fonts like Ink Free."""
    cx = nd.x + nd.w * 0.5
    by = nd.y
    fm = QFontMetricsF(nd.font)
    mid_y = by - fm.ascent() * 0.36
    hw = max(4.5, nd.w * 0.32)
    old_pen = p.pen()
    pen = QPen(old_pen.color(), stroke_w, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    if nd.text == "≠":
        p.drawLine(QPointF(cx - hw, mid_y - 3.2), QPointF(cx + hw, mid_y - 3.2))
        p.drawLine(QPointF(cx - hw, mid_y + 3.2), QPointF(cx + hw, mid_y + 3.2))
        p.drawLine(QPointF(cx + hw * 0.58, mid_y - 7.8), QPointF(cx - hw * 0.58, mid_y + 7.6))
    elif nd.text == "≥":
        p.drawLine(QPointF(cx - hw, mid_y - 6.8), QPointF(cx + hw, mid_y - 1.6))
        p.drawLine(QPointF(cx + hw, mid_y - 1.6), QPointF(cx - hw, mid_y + 3.4))
        p.drawLine(QPointF(cx - hw, mid_y + 7.0), QPointF(cx + hw, mid_y + 7.0))
    elif nd.text == "≤":
        p.drawLine(QPointF(cx + hw, mid_y - 6.8), QPointF(cx - hw, mid_y - 1.6))
        p.drawLine(QPointF(cx - hw, mid_y - 1.6), QPointF(cx + hw, mid_y + 3.4))
        p.drawLine(QPointF(cx - hw, mid_y + 7.0), QPointF(cx + hw, mid_y + 7.0))
    p.setPen(old_pen)


def _draw_nodes(p: QPainter, nodes: list[_Node], ox: float, oy: float,
                reveal_px: float | None = None) -> float:
    """Paint `nodes` shifted by `(ox, oy)`; return nib y at `reveal_px`."""
    nib_y = oy - 8.0
    for nd in nodes:
        if nd.font is not None:
            p.setFont(nd.font)
        base_px = _font_px(nd.font) if nd.font is not None else 26.0
        stroke_w = max(1.5, base_px * 0.068)
        if nd.kind == "text":
            p.drawText(QPointF(ox + nd.x, oy + nd.y), nd.text)
            if reveal_px is not None and nd.x <= reveal_px <= nd.x + nd.w:
                fm = QFontMetricsF(nd.font)
                nib_y = oy + nd.y - fm.ascent() * 0.28
        elif nd.kind == "op":
            shifted = _Node("op", nd.raw_start, nd.raw_end, text=nd.text,
                            x=ox + nd.x, y=oy + nd.y, w=nd.w, font=nd.font)
            _draw_op_glyph(p, shifted, stroke_w)
            if reveal_px is not None and nd.x <= reveal_px <= nd.x + nd.w:
                nib_y = oy + nd.y - base_px * 0.32
        elif nd.kind in ("sup", "sub"):
            sub_y = _draw_nodes(p, nd.children, ox, oy, reveal_px=reveal_px)
            if reveal_px is not None and nd.x <= reveal_px <= nd.x + nd.w:
                nib_y = sub_y
        elif nd.kind in ("sqrt", "cbrt"):
            hook_w = float(nd.extra["hook_w"])
            roof_y = oy + float(nd.extra["roof_y"])
            end_x = ox + float(nd.extra["inner_end_x"])
            sx = ox + nd.x
            by = oy + nd.y
            fm = QFontMetricsF(nd.font)
            mid_y = by - fm.ascent() * 0.44
            bot_y = by + max(1.5, fm.descent() * 0.42)
            tick_x = sx + hook_w * 0.20
            valley_x = sx + hook_w * 0.50
            climb_x = sx + hook_w * 0.94

            old_pen = p.pen()
            rad_pen = QPen(old_pen.color(), stroke_w, Qt.PenStyle.SolidLine,
                           Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            p.setPen(rad_pen)
            rp = QPainterPath(QPointF(sx + 1.0, mid_y + 1.2))
            rp.lineTo(QPointF(tick_x, mid_y - 0.8))
            rp.lineTo(QPointF(valley_x, bot_y))
            rp.lineTo(QPointF(climb_x, roof_y))
            # Gently organic chalk overbar roof + tiny downturned end hook
            rp.quadTo(QPointF((climb_x + end_x) * 0.5, roof_y - 0.9), QPointF(end_x, roof_y + 0.4))
            rp.lineTo(QPointF(end_x, roof_y + max(3.0, base_px * 0.14)))
            p.drawPath(rp)
            if nd.kind == "cbrt":
                p.setFont(_scaled_font(nd.font, 0.44, min_px=9))
                p.drawText(QPointF(sx + hook_w * 0.06, mid_y - base_px * 0.09), "3")
            p.setPen(old_pen)
            inner_y = _draw_nodes(p, nd.children, ox, oy, reveal_px=reveal_px)
            if reveal_px is not None and nd.x <= reveal_px <= nd.x + nd.w:
                nib_y = inner_y
        elif nd.kind == "frac":
            bx0 = ox + float(nd.extra["bar_x0"])
            bx1 = ox + float(nd.extra["bar_x1"])
            bar_y = oy + float(nd.extra["bar_y"])
            old_pen = p.pen()
            bp = QPainterPath(QPointF(bx0, bar_y))
            bp.quadTo(QPointF((bx0 + bx1) * 0.5, bar_y + 0.7), QPointF(bx1, bar_y - 0.4))
            p.setPen(QPen(old_pen.color(), max(1.6, stroke_w * 0.96), Qt.PenStyle.SolidLine,
                          Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawPath(bp)
            p.setPen(old_pen)
            _draw_nodes(p, nd.num, ox, oy, reveal_px=reveal_px)
            _draw_nodes(p, nd.den, ox, oy, reveal_px=reveal_px)
            if reveal_px is not None and nd.x <= reveal_px <= nd.x + nd.w:
                nib_y = bar_y
    return nib_y


def draw_math_line(p: QPainter, x: float, baseline_y: float, layout: MathLineLayout,
                   base_font: QFont, reveal_px: float | None = None) -> tuple[float, float]:
    """Paint a pre-laid-out `MathLineLayout`; return ``(end_x, nib_y)``."""
    if not layout.nodes:
        return x, baseline_y
    p.setFont(base_font)
    nib_y = _draw_nodes(p, layout.nodes, x, baseline_y, reveal_px=reveal_px)
    p.setFont(base_font)
    return x + layout.width, nib_y


# ── Exact Bounding Box Lookup (for Laser Pointer!) ──────────────────────────

def _collect_rects(nodes: list[_Node], start_i: int, end_i: int, out: list[QRectF]) -> None:
    for nd in nodes:
        if nd.raw_end <= start_i or nd.raw_start >= end_i:
            continue
        if nd.kind in ("text", "op"):
            if start_i <= nd.raw_start and nd.raw_end <= end_i:
                out.append(QRectF(nd.x, nd.y - nd.asc, nd.w, nd.asc + nd.desc))
            else:
                fm = QFontMetricsF(nd.font)
                ls = max(0, start_i - nd.raw_start)
                le = min(len(nd.text), end_i - nd.raw_start)
                x0 = nd.x + fm.horizontalAdvance(nd.text[:ls])
                x1 = nd.x + fm.horizontalAdvance(nd.text[:le])
                out.append(QRectF(x0, nd.y - nd.asc, max(4.0, x1 - x0), nd.asc + nd.desc))
        elif nd.kind in ("sup", "sub", "sqrt", "cbrt"):
            if start_i <= nd.raw_start and nd.raw_end <= end_i:
                out.append(QRectF(nd.x, nd.y - nd.asc, nd.w, nd.asc + nd.desc))
            else:
                _collect_rects(nd.children, start_i, end_i, out)
        elif nd.kind == "frac":
            if start_i <= nd.raw_start and nd.raw_end <= end_i:
                out.append(QRectF(nd.x, nd.y - nd.asc, nd.w, nd.asc + nd.desc))
            else:
                _collect_rects(nd.num, start_i, end_i, out)
                _collect_rects(nd.den, start_i, end_i, out)


def find_substring_rect(layout: MathLineLayout, start_i: int, end_i: int) -> QRectF | None:
    """Return exact bounding box relative to `(0, baseline)` for raw slice `[start_i, end_i)`."""
    if not layout.nodes or end_i <= start_i:
        return None
    rects: list[QRectF] = []
    _collect_rects(layout.nodes, max(0, start_i), min(len(layout.raw_text), end_i), rects)
    if not rects:
        return None
    union = rects[0]
    for r in rects[1:]:
        union = union.united(r)
    return union


# ── Atomic Wrap Tokenizer (Never Splits Fractions or Radicals!) ─────────────

def split_math_wrap_tokens(text: str) -> list[str]:
    """Split a paragraph into space-separated tokens without breaking `(...) / den` or `sqrt(...)`."""
    s = str(text or "").strip()
    if not s:
        return []
    tokens: list[str] = []
    cur: list[str] = []
    depth_p = depth_b = depth_c = 0
    i = 0
    n = len(s)
    while i < n:
        c = s[i]
        if c == "(":
            depth_p += 1
            cur.append(c)
        elif c == ")" and depth_p > 0:
            depth_p -= 1
            cur.append(c)
        elif c == "[":
            depth_b += 1
            cur.append(c)
        elif c == "]" and depth_b > 0:
            depth_b -= 1
            cur.append(c)
        elif c == "{":
            depth_c += 1
            cur.append(c)
        elif c == "}" and depth_c > 0:
            depth_c -= 1
            cur.append(c)
        elif c == " " and depth_p == 0 and depth_b == 0 and depth_c == 0:
            # Keep ` / ` glued between a numerator and denominator!
            rest = s[i:].lstrip(" ")
            prev = "".join(cur).rstrip()
            if rest.startswith("/") or prev.endswith("/"):
                cur.append(c)
            else:
                tok = "".join(cur).strip()
                if tok:
                    tokens.append(tok)
                cur = []
        else:
            cur.append(c)
        i += 1
    tok = "".join(cur).strip()
    if tok:
        tokens.append(tok)
    return tokens
