"""gui/study_pack_pdf.py — Magazine-grade Branded Veridic 1.0 Study Pack PDF Composer.

Wraps the exact taught Smart Blackboard pages (preserving every handwritten
stacked fraction, radical roof, exponent, subscript, diagram, and HW tag) into
a cohesive landscape A4 classroom handout:
  1. Editorial Cover Page (`Veridic Sans` + Devanagari/Gujarati, lesson metadata,
     homework count, School Hub next-topic preview, and page index).
  2. Framed Handwritten Board Pages with sleek running header & footer chrome.
  3. Homework & Quick Recap Page (auto-cropped exact handwritten HW boxes on the
     left + textbook-math key formula vault & School Hub next-class preview on
     the right).

Zero hardcoded hex literals: uses `gui.theme.C` tokens and `gui.style.px_font`.
"""
from __future__ import annotations

import math
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QLinearGradient,
    QPageLayout,
    QPageSize,
    QPainter,
    QPainterPath,
    QPdfWriter,
    QPen,
)

from gui.math_text import draw_math_line, layout_math_line
from gui.style import px_font
from gui.theme import C, qcol


def _lookup_hub_context(grade: str, subject: str, title: str) -> tuple[str, str]:
    """Pull (teacher_name, next_topic) safely from School Hub when available."""
    try:
        from core import school_hub
        if not subject:
            return "", ""
        sec = None
        m = re.search(r"\b(\d{1,2}\s*[- ]?\s*[A-Za-z])\b", f"{grade} {title}")
        if m:
            sec = school_hub.get_section(m.group(1))
        latest = school_hub.get_latest_progress(sec["section_id"], subject) if sec else None
        teacher = str(latest.get("teacher_name") or "") if latest else ""
        nxt = str(latest.get("next_topic") or "") if latest else ""
        if not nxt and sec:
            nxt = school_hub.suggest_next_topic(
                sec["section_id"], subject,
                current_topic=str(latest.get("last_topic") or "") if latest else title,
            )
        if not teacher and sec:
            for sl in school_hub.list_slots(section_id=sec["section_id"]):
                if sl["subject"].lower() == subject.lower() and sl.get("teacher_name"):
                    teacher = sl["teacher_name"]
                    break
        return teacher, nxt
    except Exception:
        return "", ""


