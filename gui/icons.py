"""gui/icons.py — Consistent outline icon library rendered locally via QPainter.

All icons follow a 1.6 px stroke weight with rounded caps/joins and work cleanly
at 14–24 px across every DPI scale with zero network or font-glyph dependencies.
"""
from __future__ import annotations

import math

from PyQt6.QtCore import QLineF, QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen, QPolygonF


def paint_icon(p: QPainter, kind: str, r: QRectF, col: QColor, stroke: float = 1.6) -> None:
    """Draw a named outline icon centered in `r` using colour `col`."""
    cx, cy = r.center().x(), r.center().y()
    s = min(r.width(), r.height()) / 2.0
    if s <= 0.5:
        return
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pen = QPen(col, stroke)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    if kind == "brand":
        # Minimal JARVIS emblem: quiet open arc + precision core node.
        p.drawArc(QRectF(cx - s * 0.78, cy - s * 0.78, s * 1.56, s * 1.56), 35 * 16, 290 * 16)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(col))
        p.drawEllipse(QPointF(cx, cy), s * 0.24, s * 0.24)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(col, max(1.1, stroke * 0.8), Qt.PenStyle.SolidLine,
                      Qt.PenCapStyle.RoundCap))
        p.drawArc(QRectF(cx - s * 0.48, cy - s * 0.48, s * 0.96, s * 0.96), -140 * 16, 100 * 16)
    elif kind == "sidebar":
        # Panel-left collapse/expand icon (macOS / ChatGPT Desktop style).
        p.drawRoundedRect(QRectF(cx - s * 0.82, cy - s * 0.68, s * 1.64, s * 1.36),
                          s * 0.22, s * 0.22)
        p.drawLine(QLineF(cx - s * 0.26, cy - s * 0.68, cx - s * 0.26, cy + s * 0.68))
    elif kind == "gear":
        pts = []
        for i in range(32):
            a = math.radians(i * 11.25 - 11.25)
            rad = s * (0.86 if (i % 4) in (1, 2) else 0.62)
            pts.append(QPointF(cx + math.cos(a) * rad, cy + math.sin(a) * rad))
        p.drawPolygon(QPolygonF(pts))
        p.drawEllipse(QPointF(cx, cy), s * 0.25, s * 0.25)
    elif kind == "sliders":
        for i, k in enumerate((0.28, 0.72, 0.45)):
            y = cy - s * 0.54 + i * s * 0.54
            p.drawLine(QLineF(cx - s * 0.78, y, cx + s * 0.78, y))
            p.setBrush(QBrush(col))
            p.drawEllipse(QPointF(cx - s * 0.78 + k * s * 1.56, y), max(1.8, s * 0.2), max(1.8, s * 0.2))
            p.setBrush(Qt.BrushStyle.NoBrush)
    elif kind == "expand":
        a, b = s * 0.72, s * 0.34
        for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            x, y = cx + sx * a, cy + sy * a
            p.drawLine(QLineF(x, y, x - sx * b, y))
            p.drawLine(QLineF(x, y, x, y - sy * b))
    elif kind == "shrink":
        a, b = s * 0.32, s * 0.42
        for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            x, y = cx + sx * a, cy + sy * a
            p.drawLine(QLineF(x, y, x + sx * b, y))
            p.drawLine(QLineF(x, y, x, y + sy * b))
    elif kind == "pip":
        # Floating mini-window icon (rounded frame + bottom-right pill).
        p.drawRoundedRect(QRectF(cx - s * 0.82, cy - s * 0.66, s * 1.64, s * 1.32),
                          s * 0.22, s * 0.22)
        p.setBrush(QBrush(col))
        p.drawRoundedRect(QRectF(cx + s * 0.04, cy + s * 0.02, s * 0.56, s * 0.42),
                          s * 0.12, s * 0.12)
    elif kind == "pin":
        # Minimal push-pin for always-on-top toggle.
        p.drawLine(QLineF(cx - s * 0.42, cy - s * 0.7, cx + s * 0.42, cy - s * 0.7))
        p.drawLine(QLineF(cx - s * 0.28, cy - s * 0.7, cx - s * 0.36, cy - s * 0.02))
        p.drawLine(QLineF(cx + s * 0.28, cy - s * 0.7, cx + s * 0.36, cy - s * 0.02))
        p.drawLine(QLineF(cx - s * 0.58, cy - s * 0.02, cx + s * 0.58, cy - s * 0.02))
        p.drawLine(QLineF(cx, cy - s * 0.02, cx, cy + s * 0.78))
    elif kind in ("mic", "mic_off"):
        path = QPainterPath()
        path.addRoundedRect(QRectF(cx - s * 0.27, cy - s * 0.82, s * 0.54, s * 0.98),
                            s * 0.27, s * 0.27)
        p.drawPath(path)
        p.drawArc(QRectF(cx - s * 0.56, cy - s * 0.46, s * 1.12, s * 0.92), 180 * 16, 180 * 16)
        p.drawLine(QLineF(cx, cy + s * 0.46, cx, cy + s * 0.80))
        p.drawLine(QLineF(cx - s * 0.28, cy + s * 0.80, cx + s * 0.28, cy + s * 0.80))
        if kind == "mic_off":
            p.drawLine(QLineF(cx - s * 0.76, cy - s * 0.76, cx + s * 0.76, cy + s * 0.76))
    elif kind == "voice":
        # OpenAI-style vertical audio-bar voice mode mark.
        for dx, h in ((-0.62, 0.30), (-0.31, 0.62), (0.0, 0.82), (0.31, 0.54), (0.62, 0.26)):
            x = cx + dx * s
            p.drawLine(QLineF(x, cy - h * s, x, cy + h * s))
    elif kind in ("attach", "paperclip"):
        path = QPainterPath()
        path.moveTo(cx + s * 0.34, cy - s * 0.30)
        path.lineTo(cx + s * 0.34, cy + s * 0.28)
        path.cubicTo(cx + s * 0.34, cy + s * 0.72, cx - s * 0.34, cy + s * 0.72,
                     cx - s * 0.34, cy + s * 0.28)
        path.lineTo(cx - s * 0.34, cy - s * 0.46)
        path.cubicTo(cx - s * 0.34, cy - s * 0.84, cx + s * 0.16, cy - s * 0.84,
                     cx + s * 0.16, cy - s * 0.46)
        path.lineTo(cx + s * 0.16, cy + s * 0.20)
        p.drawPath(path)
    elif kind == "camera":
        p.drawRoundedRect(QRectF(cx - s * 0.82, cy - s * 0.44, s * 1.64, s * 1.12),
                          s * 0.20, s * 0.20)
        path = QPainterPath()
        path.moveTo(cx - s * 0.38, cy - s * 0.44)
        path.lineTo(cx - s * 0.22, cy - s * 0.70)
        path.lineTo(cx + s * 0.22, cy - s * 0.70)
        path.lineTo(cx + s * 0.38, cy - s * 0.44)
        p.drawPath(path)
        p.drawEllipse(QPointF(cx, cy + s * 0.12), s * 0.28, s * 0.28)
    elif kind in ("screen", "monitor"):
        p.drawRoundedRect(QRectF(cx - s * 0.82, cy - s * 0.66, s * 1.64, s * 1.06),
                          s * 0.18, s * 0.18)
        p.drawLine(QLineF(cx, cy + s * 0.40, cx, cy + s * 0.74))
        p.drawLine(QLineF(cx - s * 0.38, cy + s * 0.74, cx + s * 0.38, cy + s * 0.74))
    elif kind == "stop":
        p.setBrush(QBrush(col))
        p.drawRoundedRect(QRectF(cx - s * 0.40, cy - s * 0.40, s * 0.80, s * 0.80),
                          s * 0.16, s * 0.16)
    elif kind == "send":
        # Crisp upward arrow (ChatGPT Desktop style).
        p.drawLine(QLineF(cx, cy + s * 0.56, cx, cy - s * 0.52))
        p.drawLine(QLineF(cx - s * 0.44, cy - s * 0.08, cx, cy - s * 0.54))
        p.drawLine(QLineF(cx + s * 0.44, cy - s * 0.08, cx, cy - s * 0.54))
    elif kind == "arrow_down":
        p.drawLine(QLineF(cx, cy - s * 0.52, cx, cy + s * 0.52))
        p.drawLine(QLineF(cx - s * 0.42, cy + s * 0.12, cx, cy + s * 0.54))
        p.drawLine(QLineF(cx + s * 0.42, cy + s * 0.12, cx, cy + s * 0.54))
    elif kind == "plus":
        p.drawLine(QLineF(cx - s * 0.58, cy, cx + s * 0.58, cy))
        p.drawLine(QLineF(cx, cy - s * 0.58, cx, cy + s * 0.58))
    elif kind == "close":
        p.drawLine(QLineF(cx - s * 0.48, cy - s * 0.48, cx + s * 0.48, cy + s * 0.48))
        p.drawLine(QLineF(cx + s * 0.48, cy - s * 0.48, cx - s * 0.48, cy + s * 0.48))
    elif kind == "check":
        p.drawLine(QLineF(cx - s * 0.58, cy + s * 0.04, cx - s * 0.16, cy + s * 0.46))
        p.drawLine(QLineF(cx - s * 0.16, cy + s * 0.46, cx + s * 0.62, cy - s * 0.44))
    elif kind == "copy":
        p.drawRoundedRect(QRectF(cx - s * 0.22, cy - s * 0.22, s * 0.90, s * 0.98),
                          s * 0.16, s * 0.16)
        path = QPainterPath()
        path.moveTo(cx - s * 0.22, cy + s * 0.34)
        path.lineTo(cx - s * 0.56, cy + s * 0.34)
        path.quadTo(cx - s * 0.72, cy + s * 0.34, cx - s * 0.72, cy + s * 0.18)
        path.lineTo(cx - s * 0.72, cy - s * 0.60)
        path.quadTo(cx - s * 0.72, cy - s * 0.76, cx - s * 0.56, cy - s * 0.76)
        path.lineTo(cx + s * 0.18, cy - s * 0.76)
        path.quadTo(cx + s * 0.34, cy - s * 0.76, cx + s * 0.34, cy - s * 0.60)
        path.lineTo(cx + s * 0.34, cy - s * 0.22)
        p.drawPath(path)
    elif kind == "search":
        p.drawEllipse(QPointF(cx - s * 0.14, cy - s * 0.14), s * 0.56, s * 0.56)
        p.drawLine(QLineF(cx + s * 0.28, cy + s * 0.28, cx + s * 0.74, cy + s * 0.74))
    elif kind == "chevron_down":
        p.drawLine(QLineF(cx - s * 0.46, cy - s * 0.18, cx, cy + s * 0.28))
        p.drawLine(QLineF(cx, cy + s * 0.28, cx + s * 0.46, cy - s * 0.18))
    elif kind == "chevron_right":
        p.drawLine(QLineF(cx - s * 0.18, cy - s * 0.46, cx + s * 0.28, cy))
        p.drawLine(QLineF(cx + s * 0.28, cy, cx - s * 0.18, cy + s * 0.46))
    elif kind == "chevron_left":
        p.drawLine(QLineF(cx + s * 0.18, cy - s * 0.46, cx - s * 0.28, cy))
        p.drawLine(QLineF(cx - s * 0.28, cy, cx + s * 0.18, cy + s * 0.46))
    elif kind == "look":
        p.drawEllipse(QPointF(cx, cy), s * 0.74, s * 0.74)
        half = QPainterPath()
        half.moveTo(cx, cy - s * 0.74)
        half.arcTo(QRectF(cx - s * 0.74, cy - s * 0.74, s * 1.48, s * 1.48), 90, 180)
        half.closeSubpath()
        p.fillPath(half, QBrush(col))
    elif kind == "sun":
        p.drawEllipse(QPointF(cx, cy), s * 0.34, s * 0.34)
        for i in range(8):
            a = math.radians(i * 45)
            p.drawLine(QLineF(cx + math.cos(a) * s * 0.56, cy + math.sin(a) * s * 0.56,
                              cx + math.cos(a) * s * 0.78, cy + math.sin(a) * s * 0.78))
    elif kind == "moon":
        path = QPainterPath()
        path.addEllipse(QPointF(cx, cy), s * 0.66, s * 0.66)
        cut = QPainterPath()
        cut.addEllipse(QPointF(cx + s * 0.32, cy - s * 0.24), s * 0.54, s * 0.54)
        p.drawPath(path.subtracted(cut))
    elif kind == "plug":
        p.drawRoundedRect(QRectF(cx - s * 0.48, cy - s * 0.22, s * 0.96, s * 0.58),
                          s * 0.18, s * 0.18)
        p.drawLine(QLineF(cx - s * 0.22, cy - s * 0.22, cx - s * 0.22, cy - s * 0.72))
        p.drawLine(QLineF(cx + s * 0.22, cy - s * 0.22, cx + s * 0.22, cy - s * 0.72))
        p.drawLine(QLineF(cx, cy + s * 0.36, cx, cy + s * 0.80))
    elif kind == "chip":
        p.drawRoundedRect(QRectF(cx - s * 0.48, cy - s * 0.48, s * 0.96, s * 0.96),
                          s * 0.16, s * 0.16)
        p.drawRect(QRectF(cx - s * 0.18, cy - s * 0.18, s * 0.36, s * 0.36))
        for k in (-0.24, 0.24):
            p.drawLine(QLineF(cx + k * s, cy - s * 0.48, cx + k * s, cy - s * 0.78))
            p.drawLine(QLineF(cx + k * s, cy + s * 0.48, cx + k * s, cy + s * 0.78))
            p.drawLine(QLineF(cx - s * 0.48, cy + k * s, cx - s * 0.78, cy + k * s))
            p.drawLine(QLineF(cx + s * 0.48, cy + k * s, cx + s * 0.78, cy + k * s))
    elif kind == "sound" or kind == "volume":
        p.drawPolygon(QPolygonF([QPointF(cx - s * 0.74, cy - s * 0.28),
                                 QPointF(cx - s * 0.38, cy - s * 0.28),
                                 QPointF(cx - s * 0.02, cy - s * 0.64),
                                 QPointF(cx - s * 0.02, cy + s * 0.64),
                                 QPointF(cx - s * 0.38, cy + s * 0.28),
                                 QPointF(cx - s * 0.74, cy + s * 0.28)]))
        p.drawArc(QRectF(cx - s * 0.22, cy - s * 0.42, s * 0.64, s * 0.84), -55 * 16, 110 * 16)
        p.drawArc(QRectF(cx - s * 0.26, cy - s * 0.68, s * 1.00, s * 1.36), -50 * 16, 100 * 16)
    elif kind == "volume_off":
        p.drawPolygon(QPolygonF([QPointF(cx - s * 0.74, cy - s * 0.28),
                                 QPointF(cx - s * 0.38, cy - s * 0.28),
                                 QPointF(cx - s * 0.02, cy - s * 0.64),
                                 QPointF(cx - s * 0.02, cy + s * 0.64),
                                 QPointF(cx - s * 0.38, cy + s * 0.28),
                                 QPointF(cx - s * 0.74, cy + s * 0.28)]))
        p.drawLine(QLineF(cx + s * 0.24, cy - s * 0.28, cx + s * 0.72, cy + s * 0.28))
        p.drawLine(QLineF(cx + s * 0.72, cy - s * 0.28, cx + s * 0.24, cy + s * 0.28))
    elif kind == "chat":
        path = QPainterPath()
        path.addRoundedRect(QRectF(cx - s * 0.76, cy - s * 0.62, s * 1.52, s * 0.98),
                            s * 0.26, s * 0.26)
        p.drawPath(path)
        p.drawLine(QLineF(cx - s * 0.32, cy + s * 0.36, cx - s * 0.48, cy + s * 0.68))
        p.drawLine(QLineF(cx - s * 0.48, cy + s * 0.68, cx - s * 0.02, cy + s * 0.36))
    elif kind == "history":
        p.drawEllipse(QPointF(cx, cy), s * 0.74, s * 0.74)
        p.drawLine(QLineF(cx, cy - s * 0.40, cx, cy))
        p.drawLine(QLineF(cx, cy, cx + s * 0.34, cy + s * 0.20))
    elif kind == "tasks":
        for yy in (-0.50, 0.0, 0.50):
            y = cy + yy * s
            x0 = cx - s * 0.72
            p.drawLine(QLineF(x0, y, x0 + s * 0.16, y + s * 0.16))
            p.drawLine(QLineF(x0 + s * 0.16, y + s * 0.16, x0 + s * 0.40, y - s * 0.16))
            p.drawLine(QLineF(cx - s * 0.10, y, cx + s * 0.72, y))
    elif kind == "systems":
        q = s * 0.52
        for dx in (-s * 0.68, s * 0.14):
            for dy in (-s * 0.68, s * 0.14):
                p.drawRoundedRect(QRectF(cx + dx, cy + dy, q, q), s * 0.14, s * 0.14)
    elif kind == "windows":
        p.drawRoundedRect(QRectF(cx - s * 0.76, cy - s * 0.64, s * 1.04, s * 0.84),
                          s * 0.14, s * 0.14)
        p.drawRoundedRect(QRectF(cx - s * 0.26, cy - s * 0.22, s * 1.04, s * 0.84),
                          s * 0.14, s * 0.14)
        p.drawLine(QLineF(cx - s * 0.76, cy - s * 0.32, cx + s * 0.28, cy - s * 0.32))
    elif kind == "network":
        p.drawEllipse(QPointF(cx, cy), s * 0.74, s * 0.74)
        p.drawEllipse(QPointF(cx, cy), s * 0.34, s * 0.74)
        p.drawLine(QLineF(cx - s * 0.74, cy, cx + s * 0.74, cy))
    elif kind == "status":
        pts = [(-0.82, 0.0), (-0.44, 0.0), (-0.24, -0.52), (-0.02, 0.52),
               (0.18, -0.22), (0.38, 0.0), (0.82, 0.0)]
        p.drawPolyline(QPolygonF([QPointF(cx + x * s, cy + y * s) for x, y in pts]))
    elif kind == "bell":
        path = QPainterPath()
        path.moveTo(cx - s * 0.60, cy + s * 0.32)
        path.lineTo(cx - s * 0.46, cy + s * 0.22)
        path.cubicTo(cx - s * 0.44, cy - s * 0.28, cx - s * 0.32, cy - s * 0.70,
                     cx, cy - s * 0.70)
        path.cubicTo(cx + s * 0.32, cy - s * 0.70, cx + s * 0.44, cy - s * 0.28,
                     cx + s * 0.46, cy + s * 0.22)
        path.lineTo(cx + s * 0.60, cy + s * 0.32)
        path.closeSubpath()
        p.drawPath(path)
        p.drawArc(QRectF(cx - s * 0.20, cy + s * 0.36, s * 0.40, s * 0.30), 190 * 16, 160 * 16)
    elif kind == "shield":
        path = QPainterPath()
        path.moveTo(cx, cy - s * 0.78)
        path.lineTo(cx + s * 0.66, cy - s * 0.50)
        path.lineTo(cx + s * 0.60, cy + s * 0.14)
        path.cubicTo(cx + s * 0.52, cy + s * 0.52, cx + s * 0.24, cy + s * 0.72, cx, cy + s * 0.82)
        path.cubicTo(cx - s * 0.24, cy + s * 0.72, cx - s * 0.52, cy + s * 0.52, cx - s * 0.60, cy + s * 0.14)
        path.lineTo(cx - s * 0.66, cy - s * 0.50)
        path.closeSubpath()
        p.drawPath(path)
    elif kind == "key":
        p.drawEllipse(QPointF(cx - s * 0.34, cy), s * 0.34, s * 0.34)
        p.drawLine(QLineF(cx, cy, cx + s * 0.76, cy))
        p.drawLine(QLineF(cx + s * 0.48, cy, cx + s * 0.48, cy + s * 0.30))
        p.drawLine(QLineF(cx + s * 0.72, cy, cx + s * 0.72, cy + s * 0.22))
    elif kind == "code":
        p.drawLine(QLineF(cx - s * 0.38, cy - s * 0.40, cx - s * 0.76, cy))
        p.drawLine(QLineF(cx - s * 0.76, cy, cx - s * 0.38, cy + s * 0.40))
        p.drawLine(QLineF(cx + s * 0.38, cy - s * 0.40, cx + s * 0.76, cy))
        p.drawLine(QLineF(cx + s * 0.76, cy, cx + s * 0.38, cy + s * 0.40))
        p.drawLine(QLineF(cx + s * 0.14, cy - s * 0.52, cx - s * 0.14, cy + s * 0.52))
    elif kind == "file":
        path = QPainterPath()
        path.moveTo(cx - s * 0.52, cy - s * 0.76)
        path.lineTo(cx + s * 0.18, cy - s * 0.76)
        path.lineTo(cx + s * 0.56, cy - s * 0.38)
        path.lineTo(cx + s * 0.56, cy + s * 0.62)
        path.quadTo(cx + s * 0.56, cy + s * 0.78, cx + s * 0.40, cy + s * 0.78)
        path.lineTo(cx - s * 0.40, cy + s * 0.78)
        path.quadTo(cx - s * 0.56, cy + s * 0.78, cx - s * 0.56, cy + s * 0.62)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QLineF(cx + s * 0.16, cy - s * 0.76, cx + s * 0.16, cy - s * 0.38))
        p.drawLine(QLineF(cx + s * 0.16, cy - s * 0.38, cx + s * 0.56, cy - s * 0.38))
    elif kind == "folder":
        path = QPainterPath()
        path.moveTo(cx - s * 0.76, cy - s * 0.44)
        path.lineTo(cx - s * 0.18, cy - s * 0.44)
        path.lineTo(cx + s * 0.02, cy - s * 0.24)
        path.lineTo(cx + s * 0.64, cy - s * 0.24)
        path.quadTo(cx + s * 0.78, cy - s * 0.24, cx + s * 0.78, cy - s * 0.10)
        path.lineTo(cx + s * 0.78, cy + s * 0.54)
        path.quadTo(cx + s * 0.78, cy + s * 0.68, cx + s * 0.64, cy + s * 0.68)
        path.lineTo(cx - s * 0.64, cy + s * 0.68)
        path.quadTo(cx - s * 0.78, cy + s * 0.68, cx - s * 0.78, cy + s * 0.54)
        path.closeSubpath()
        p.drawPath(path)
    elif kind == "alert":
        path = QPainterPath()
        path.moveTo(cx, cy - s * 0.74)
        path.lineTo(cx + s * 0.76, cy + s * 0.62)
        path.lineTo(cx - s * 0.76, cy + s * 0.62)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QLineF(cx, cy - s * 0.20, cx, cy + s * 0.20))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(col))
        p.drawEllipse(QPointF(cx, cy + s * 0.42), max(1.0, s * 0.09), max(1.0, s * 0.09))
    elif kind == "trash":
        p.drawLine(QLineF(cx - s * 0.66, cy - s * 0.44, cx + s * 0.66, cy - s * 0.44))
        p.drawLine(QLineF(cx - s * 0.24, cy - s * 0.70, cx + s * 0.24, cy - s * 0.70))
        p.drawRoundedRect(QRectF(cx - s * 0.48, cy - s * 0.44, s * 0.96, s * 1.14),
                          s * 0.14, s * 0.14)
        p.drawLine(QLineF(cx - s * 0.18, cy - s * 0.16, cx - s * 0.18, cy + s * 0.40))
        p.drawLine(QLineF(cx + s * 0.18, cy - s * 0.16, cx + s * 0.18, cy + s * 0.40))
    elif kind == "refresh":
        p.drawArc(QRectF(cx - s * 0.64, cy - s * 0.64, s * 1.28, s * 1.28), 35 * 16, 290 * 16)
        p.drawLine(QLineF(cx + s * 0.34, cy - s * 0.74, cx + s * 0.56, cy - s * 0.36))
        p.drawLine(QLineF(cx + s * 0.56, cy - s * 0.36, cx + s * 0.16, cy - s * 0.36))
    elif kind == "calendar":
        p.drawRoundedRect(QRectF(cx - s * 0.72, cy - s * 0.56, s * 1.44, s * 1.24),
                          s * 0.16, s * 0.16)
        p.drawLine(QLineF(cx - s * 0.72, cy - s * 0.14, cx + s * 0.72, cy - s * 0.14))
        p.drawLine(QLineF(cx - s * 0.32, cy - s * 0.78, cx - s * 0.32, cy - s * 0.42))
        p.drawLine(QLineF(cx + s * 0.32, cy - s * 0.78, cx + s * 0.32, cy - s * 0.42))
    elif kind == "user":
        p.drawEllipse(QPointF(cx, cy - s * 0.30), s * 0.34, s * 0.34)
        p.drawArc(QRectF(cx - s * 0.64, cy + s * 0.14, s * 1.28, s * 1.04), 0, 180 * 16)
    elif kind == "info":
        p.drawEllipse(QPointF(cx, cy), s * 0.74, s * 0.74)
        p.drawLine(QLineF(cx, cy - s * 0.08, cx, cy + s * 0.38))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(col))
        p.drawEllipse(QPointF(cx, cy - s * 0.36), max(1.0, s * 0.09), max(1.0, s * 0.09))
    elif kind == "orb":
        p.drawEllipse(QPointF(cx, cy), s * 0.72, s * 0.72)
        p.drawArc(QRectF(cx - s * 0.46, cy - s * 0.46, s * 0.92, s * 0.92), 108 * 16, 62 * 16)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(col))
        p.drawEllipse(QPointF(cx + s * 0.18, cy + s * 0.18), max(1.2, s * 0.16), max(1.2, s * 0.16))
    elif kind == "face":
        p.drawEllipse(QPointF(cx, cy), s * 0.72, s * 0.72)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(col))
        p.drawEllipse(QPointF(cx - s * 0.24, cy - s * 0.14), max(1.1, s * 0.10), max(1.1, s * 0.10))
        p.drawEllipse(QPointF(cx + s * 0.24, cy - s * 0.14), max(1.1, s * 0.10), max(1.1, s * 0.10))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(pen)
        p.drawArc(QRectF(cx - s * 0.30, cy - s * 0.04, s * 0.60, s * 0.44), 210 * 16, 120 * 16)
    elif kind == "board":
        p.drawRoundedRect(QRectF(cx - s * 0.78, cy - s * 0.60, s * 1.56, s * 1.04),
                          s * 0.16, s * 0.16)
        p.drawLine(QLineF(cx - s * 0.36, cy + s * 0.74, cx - s * 0.16, cy + s * 0.44))
        p.drawLine(QLineF(cx + s * 0.36, cy + s * 0.74, cx + s * 0.16, cy + s * 0.44))
        p.drawLine(QLineF(cx - s * 0.44, cy - s * 0.16, cx + s * 0.10, cy - s * 0.16))
        p.drawLine(QLineF(cx - s * 0.44, cy + s * 0.10, cx + s * 0.42, cy + s * 0.10))
    elif kind == "edit":
        path = QPainterPath()
        path.moveTo(cx - s * 0.56, cy + s * 0.62)
        path.lineTo(cx - s * 0.64, cy + s * 0.24)
        path.lineTo(cx + s * 0.34, cy - s * 0.72)
        path.lineTo(cx + s * 0.72, cy - s * 0.34)
        path.lineTo(cx - s * 0.26, cy + s * 0.62)
        path.closeSubpath()
        p.drawPath(path)
    elif kind == "spark":
        path = QPainterPath()
        path.moveTo(cx, cy - s * 0.78)
        path.quadTo(cx + s * 0.08, cy - s * 0.08, cx + s * 0.78, cy)
        path.quadTo(cx + s * 0.08, cy + s * 0.08, cx, cy + s * 0.78)
        path.quadTo(cx - s * 0.08, cy + s * 0.08, cx - s * 0.78, cy)
        path.quadTo(cx - s * 0.08, cy - s * 0.08, cx, cy - s * 0.78)
        p.drawPath(path)
    elif kind == "bolt":
        path = QPainterPath()
        path.moveTo(cx + s * 0.14, cy - s * 0.78)
        path.lineTo(cx - s * 0.46, cy + s * 0.08)
        path.lineTo(cx + s * 0.04, cy + s * 0.08)
        path.lineTo(cx - s * 0.14, cy + s * 0.78)
        path.lineTo(cx + s * 0.48, cy - s * 0.08)
        path.lineTo(cx - s * 0.02, cy - s * 0.08)
        path.closeSubpath()
        p.drawPath(path)
    elif kind == "eye_off":
        p.drawArc(QRectF(cx - s * 0.76, cy - s * 0.42, s * 1.52, s * 0.84), 0, 180 * 16)
        p.drawArc(QRectF(cx - s * 0.76, cy - s * 0.42, s * 1.52, s * 0.84), 180 * 16, 180 * 16)
        p.drawEllipse(QPointF(cx, cy), s * 0.22, s * 0.22)
        p.drawLine(QLineF(cx - s * 0.68, cy - s * 0.64, cx + s * 0.68, cy + s * 0.64))
    elif kind == "clock":
        p.drawEllipse(QPointF(cx, cy), s * 0.72, s * 0.72)
        p.drawLine(QLineF(cx, cy, cx, cy - s * 0.42))
        p.drawLine(QLineF(cx, cy, cx + s * 0.34, cy + s * 0.14))
    elif kind == "terminal":
        p.drawRoundedRect(QRectF(cx - s * 0.78, cy - s * 0.62, s * 1.56, s * 1.24),
                          s * 0.18, s * 0.18)
        p.drawLine(QLineF(cx - s * 0.44, cy - s * 0.18, cx - s * 0.14, cy + s * 0.06))
        p.drawLine(QLineF(cx - s * 0.14, cy + s * 0.06, cx - s * 0.44, cy + s * 0.30))
        p.drawLine(QLineF(cx + s * 0.04, cy + s * 0.30, cx + s * 0.42, cy + s * 0.30))
    else:
        # Clean fallback ring dot.
        p.drawEllipse(QPointF(cx, cy), s * 0.45, s * 0.45)

    p.restore()
