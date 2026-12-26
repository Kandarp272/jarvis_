"""gui/board_instruments.py — Magnetic Virtual Ruler, Protractor & Compass for SmartBlackboard.

Pure world-space geometry + QPainter vector rendering using gui.theme.C tokens and
gui.style.px_font (Veridic Sans). Zero hardcoded hex literals.
"""
from __future__ import annotations

import math
from typing import Any

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen

from gui.style import px_font
from gui.theme import C, qcol

PX_PER_CM = 40.0  # 40 world units == 1.0 virtual cm
_SNAP_ANGLES = (-180.0, -150.0, -135.0, -120.0, -90.0, -60.0, -45.0, -30.0,
                0.0, 30.0, 45.0, 60.0, 90.0, 120.0, 135.0, 150.0, 180.0)


def _snap_angle(deg: float, tol: float = 3.0) -> float:
    norm = ((deg + 180.0) % 360.0) - 180.0
    for target in _SNAP_ANGLES:
        if abs(norm - target) <= tol:
            return target
    return norm


def _to_local(wx: float, wy: float, cx: float, cy: float, angle_deg: float) -> tuple[float, float]:
    dx, dy = wx - cx, wy - cy
    rad = math.radians(-angle_deg)
    ca, sa = math.cos(rad), math.sin(rad)
    return dx * ca - dy * sa, dx * sa + dy * ca


def _to_world(lx: float, ly: float, cx: float, cy: float, angle_deg: float) -> tuple[float, float]:
    rad = math.radians(angle_deg)
    ca, sa = math.cos(rad), math.sin(rad)
    return cx + lx * ca - ly * sa, cy + lx * sa + ly * ca