def _collect_hw_items(pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for p_idx, pg in enumerate(pages, start=1):
        for hw in (pg.get("hw_regions") or pg.get("hw_tags") or []):
            if all(k in hw for k in ("x", "y", "w", "h")):
                r = QRectF(float(hw["x"]), float(hw["y"]), float(hw["w"]), float(hw["h"]))
            else:
                raw_r = hw.get("rect")
                if not (isinstance(raw_r, (list, tuple)) and len(raw_r) == 4):
                    continue
                r = QRectF(float(raw_r[0]), float(raw_r[1]), float(raw_r[2]), float(raw_r[3]))
            if r.width() > 4.0 and r.height() > 4.0:
                items.append({
                    "page_num": p_idx,
                    "page": pg,
                    "rect": r,
                    "label": str(hw.get("label") or "HW"),
                })
    return items


def _collect_key_formulas(pages: list[dict[str, Any]], limit: int = 5) -> list[str]:
    seen: set[str] = set()
    scored: list[tuple[int, str]] = []
    for pg in pages:
        for it in (pg.get("texts") or []):
            for raw_ln in str(it.get("text") or "").splitlines():
                s = raw_ln.strip()
                if not s or len(s) < 4 or len(s) > 78:
                    continue
                low = s.lower()
                if low in seen or low.startswith(("challenge:", "spot the bug", "answer claimed", "coefficients:")):
                    continue
                score = 0
                if "=" in s:
                    score += 3
                if "sqrt" in low or "\\frac" in low:
                    score += 3
                if "^" in s or "_" in s:
                    score += 2
                if "/" in s and "m/s" not in low and "km/h" not in low:
                    score += 1
                if score >= 2:
                    seen.add(low)
                    scored.append((score, s))
    scored.sort(key=lambda x: (-x[0], len(x[1])))
    return [line for _, line in scored[:limit]]


def _collect_recap_questions(title: str, subject: str, limit: int = 3) -> list[str]:
    try:
        from core.exit_quiz import latest_quiz_digest
        d = latest_quiz_digest() or {}
        dt = str(d.get("topic") or "").lower()
        t_low = f"{title} {subject}".lower()
        if dt and any(w in t_low for w in dt.split() if len(w) > 3):
            out = []
            for q in (d.get("questions") or [])[:limit]:
                stem = str(q.get("question") or "").strip()
                if stem:
                    out.append(stem)
            return out
    except Exception:
        pass
    return []


def _draw_running_chrome(
    p: QPainter,
    pw: float,
    ph: float,
    *,
    title: str,
    meta_right: str,
    footer_left: str,
    page_num: int,
    total_pages: int,
    is_light: bool,
) -> tuple[float, float]:
    """Paint clean top header & bottom footer; return ``(top_y, bottom_y)`` usable band."""
    pad_x = pw * 0.055
    top_h = ph * 0.058
    bot_h = ph * 0.048
    fs = max(12, int(round(ph * 0.0155)))
    border_c = qcol(C.BORDER)
    border_c.setAlphaF(0.65)
    pri = qcol(C.PRI)
    dim = qcol(C.TEXT_MED if not is_light else C.TEXT_DIM)
    txt = qcol(C.TEXT)

    # Top bar
    p.setFont(px_font(fs, QFont.Weight.Bold))
    p.setPen(QPen(pri))
    p.drawText(QRectF(pad_x, top_h * 0.22, pw * 0.14, top_h * 0.65),
               Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "VERIDIC 1.0")
    p.setFont(px_font(fs, QFont.Weight.Medium))
    p.setPen(QPen(txt))
    p.drawText(QRectF(pad_x + pw * 0.11, top_h * 0.22, pw * 0.44, top_h * 0.65),
               Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, title)
    p.setFont(px_font(max(11, fs - 1), QFont.Weight.Normal))
    p.setPen(QPen(dim))
    p.drawText(QRectF(pw * 0.52, top_h * 0.22, pw * 0.48 - pad_x, top_h * 0.65),
               Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, meta_right)
    p.setPen(QPen(border_c, 1.4))
    p.drawLine(QPointF(pad_x, top_h), QPointF(pw - pad_x, top_h))

    # Bottom bar
    by = ph - bot_h
    p.drawLine(QPointF(pad_x, by), QPointF(pw - pad_x, by))
    p.setFont(px_font(max(11, fs - 1), QFont.Weight.Normal))
    p.setPen(QPen(dim))
    p.drawText(QRectF(pad_x, by + 6.0, pw * 0.65, bot_h - 12.0),
               Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, footer_left)
    p.setFont(px_font(max(11, fs - 1), QFont.Weight.Bold))
    p.setPen(QPen(txt))
    p.drawText(QRectF(pw - pad_x - 260.0, by + 6.0, 260.0, bot_h - 12.0),
               Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
               f"Page {page_num} of {total_pages}")
    return top_h + ph * 0.022, by - ph * 0.018


def _draw_cover_page(
    p: QPainter,
    pw: float,
    ph: float,
    *,
    title: str,
    subject: str,
    grade: str,
    teacher: str,
    date_label: str,
    next_topic: str,
    page_titles: list[str],
    hw_count: int,
    formula_count: int,
    total_pages: int,
    board_bg: QColor,
    is_light: bool,
) -> None:
    # Base editorial backdrop
    base_bg = QColor(board_bg)
    if not is_light:
        base_bg = qcol(C.BG)
    p.fillRect(QRectF(0.0, 0.0, pw, ph), base_bg)

    pri = qcol(C.PRI)
    grn = qcol(C.GREEN)
    amb = qcol(C.AMB)
    card_bg = qcol(C.PANEL2)
    border_c = qcol(C.BORDER)
    txt = qcol(C.TEXT)
    med = qcol(C.TEXT_MED)

    # Top signature accent bar (PRI -> GREEN)
    grad = QLinearGradient(0.0, 0.0, pw, 0.0)
    grad.setColorAt(0.0, pri)
    grad.setColorAt(0.55, qcol(C.ACC))
    grad.setColorAt(1.0, grn)
    p.fillRect(QRectF(0.0, 0.0, pw, 12.0), grad)

    # Soft subtle corner geometric ring motif
    p.save()
    ring_c = QColor(pri)
    ring_c.setAlphaF(0.08)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(ring_c, 2.0))
    p.drawEllipse(QPointF(pw - 130.0, 120.0), 210.0, 210.0)
    p.drawEllipse(QPointF(pw - 130.0, 120.0), 300.0, 300.0)
    p.restore()

    pad_x = pw * 0.055
    left_w = pw * 0.555 - pad_x
    sc = min(pw / 1400.0, ph / 860.0)

    # Eyebrow pill
    pill = QRectF(pad_x, ph * 0.095, 390.0 * sc, 44.0 * sc)
    pill_bg = QColor(pri)
    pill_bg.setAlphaF(0.16)
    p.setBrush(pill_bg)
    p.setPen(QPen(pri, 1.5))
    p.drawRoundedRect(pill, 22.0 * sc, 22.0 * sc)
    p.setFont(px_font(int(round(13 * sc)), QFont.Weight.Bold))
    p.setPen(QPen(pri))
    p.drawText(pill, Qt.AlignmentFlag.AlignCenter, "VERIDIC 1.0  ·  CLASSROOM STUDY PACK")

    # Hero title (word-wrapped cleanly inside left column)
    title_font = px_font(int(round(56 * sc)), QFont.Weight.Bold)
    p.setFont(title_font)
    p.setPen(QPen(txt))
    title_rect = QRectF(pad_x, ph * 0.175, left_w, ph * 0.25)
    p.drawText(title_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap, title)

    # Gradient rule under title
    p.fillRect(QRectF(pad_x, ph * 0.405, 250.0 * sc, 7.0 * sc), grad)

    # Subtitle note
    p.setFont(px_font(int(round(18 * sc)), QFont.Weight.Normal))
    p.setPen(QPen(med))
    p.drawText(
        QRectF(pad_x, ph * 0.44, left_w, ph * 0.11),
        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
        "Exact handwritten board notes from today's live lesson — formatted for fast revision at home.",
    )

    # Metadata 2x2 tiles
    meta_tiles = [
        ("CLASS / SECTION", grade or "General"),
        ("SUBJECT", subject or "Classroom Notes"),
        ("TEACHER", teacher or "Veridic Co-Teacher"),
        ("DATE", date_label),
    ]
    tw = (left_w - 22.0 * sc) / 2.0
    th = 96.0 * sc
    my0 = ph * 0.605
    for idx, (k, v) in enumerate(meta_tiles):
        col_i = idx % 2
        row_i = idx // 2
        tr = QRectF(pad_x + col_i * (tw + 22.0 * sc), my0 + row_i * (th + 20.0 * sc), tw, th)
        p.setBrush(card_bg)
        p.setPen(QPen(border_c, 1.4))
        p.drawRoundedRect(tr, 16.0 * sc, 16.0 * sc)
        p.setFont(px_font(int(round(11 * sc)), QFont.Weight.Bold))
        p.setPen(QPen(med))
        p.drawText(QRectF(tr.x() + 22.0 * sc, tr.y() + 16.0 * sc, tr.width() - 38.0 * sc, 22.0 * sc),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, k)
        p.setFont(px_font(int(round(20 * sc)), QFont.Weight.Bold))
        p.setPen(QPen(txt))
        p.drawText(QRectF(tr.x() + 22.0 * sc, tr.y() + 42.0 * sc, tr.width() - 38.0 * sc, 38.0 * sc),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, v)

    # Right column: "Inside This Pack" card
    rx = pw * 0.595
    rw = pw - rx - pad_x
    card_top = ph * 0.095
    card_h = ph * 0.785
    card = QRectF(rx, card_top, rw, card_h)
    p.setBrush(card_bg)
    p.setPen(QPen(border_c, 1.5))
    p.drawRoundedRect(card, 26.0 * sc, 26.0 * sc)

    p.setFont(px_font(int(round(13 * sc)), QFont.Weight.Bold))
    p.setPen(QPen(pri))
    p.drawText(QRectF(rx + 34.0 * sc, card_top + 30.0 * sc, rw - 68.0 * sc, 26.0 * sc),
               Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "INSIDE THIS STUDY PACK")

    # 3 big stat pills
    stats = [
        (str(len(page_titles)), "Board Pages", pri),
        (str(hw_count), "HW Tagged", amb),
        (str(formula_count), "Key Formulas", grn),
    ]
    sw = (rw - 92.0 * sc) / 3.0
    for i, (num, lbl, col) in enumerate(stats):
        sr = QRectF(rx + 34.0 * sc + i * (sw + 12.0 * sc), card_top + 74.0 * sc, sw, 114.0 * sc)
        sbg = QColor(col)
        sbg.setAlphaF(0.11)
        p.setBrush(sbg)
        p.setPen(QPen(col, 1.3))
        p.drawRoundedRect(sr, 16.0 * sc, 16.0 * sc)
        p.setFont(px_font(int(round(36 * sc)), QFont.Weight.Bold))
        p.setPen(QPen(col))
        p.drawText(QRectF(sr.x(), sr.y() + 14.0 * sc, sr.width(), 54.0 * sc), Qt.AlignmentFlag.AlignCenter, num)
        p.setFont(px_font(int(round(13 * sc)), QFont.Weight.Medium))
        p.setPen(QPen(txt))
        p.drawText(QRectF(sr.x() + 6.0, sr.y() + 70.0 * sc, sr.width() - 12.0, 26.0 * sc), Qt.AlignmentFlag.AlignCenter, lbl)

    # Lesson Pages Index
    p.setFont(px_font(int(round(12 * sc)), QFont.Weight.Bold))
    p.setPen(QPen(med))
    p.drawText(QRectF(rx + 34.0 * sc, card_top + 224.0 * sc, rw - 68.0 * sc, 24.0 * sc),
               Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "LESSON OUTLINE")
    yy = card_top + 260.0 * sc
    for idx, pt in enumerate(page_titles[:6], start=1):
        p.setFont(px_font(int(round(14 * sc)), QFont.Weight.Bold))
        p.setPen(QPen(pri))
        p.drawText(QRectF(rx + 34.0 * sc, yy, 42.0 * sc, 34.0 * sc), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, f"{idx:02d}")
        p.setFont(px_font(int(round(16 * sc)), QFont.Weight.Medium))
        p.setPen(QPen(txt))
        p.drawText(QRectF(rx + 78.0 * sc, yy, rw - 112.0 * sc, 34.0 * sc), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   pt[:42] + ("…" if len(pt) > 42 else ""))
        yy += 42.0 * sc
    if len(page_titles) > 6:
        p.setFont(px_font(int(round(13 * sc)), QFont.Weight.Normal))
        p.setPen(QPen(med))
        p.drawText(QRectF(rx + 78.0 * sc, yy, rw - 112.0 * sc, 28.0 * sc), Qt.AlignmentFlag.AlignLeft, f"+ {len(page_titles) - 6} more page(s)")

    # Up Next callout inside right card
    if next_topic:
        nr = QRectF(rx + 34.0 * sc, card.bottom() - 122.0 * sc, rw - 68.0 * sc, 92.0 * sc)
        nbg = QColor(grn)
        nbg.setAlphaF(0.11)
        p.setBrush(nbg)
        p.setPen(QPen(grn, 1.5))
        p.drawRoundedRect(nr, 16.0 * sc, 16.0 * sc)
        p.setFont(px_font(int(round(11 * sc)), QFont.Weight.Bold))
        p.setPen(QPen(grn))
        p.drawText(QRectF(nr.x() + 20.0 * sc, nr.y() + 14.0 * sc, nr.width() - 40.0 * sc, 22.0 * sc),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "UP NEXT IN CLASS")
        p.setFont(px_font(int(round(18 * sc)), QFont.Weight.Bold))
        p.setPen(QPen(txt))
        p.drawText(QRectF(nr.x() + 20.0 * sc, nr.y() + 38.0 * sc, nr.width() - 40.0 * sc, 42.0 * sc),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, next_topic)

    # Bottom cover footer
    p.setPen(QPen(border_c, 1.3))
    p.drawLine(QPointF(pad_x, ph - ph * 0.068), QPointF(pw - pad_x, ph - ph * 0.068))
    p.setFont(px_font(int(round(13 * sc)), QFont.Weight.Normal))
    p.setPen(QPen(med))
    p.drawText(QRectF(pad_x, ph - ph * 0.056, pw * 0.72, ph * 0.036),
               Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
               "Veridic 1.0  ·  Super Intelligence for Education  ·  Exact Classroom Notes")
    p.setFont(px_font(int(round(13 * sc)), QFont.Weight.Bold))
    p.setPen(QPen(txt))
    p.drawText(QRectF(pw - pad_x - 240.0, ph - ph * 0.056, 240.0, ph * 0.036),
               Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
               f"Page 1 of {total_pages}")


def _draw_recap_page(
    p: QPainter,
    pw: float,
    ph: float,
    canvas: Any,
    *,
    title: str,
    meta_right: str,
    hw_items: list[dict[str, Any]],
    formulas: list[str],
    recap_qs: list[str],
    next_topic: str,
    page_num: int,
    total_pages: int,
    is_light: bool,
) -> None:
    p.fillRect(QRectF(0.0, 0.0, pw, ph), qcol(C.BG if not is_light else C.PANEL))
    top_y, bot_y = _draw_running_chrome(
        p, pw, ph,
        title=f"{title} — Homework & Recap",
        meta_right=meta_right,
        footer_left="Veridic 1.0 Study Pack  ·  Keep this page handy for revision",
        page_num=page_num,
        total_pages=total_pages,
        is_light=is_light,
    )
    pad_x = pw * 0.055
    gap = 34.0
    col_w = (pw - pad_x * 2.0 - gap) / 2.0
    col_h = bot_y - top_y
    sc = min(pw / 1400.0, ph / 860.0)
    amb = qcol(C.AMB)
    grn = qcol(C.GREEN)
    pri = qcol(C.PRI)
    card_bg = qcol(C.PANEL2)
    border_c = qcol(C.BORDER)
    txt = qcol(C.TEXT)
    med = qcol(C.TEXT_MED)

    # Left Card: Homework To Complete
    lc = QRectF(pad_x, top_y, col_w, col_h)
    p.setBrush(card_bg)
    p.setPen(QPen(amb, 1.6))
    p.drawRoundedRect(lc, 22.0 * sc, 22.0 * sc)
    p.setFont(px_font(int(round(13 * sc)), QFont.Weight.Bold))
    p.setPen(QPen(amb))
    p.drawText(QRectF(lc.x() + 28.0 * sc, lc.y() + 26.0 * sc, lc.width() - 56.0 * sc, 28.0 * sc),
               Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
               f"HOMEWORK TO COMPLETE  ({len(hw_items)} TAGGED)")

    if hw_items:
        slot_y = lc.y() + 68.0 * sc
        shown = hw_items[:3]
        slot_h = min(280.0 * sc, (lc.height() - 96.0 * sc - 20.0 * sc * (len(shown) - 1)) / max(1, len(shown)))
        for idx, hw in enumerate(shown, start=1):
            box = QRectF(lc.x() + 26.0 * sc, slot_y, lc.width() - 52.0 * sc, slot_h)
            p.setPen(QPen(amb, 1.5, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(box, 14.0 * sc, 14.0 * sc)
            bp = QRectF(box.x() + 14.0, box.y() + 12.0, 162.0 * sc, 28.0 * sc)
            p.setBrush(amb)
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(bp, 14.0 * sc, 14.0 * sc)
            p.setFont(px_font(int(round(11 * sc)), QFont.Weight.Bold))
            p.setPen(QPen(qcol(C.BG)))
            p.drawText(bp, Qt.AlignmentFlag.AlignCenter, f"{hw['label']} #{idx} · p.{hw['page_num']}")
            inner = box.adjusted(10.0, 48.0 * sc, -10.0, -10.0)
            p.save()
            clip = QPainterPath()
            clip.addRoundedRect(inner, 10.0 * sc, 10.0 * sc)
            p.setClipPath(clip)
            wr = hw["rect"].adjusted(-22.0, -28.0, 22.0, 20.0)
            sc_box = min(inner.width() / max(1.0, wr.width()), inner.height() / max(1.0, wr.height()))
            dw, dh = wr.width() * sc_box, wr.height() * sc_box
            dst = QRectF(inner.center().x() - dw / 2.0, inner.center().y() - dh / 2.0, dw, dh)
            canvas.render_page_to(p, hw["page"], dst, world_rect=wr)
            p.restore()
            slot_y += slot_h + 20.0 * sc
    else:
        p.setFont(px_font(int(round(17 * sc)), QFont.Weight.Normal))
        p.setPen(QPen(med))
        p.drawText(
            QRectF(lc.x() + 30.0 * sc, lc.y() + 80.0 * sc, lc.width() - 60.0 * sc, 180.0 * sc),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
            "No homework boxes were tagged on the board during this lecture.\n\n"
            "Revise the worked examples on the board pages above and attempt any textbook questions assigned verbally.",
        )

    # Right Card: Key Formulas & Quick Recap
    rc = QRectF(pad_x + col_w + gap, top_y, col_w, col_h)
    p.setBrush(card_bg)
    p.setPen(QPen(border_c, 1.5))
    p.drawRoundedRect(rc, 22.0 * sc, 22.0 * sc)
    p.setFont(px_font(int(round(13 * sc)), QFont.Weight.Bold))
    p.setPen(QPen(grn))
    p.drawText(QRectF(rc.x() + 28.0 * sc, rc.y() + 26.0 * sc, rc.width() - 56.0 * sc, 28.0 * sc),
               Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "KEY FORMULAS & TAKEAWAYS")

    fy = rc.y() + 72.0 * sc
    math_font = px_font(int(round(24 * sc)), QFont.Weight.Medium)
    if formulas:
        for line in formulas[:5]:
            lay = layout_math_line(line, math_font)
            row_h = max(58.0 * sc, lay.ascent + lay.descent + 30.0 * sc)
            if fy + row_h > rc.bottom() - (220.0 * sc if recap_qs or next_topic else 32.0 * sc):
                break
            fbox = QRectF(rc.x() + 26.0 * sc, fy, rc.width() - 52.0 * sc, row_h)
            p.setBrush(qcol(C.CARD_BG))
            p.setPen(QPen(border_c, 1.2))
            p.drawRoundedRect(fbox, 14.0 * sc, 14.0 * sc)
            p.save()
            clip = QPainterPath()
            clip.addRoundedRect(fbox.adjusted(10.0, 2.0, -10.0, -2.0), 12.0 * sc, 12.0 * sc)
            p.setClipPath(clip)
            p.setPen(QPen(txt))
            draw_x = fbox.x() + 22.0 * sc
            draw_scale = min(1.0, (fbox.width() - 44.0 * sc) / max(1.0, lay.width))
            if draw_scale < 0.99:
                p.translate(draw_x, fbox.center().y())
                p.scale(draw_scale, draw_scale)
                base_y = (lay.ascent - lay.descent) / 2.0
                draw_math_line(p, 0.0, base_y, lay, math_font)
            else:
                base_y = fbox.center().y() + (lay.ascent - lay.descent) / 2.0
                draw_math_line(p, draw_x, base_y, lay, math_font)
            p.restore()
            fy += row_h + 14.0 * sc
    else:
        p.setFont(px_font(int(round(16 * sc)), QFont.Weight.Normal))
        p.setPen(QPen(med))
        p.drawText(QRectF(rc.x() + 28.0 * sc, fy, rc.width() - 56.0 * sc, 60.0 * sc),
                   Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap,
                   "Review the complete board pages above for definitions and worked steps.")
        fy += 68.0 * sc

    # Quick Recap questions (from latest matching Exit Quiz)
    if recap_qs and fy + 110.0 * sc < rc.bottom() - 96.0 * sc:
        fy += 14.0 * sc
        p.setFont(px_font(int(round(12 * sc)), QFont.Weight.Bold))
        p.setPen(QPen(pri))
        p.drawText(QRectF(rc.x() + 28.0 * sc, fy, rc.width() - 56.0 * sc, 24.0 * sc), Qt.AlignmentFlag.AlignLeft, "QUICK SELF-CHECK")
        fy += 32.0 * sc
        for i, q_txt in enumerate(recap_qs[:3], start=1):
            p.setFont(px_font(int(round(14 * sc)), QFont.Weight.Normal))
            p.setPen(QPen(txt))
            p.drawText(QRectF(rc.x() + 28.0 * sc, fy, rc.width() - 56.0 * sc, 46.0 * sc),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
                       f"{i}. {q_txt}")
            fy += 50.0 * sc

    # Bottom UP NEXT badge
    if next_topic:
        nr = QRectF(rc.x() + 26.0 * sc, rc.bottom() - 106.0 * sc, rc.width() - 52.0 * sc, 76.0 * sc)
        nbg = QColor(grn)
        nbg.setAlphaF(0.11)
        p.setBrush(nbg)
        p.setPen(QPen(grn, 1.4))
        p.drawRoundedRect(nr, 14.0 * sc, 14.0 * sc)
        p.setFont(px_font(int(round(11 * sc)), QFont.Weight.Bold))
        p.setPen(QPen(grn))
        p.drawText(QRectF(nr.x() + 18.0 * sc, nr.y() + 12.0 * sc, nr.width() - 36.0 * sc, 20.0 * sc),
                   Qt.AlignmentFlag.AlignLeft, "NEXT CLASS PREVIEW")
        p.setFont(px_font(int(round(17 * sc)), QFont.Weight.Bold))
        p.setPen(QPen(txt))
        p.drawText(QRectF(nr.x() + 18.0 * sc, nr.y() + 34.0 * sc, nr.width() - 36.0 * sc, 30.0 * sc),
                   Qt.AlignmentFlag.AlignLeft, next_topic)


def export_study_pack_pdf(
    canvas: Any,
    pdf_path: Path,
    *,
    title: str = "Classroom Lesson",
    subject: str = "",
    grade: str = "",
    teacher: str = "",
    next_topic: str = "",
    include_detours: bool = False,
) -> bool:
    """Export a branded Veridic 1.0 Study Pack PDF (Cover + Board Pages + Homework/Recap)."""
    from gui.blackboard import _bg_colors

    pages_to_export = [
        pg for pg in canvas.pages
        if include_detours or not pg.get("is_detour", False)
    ]
    if not pages_to_export:
        pages_to_export = list(canvas.pages)
    if not pages_to_export:
        return False

    clean_title = str(title or "Classroom Lesson").strip() or "Classroom Lesson"
    clean_subj = str(subject or "").strip()
    clean_grade = str(grade or "").strip()
    hub_teacher, hub_next = _lookup_hub_context(clean_grade, clean_subj, clean_title)
    use_teacher = str(teacher or hub_teacher or "").strip()
    use_next = str(next_topic or hub_next or "").strip()
    date_label = datetime.now().strftime("%d %b %Y")
    meta_right = "  ·  ".join(x for x in (clean_grade, clean_subj, date_label) if x)

    hw_items = _collect_hw_items(pages_to_export)
    formulas = _collect_key_formulas(pages_to_export, limit=5)
    recap_qs = _collect_recap_questions(clean_title, clean_subj, limit=3)
    include_recap = bool(hw_items or formulas or recap_qs or use_next)

    page_titles = [
        str(pg.get("title") or f"Board Page {i}").strip()
        for i, pg in enumerate(pages_to_export, start=1)
    ]
    total_pages = 1 + len(pages_to_export) + (1 if include_recap else 0)

    pdf_path = Path(pdf_path)
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    writer = QPdfWriter(str(pdf_path))
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    writer.setPageOrientation(QPageLayout.Orientation.Landscape)
    writer.setResolution(150)
    p = QPainter(writer)
    if not p.isActive():
        return False
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pw, ph = float(writer.width()), float(writer.height())
    bg_c, _ln, is_light = _bg_colors(canvas.bg_mode, canvas.custom_bg_rgb)

    # 1) Cover Page
    _draw_cover_page(
        p, pw, ph,
        title=clean_title,
        subject=clean_subj,
        grade=clean_grade,
        teacher=use_teacher,
        date_label=date_label,
        next_topic=use_next,
        page_titles=page_titles,
        hw_count=len(hw_items),
        formula_count=len(formulas),
        total_pages=total_pages,
        board_bg=bg_c,
        is_light=is_light,
    )

    # 2) Framed Handwritten Board Pages
    for i, pg in enumerate(pages_to_export, start=1):
        writer.newPage()
        p.fillRect(QRectF(0.0, 0.0, pw, ph), qcol(C.BG if not is_light else C.PANEL))
        top_y, bot_y = _draw_running_chrome(
            p, pw, ph,
            title=clean_title,
            meta_right=meta_right,
            footer_left=f"Exact notes taught in class  ·  {page_titles[i - 1]}",
            page_num=1 + i,
            total_pages=total_pages,
            is_light=is_light,
        )
        frame = QRectF(pw * 0.055, top_y, pw * 0.89, bot_y - top_y)
        p.save()
        clip = QPainterPath()
        clip.addRoundedRect(frame, 18.0, 18.0)
        p.setClipPath(clip)
        p.fillRect(frame, bg_c)
        bounds = canvas.page_content_bounds(pg, pad=64.0)
        sc = min(frame.width() / max(1.0, bounds.width()), frame.height() / max(1.0, bounds.height()))
        dw, dh = bounds.width() * sc, bounds.height() * sc
        canvas.render_page_to(
            p, pg,
            QRectF(frame.center().x() - dw / 2.0, frame.center().y() - dh / 2.0, dw, dh),
            world_rect=bounds,
        )
        p.restore()
        border_c = qcol(C.BORDER)
        border_c.setAlphaF(0.75)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(border_c, 1.3))
        p.drawRoundedRect(frame, 18.0, 18.0)

    # 3) Homework & Quick Recap Page
    if include_recap:
        writer.newPage()
        _draw_recap_page(
            p, pw, ph, canvas,
            title=clean_title,
            meta_right=meta_right,
            hw_items=hw_items,
            formulas=formulas,
            recap_qs=recap_qs,
            next_topic=use_next,
            page_num=total_pages,
            total_pages=total_pages,
            is_light=is_light,
        )

    p.end()
    return pdf_path.is_file() and pdf_path.stat().st_size > 0