class RulerTool:
    """Draggable, rotatable translucent ruler with magnetic edge-snapping for ink."""

    def __init__(self, cx: float = 800.0, cy: float = 540.0) -> None:
        self.visible = False
        self.cx = cx
        self.cy = cy
        self.angle_deg = 0.0
        self.length = 640.0   # 16 cm
        self.height = 76.0

    def half_l(self) -> float:
        return self.length / 2.0

    def half_h(self) -> float:
        return self.height / 2.0

    def hit_test(self, wx: float, wy: float) -> str | None:
        if not self.visible:
            return None
        lx, ly = _to_local(wx, wy, self.cx, self.cy, self.angle_deg)
        hl, hh = self.half_l(), self.half_h()
        if math.hypot(lx - (hl - 22.0), ly) <= 22.0:
            return "rotate_r"
        if math.hypot(lx + (hl - 22.0), ly) <= 22.0:
            return "rotate_l"
        if -hl <= lx <= hl and -hh <= ly <= hh:
            return "move"
        return None

    def snap_point(self, wx: float, wy: float, tol_world: float = 22.0) -> tuple[float, float, float, str] | None:
        """If (wx, wy) sits close to the top or bottom edge, snap onto it.

        Returns (snapped_wx, snapped_wy, cm_from_zero, edge_name) or None.
        """
        if not self.visible:
            return None
        lx, ly = _to_local(wx, wy, self.cx, self.cy, self.angle_deg)
        hl, hh = self.half_l(), self.half_h()
        if not (-hl - 16.0 <= lx <= hl + 16.0):
            return None
        clamped_x = max(-hl, min(hl, lx))
        cm = (clamped_x + hl) / PX_PER_CM
        if abs(ly - (-hh)) <= tol_world:
            sx, sy = _to_world(clamped_x, -hh, self.cx, self.cy, self.angle_deg)
            return sx, sy, cm, "top"
        if abs(ly - hh) <= tol_world:
            sx, sy = _to_world(clamped_x, hh, self.cx, self.cy, self.angle_deg)
            return sx, sy, cm, "bottom"
        return None

    def lock_to_edge(self, wx: float, wy: float, edge: str) -> tuple[float, float, float]:
        lx, _ly = _to_local(wx, wy, self.cx, self.cy, self.angle_deg)
        hl, hh = self.half_l(), self.half_h()
        clamped_x = max(-hl, min(hl, lx))
        target_y = -hh if edge == "top" else hh
        sx, sy = _to_world(clamped_x, target_y, self.cx, self.cy, self.angle_deg)
        return sx, sy, (clamped_x + hl) / PX_PER_CM

    def draw(self, p: QPainter) -> None:
        if not self.visible:
            return
        hl, hh = self.half_l(), self.half_h()
        p.save()
        p.translate(self.cx, self.cy)
        p.rotate(self.angle_deg)

        body = qcol(C.CARD_BG)
        body.setAlpha(212)
        border = qcol(C.PRI)
        border.setAlpha(215)
        p.setBrush(QBrush(body))
        p.setPen(QPen(border, 2.0))
        p.drawRoundedRect(QRectF(-hl, -hh, self.length, self.height), 10.0, 10.0)

        # Crisp millimeter/half-cm/cm ticks along top edge
        tick_c = qcol(C.TEXT)
        tick_dim = qcol(C.TEXT_MED)
        cm_count = int(round(self.length / PX_PER_CM))
        p.setFont(px_font(12, QFont.Weight.DemiBold))
        for mm in range(cm_count * 10 + 1):
            x = -hl + mm * (PX_PER_CM / 10.0)
            if mm % 10 == 0:
                p.setPen(QPen(tick_c, 1.7))
                p.drawLine(QPointF(x, -hh), QPointF(x, -hh + 19.0))
                cm_val = mm // 10
                if 0 < cm_val < cm_count:
                    p.drawText(QRectF(x - 14.0, -hh + 21.0, 28.0, 16.0), Qt.AlignmentFlag.AlignCenter, str(cm_val))
            elif mm % 5 == 0:
                p.setPen(QPen(tick_c, 1.2))
                p.drawLine(QPointF(x, -hh), QPointF(x, -hh + 13.0))
            else:
                p.setPen(QPen(tick_dim, 0.9))
                p.drawLine(QPointF(x, -hh), QPointF(x, -hh + 8.0))

        # Rotation grip circles at both ends
        for rx in (-hl + 22.0, hl - 22.0):
            p.setBrush(QBrush(qcol(C.PANEL2)))
            p.setPen(QPen(qcol(C.PRI), 1.8))
            p.drawEllipse(QPointF(rx, 0.0), 11.0, 11.0)
            p.setBrush(QBrush(qcol(C.PRI)))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QPointF(rx, 0.0), 3.4, 3.4)

        # Center angle readout pill
        p.setFont(px_font(12, QFont.Weight.DemiBold))
        pill = QRectF(-44.0, hh - 26.0, 88.0, 20.0)
        pill_bg = qcol(C.PANEL2)
        pill_bg.setAlpha(235)
        p.setBrush(QBrush(pill_bg))
        p.setPen(QPen(qcol(C.BORDER_A), 1.0))
        p.drawRoundedRect(pill, 9.0, 9.0)
        p.setPen(QPen(qcol(C.TEXT)))
        p.drawText(pill, Qt.AlignmentFlag.AlignCenter, f"{self.angle_deg:.0f}°")
        p.restore()


class ProtractorTool:
    """Semi-circular 0..180° acrylic protractor with draggable live measurement ray."""

    def __init__(self, cx: float = 800.0, cy: float = 520.0) -> None:
        self.visible = False
        self.cx = cx
        self.cy = cy
        self.angle_deg = 0.0
        self.radius = 196.0
        self.ray_deg = 45.0  # measured counter-clockwise from right baseline

    def _ray_handle_local(self) -> tuple[float, float]:
        r = self.radius - 18.0
        rad = math.radians(-self.ray_deg)
        return math.cos(rad) * r, math.sin(rad) * r

    def hit_test(self, wx: float, wy: float) -> str | None:
        if not self.visible:
            return None
        lx, ly = _to_local(wx, wy, self.cx, self.cy, self.angle_deg)
        hx, hy = self._ray_handle_local()
        if math.hypot(lx - hx, ly - hy) <= 24.0:
            return "ray"
        if math.hypot(lx - (self.radius - 20.0), ly + 10.0) <= 22.0:
            return "rotate"
        dist = math.hypot(lx, ly)
        if ly <= 22.0 and dist <= self.radius + 8.0:
            return "move"
        return None

    def set_ray_from_world(self, wx: float, wy: float) -> None:
        lx, ly = _to_local(wx, wy, self.cx, self.cy, self.angle_deg)
        deg = math.degrees(math.atan2(-ly, lx))
        if deg < 0.0:
            deg = 0.0 if lx >= 0.0 else 180.0
        deg = max(0.0, min(180.0, deg))
        for snap in range(0, 181, 5):
            if abs(deg - snap) <= 1.8:
                deg = float(snap)
                break
        self.ray_deg = deg

    def stamp_items(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
        """Return (shapes, strokes, label_text_item) permanently representing the measured angle."""
        bx1, by1 = _to_world(0.0, 0.0, self.cx, self.cy, self.angle_deg)
        bx2, by2 = _to_world(self.radius * 0.92, 0.0, self.cx, self.cy, self.angle_deg)
        rr = math.radians(-self.ray_deg)
        rx2, ry2 = _to_world(math.cos(rr) * self.radius * 0.92, math.sin(rr) * self.radius * 0.92,
                             self.cx, self.cy, self.angle_deg)
        shapes = [
            {"kind": "line", "x1": bx1, "y1": by1, "x2": bx2, "y2": by2, "color": "chalk", "width": 3.0},
            {"kind": "line", "x1": bx1, "y1": by1, "x2": rx2, "y2": ry2, "color": "blue", "width": 3.2},
        ]
        arc_pts = []
        arc_r = 56.0
        steps = max(8, int(round(self.ray_deg / 3.0)))
        for i in range(steps + 1):
            a = math.radians(-(self.ray_deg * i / steps))
            ax, ay = _to_world(math.cos(a) * arc_r, math.sin(a) * arc_r, self.cx, self.cy, self.angle_deg)
            arc_pts.append((ax, ay, 1.0))
        strokes = [{
            "pts": arc_pts, "color": "amber", "width": 2.4, "alpha": 1.0, "brush": "pen",
        }]
        mid_a = math.radians(-(self.ray_deg * 0.5))
        tx, ty = _to_world(math.cos(mid_a) * 84.0, math.sin(mid_a) * 84.0, self.cx, self.cy, self.angle_deg)
        label = {
            "text": f"{self.ray_deg:.0f}°",
            "x": tx - 22.0, "y": ty - 14.0, "w": 120.0, "size": 22,
            "color": "amber", "handwritten": False, "is_ai": False, "tilt": 0.0,
        }
        return shapes, strokes, label

    def draw(self, p: QPainter) -> None:
        if not self.visible:
            return
        r = self.radius
        p.save()
        p.translate(self.cx, self.cy)
        p.rotate(self.angle_deg)

        body = qcol(C.CARD_BG)
        body.setAlpha(206)
        border = qcol(C.PRI)
        border.setAlpha(215)
        semi = QPainterPath()
        semi.moveTo(-r, 0.0)
        semi.arcTo(QRectF(-r, -r, r * 2.0, r * 2.0), 180.0, -180.0)
        semi.lineTo(r, 18.0)
        semi.lineTo(-r, 18.0)
        semi.closeSubpath()
        p.setBrush(QBrush(body))
        p.setPen(QPen(border, 2.0))
        p.drawPath(semi)

        # Degree ticks + crisp outer numbers
        tick_c = qcol(C.TEXT)
        tick_dim = qcol(C.TEXT_MED)
        p.setFont(px_font(11, QFont.Weight.DemiBold))
        for deg in range(0, 181, 1):
            rad = math.radians(-deg)
            ca, sa = math.cos(rad), math.sin(rad)
            if deg % 10 == 0:
                p.setPen(QPen(tick_c, 1.6))
                p.drawLine(QPointF(ca * r, sa * r), QPointF(ca * (r - 18.0), sa * (r - 18.0)))
                if deg % 30 == 0:
                    lx, ly = ca * (r - 36.0), sa * (r - 36.0)
                    p.drawText(QRectF(lx - 18.0, ly - 10.0, 36.0, 20.0), Qt.AlignmentFlag.AlignCenter, str(deg))
            elif deg % 5 == 0:
                p.setPen(QPen(tick_c, 1.1))
                p.drawLine(QPointF(ca * r, sa * r), QPointF(ca * (r - 12.0), sa * (r - 12.0)))
            else:
                p.setPen(QPen(tick_dim, 0.7))
                p.drawLine(QPointF(ca * r, sa * r), QPointF(ca * (r - 7.0), sa * (r - 7.0)))

        # Center crosshair dot + rotation handle on baseline
        p.setPen(QPen(qcol(C.TEXT), 1.4))
        p.drawLine(QPointF(-10.0, 0.0), QPointF(10.0, 0.0))
        p.drawLine(QPointF(0.0, -10.0), QPointF(0.0, 10.0))
        p.setBrush(QBrush(qcol(C.PANEL2)))
        p.setPen(QPen(qcol(C.PRI), 1.8))
        p.drawEllipse(QPointF(r - 20.0, -10.0), 10.0, 10.0)

        # Glowing angle ray + arc + readout badge
        rr = math.radians(-self.ray_deg)
        amb = qcol(C.AMB)
        p.setPen(QPen(amb, 2.6))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(QRectF(-56.0, -56.0, 112.0, 112.0), 0, int(round(self.ray_deg * 16.0)))
        p.drawLine(QPointF(0.0, 0.0), QPointF(math.cos(rr) * r, math.sin(rr) * r))
        hx, hy = self._ray_handle_local()
        p.setBrush(QBrush(amb))
        p.setPen(QPen(qcol(C.BG), 1.8))
        p.drawEllipse(QPointF(hx, hy), 9.0, 9.0)

        badge = QRectF(-38.0, -98.0, 76.0, 26.0)
        bg_b = qcol(C.CARD_BG)
        bg_b.setAlpha(242)
        p.setBrush(QBrush(bg_b))
        p.setPen(QPen(amb, 1.5))
        p.drawRoundedRect(badge, 12.0, 12.0)
        p.setFont(px_font(13, QFont.Weight.DemiBold))
        p.setPen(QPen(qcol(C.TEXT)))
        p.drawText(badge, Qt.AlignmentFlag.AlignCenter, f"{self.ray_deg:.0f}°")
        p.restore()


class CompassTool:
    """Virtual twin-arm geometry compass that draws mathematically true circles onto the canvas."""

    def __init__(self, cx: float = 800.0, cy: float = 450.0) -> None:
        self.visible = False
        self.cx = cx
        self.cy = cy
        self.radius = 160.0   # 4.0 cm
        self.angle_deg = -25.0

    def tip_world(self) -> tuple[float, float]:
        rad = math.radians(self.angle_deg)
        return self.cx + math.cos(rad) * self.radius, self.cy + math.sin(rad) * self.radius

    def hit_test(self, wx: float, wy: float) -> str | None:
        if not self.visible:
            return None
        tx, ty = self.tip_world()
        if math.hypot(wx - tx, wy - ty) <= 24.0:
            return "radius"
        if math.hypot(wx - self.cx, wy - self.cy) <= 26.0:
            return "move"
        # Hinge apex drag also moves the compass
        rad = math.radians(self.angle_deg)
        mx = (self.cx + tx) / 2.0 - math.sin(rad) * 18.0
        my = (self.cy + ty) / 2.0 - max(110.0, self.radius * 0.72)
        if math.hypot(wx - mx, wy - my) <= 28.0:
            return "move"
        return None

    def set_radius_from_world(self, wx: float, wy: float) -> None:
        dx, dy = wx - self.cx, wy - self.cy
        self.radius = max(40.0, min(380.0, math.hypot(dx, dy)))
        self.angle_deg = math.degrees(math.atan2(dy, dx))

    def build_circle_stroke(self, color: str = "chalk", width: float = 3.2) -> dict[str, Any]:
        steps = 72
        pts = []
        for i in range(steps + 1):
            a = (i / steps) * math.tau
            pts.append((self.cx + math.cos(a) * self.radius, self.cy + math.sin(a) * self.radius, 1.0))
        return {"pts": pts, "color": color, "width": float(width), "alpha": 1.0, "brush": "pen"}

    def draw(self, p: QPainter) -> None:
        if not self.visible:
            return
        tx, ty = self.tip_world()
        rad = math.radians(self.angle_deg)
        apex_x = (self.cx + tx) / 2.0 - math.sin(rad) * 14.0
        apex_y = (self.cy + ty) / 2.0 - max(115.0, self.radius * 0.72)

        p.save()
        # Subtle dashed preview of exact circle
        prev_c = qcol(C.PRI)
        prev_c.setAlpha(125)
        p.setPen(QPen(prev_c, 1.6, Qt.PenStyle.DashLine))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(self.cx, self.cy), self.radius, self.radius)

        # Radius measurement guide
        p.setPen(QPen(qcol(C.TEXT_MED), 1.3, Qt.PenStyle.DotLine))
        p.drawLine(QPointF(self.cx, self.cy), QPointF(tx, ty))

        # Twin compass legs
        p.setPen(QPen(qcol(C.TEXT), 5.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(apex_x, apex_y), QPointF(self.cx, self.cy))
        p.drawLine(QPointF(apex_x, apex_y), QPointF(tx, ty))

        # Pivot knob + needle point + draggable pencil handle
        p.setBrush(QBrush(qcol(C.PRI)))
        p.setPen(QPen(qcol(C.BG), 2.0))
        p.drawEllipse(QPointF(apex_x, apex_y), 11.0, 11.0)

        p.setBrush(QBrush(qcol(C.RED)))
        p.setPen(QPen(qcol(C.TEXT), 1.6))
        p.drawEllipse(QPointF(self.cx, self.cy), 8.0, 8.0)

        p.setBrush(QBrush(qcol(C.AMB)))
        p.setPen(QPen(qcol(C.BG), 2.0))
        p.drawEllipse(QPointF(tx, ty), 10.0, 10.0)

        # Live radius badge
        mx, my = (self.cx + tx) / 2.0, (self.cy + ty) / 2.0 - 18.0
        badge = QRectF(mx - 44.0, my - 13.0, 88.0, 26.0)
        bg_b = qcol(C.CARD_BG)
        bg_b.setAlpha(242)
        p.setBrush(QBrush(bg_b))
        p.setPen(QPen(qcol(C.PRI), 1.4))
        p.drawRoundedRect(badge, 11.0, 11.0)
        p.setFont(px_font(12, QFont.Weight.DemiBold))
        p.setPen(QPen(qcol(C.TEXT)))
        p.drawText(badge, Qt.AlignmentFlag.AlignCenter, f"r = {self.radius / PX_PER_CM:.1f} cm")
        p.restore()


class BoardInstruments:
    """Manages active on-glass geometry tools and pointer drag state."""

    def __init__(self) -> None:
        self.ruler = RulerTool()
        self.protractor = ProtractorTool()
        self.compass = CompassTool()
        self._drag_tool: str = ""
        self._drag_part: str = ""
        self._drag_offset = QPointF(0.0, 0.0)

    def any_visible(self) -> bool:
        return self.ruler.visible or self.protractor.visible or self.compass.visible

    def hide_all(self) -> None:
        self.ruler.visible = False
        self.protractor.visible = False
        self.compass.visible = False
        self._drag_tool = ""
        self._drag_part = ""

    def begin_drag(self, wx: float, wy: float) -> bool:
        for name, tool in (("compass", self.compass), ("protractor", self.protractor), ("ruler", self.ruler)):
            part = tool.hit_test(wx, wy)
            if part:
                self._drag_tool = name
                self._drag_part = part
                self._drag_offset = QPointF(wx - tool.cx, wy - tool.cy)
                return True
        return False

    def drag_to(self, wx: float, wy: float) -> bool:
        if not self._drag_tool:
            return False
        if self._drag_tool == "ruler":
            t = self.ruler
            if self._drag_part == "move":
                t.cx = wx - self._drag_offset.x()
                t.cy = wy - self._drag_offset.y()
            else:
                raw = math.degrees(math.atan2(wy - t.cy, wx - t.cx))
                if self._drag_part == "rotate_l":
                    raw += 180.0
                t.angle_deg = _snap_angle(raw)
        elif self._drag_tool == "protractor":
            t = self.protractor
            if self._drag_part == "move":
                t.cx = wx - self._drag_offset.x()
                t.cy = wy - self._drag_offset.y()
            elif self._drag_part == "rotate":
                t.angle_deg = _snap_angle(math.degrees(math.atan2(wy - t.cy, wx - t.cx)))
            elif self._drag_part == "ray":
                t.set_ray_from_world(wx, wy)
        elif self._drag_tool == "compass":
            t = self.compass
            if self._drag_part == "move":
                t.cx = wx - self._drag_offset.x()
                t.cy = wy - self._drag_offset.y()
            elif self._drag_part == "radius":
                t.set_radius_from_world(wx, wy)
        return True

    def end_drag(self) -> bool:
        was = bool(self._drag_tool)
        self._drag_tool = ""
        self._drag_part = ""
        return was

    def draw(self, p: QPainter) -> None:
        self.ruler.draw(p)
        self.protractor.draw(p)
        self.compass.draw(p)
