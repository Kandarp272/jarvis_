"""gui/orb.py — Fluid, matte-luminous liquid orb (zero glass/specular shine).

Software-rendered with layered QPainter gradients and a cached ambient halo so
it moves smoothly at 60 FPS even on low-power CPUs without OpenGL or browser overhead.
Supports dark and light themes with zero hardcoded hex literals.
"""
from __future__ import annotations

import math

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)

SPAN = 2.15  # total visual height factor relative to sphere radius (matches HudCanvas framing)


def _mix(a: QColor, b: QColor, t: float, alpha: float = 1.0) -> QColor:
    t = max(0.0, min(1.0, t))
    return QColor(
        int(a.red() + (b.red() - a.red()) * t),
        int(a.green() + (b.green() - a.green()) * t),
        int(a.blue() + (b.blue() - a.blue()) * t),
        int(max(0.0, min(1.0, alpha)) * 255),
    )


def _rgba(c: QColor, alpha: float) -> QColor:
    return QColor(c.red(), c.green(), c.blue(), int(max(0.0, min(1.0, alpha)) * 255))


class LivingOrb:
    """State- and audio-reactive organic liquid orb with damped spring dynamics."""

    SPAN = SPAN

    def __init__(self) -> None:
        self._phase = 0.0
        self._swirl = 0.0
        self._amp = 0.0
        self._amp_vel = 0.0
        self._energy = 0.0
        self._v_open = 0.0
        self._radius_mod = 1.0
        self._radius_vel = 0.0
        self._thinking = 0.0
        self._listening = 0.0
        self._speaking = 0.0
        self._muted = 0.0
        self._err = 0.0
        self._aura_key = None
        self._aura_pm: QPixmap | None = None
        # Precomputed unit angles for the liquid morphing silhouette.
        self._n = 72
        self._angles = [i * (math.tau / self._n) for i in range(self._n)]
        self._cos = [math.cos(a) for a in self._angles]
        self._sin = [math.sin(a) for a in self._angles]

    def step(
        self,
        dt: float,
        amp: float = 0.0,
        *,
        speaking: bool = False,
        muted: bool = False,
        state: str = "IDLE",
        v_open: float | None = None,
        motion: float = 1.0,
    ) -> None:
        dt = max(0.0, min(0.08, float(dt)))
        if dt <= 0.0:
            return
        m = max(0.0, float(motion))

        # Critically damped spring for smooth, liquid audio amplitude (no steppiness).
        target_amp = 0.0 if muted else max(0.0, min(1.0, float(amp)))
        if v_open is not None and speaking and not muted:
            target_open = max(0.0, min(1.0, float(v_open)))
        else:
            target_open = target_amp * (0.85 if speaking else 0.45)
        k_amp = 130.0 if target_amp > self._amp else 64.0
        d_amp = 2.0 * math.sqrt(k_amp) * 0.86
        self._amp_vel += (k_amp * (target_amp - self._amp) - d_amp * self._amp_vel) * dt
        self._amp = max(0.0, min(1.2, self._amp + self._amp_vel * dt))
        self._v_open += (target_open - self._v_open) * min(1.0, dt * 13.0)

        # Smoothly blend state weights so transitions melt into each other.
        st = str(state or "IDLE").upper()
        t_spk = 1.0 if (speaking and not muted) else 0.0
        t_lst = 1.0 if (st == "LISTENING" and not muted and not speaking) else 0.0
        t_thk = 1.0 if (st in ("THINKING", "PROCESSING") and not muted) else 0.0
        t_mut = 1.0 if muted else 0.0
        t_err = 1.0 if (st in ("ERROR", "DISCONNECTED", "OFFLINE") and not muted) else 0.0
        rate = min(1.0, dt * 5.0)
        self._speaking += (t_spk - self._speaking) * rate
        self._listening += (t_lst - self._listening) * rate
        self._thinking += (t_thk - self._thinking) * rate
        self._muted += (t_mut - self._muted) * rate
        self._err += (t_err - self._err) * rate

        # Energy controls liquid drift velocity and breathing amplitude.
        target_e = 0.08 if muted else (
            0.24
            + 0.28 * self._listening
            + 0.44 * self._thinking
            + 0.52 * self._speaking
            + 0.68 * self._amp
        )
        self._energy += (target_e - self._energy) * min(1.0, dt * 4.2)

        # Integrated phases so state switches never jump.
        eff_m = m if m > 0.0 else 0.15
        self._phase += dt * eff_m * (0.90 + 1.50 * self._energy)
        self._swirl += dt * eff_m * (0.52 + 1.40 * self._thinking + 0.90 * self._speaking + 0.46 * self._listening)

        # Soft spring-driven breathing + vocal swell.
        breath = math.sin(self._phase * 0.92) * (0.022 if not muted else 0.005) * eff_m
        target_r = 1.0 + breath + 0.050 * self._listening * 0.5 + 0.095 * (self._amp * 0.7 + self._v_open * 0.3)
        k_r = 110.0
        d_r = 2.0 * math.sqrt(k_r) * 0.80
        self._radius_vel += (k_r * (target_r - self._radius_mod) - d_r * self._radius_vel) * dt
        self._radius_mod = max(0.88, min(1.16, self._radius_mod + self._radius_vel * dt))

    def _aura(self, ar: int, core: QColor, edge: QColor, bg: QColor, energy_q: int) -> QPixmap:
        light = bg.lightness() > 140
        ar = max(16, int(round(ar / 4.0) * 4))
        key = (ar, core.rgb(), edge.rgb(), bg.rgb(), energy_q, light)
        if key == self._aura_key and self._aura_pm is not None:
            return self._aura_pm
        size = ar * 2 + 2
        pm = QPixmap(size, size)
        pm.fill(bg)
        ap = QPainter(pm)
        if ap.isActive():
            ap.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            e = energy_q / 12.0
            c = size / 2.0
            g = QRadialGradient(c, c, ar)
            if light:
                g.setColorAt(0.0, _rgba(core, 0.16 + 0.10 * e))
                g.setColorAt(0.45, _rgba(edge, 0.08 + 0.06 * e))
                g.setColorAt(1.0, _rgba(bg, 0.0))
            else:
                g.setColorAt(0.0, _rgba(core, 0.24 + 0.16 * e))
                g.setColorAt(0.46, _rgba(edge, 0.11 + 0.08 * e))
                g.setColorAt(1.0, _rgba(bg, 0.0))
            ap.setPen(Qt.PenStyle.NoPen)
            ap.setBrush(QBrush(g))
            ap.drawRect(0, 0, size, size)
            ap.end()
        self._aura_key = key
        self._aura_pm = pm
        return pm

    def _blob_path(self, cx: float, cy: float, r: float, motion: float) -> QPainterPath:
        """Build a closed organic liquid contour using smooth multi-harmonic waves."""
        p_t = self._phase
        amp = self._amp
        deform = (0.024 + 0.056 * amp + 0.028 * self._speaking * self._v_open + 0.018 * self._listening) * (
            1.0 - 0.82 * self._muted
        )
        if motion <= 0.0:
            deform *= 0.35
        n = self._n
        ang = self._angles
        cs = self._cos
        sn = self._sin
        pts = []
        sw = self._swirl
        for i in range(n):
            a = ang[i]
            w = (
                0.46 * math.sin(a * 2.0 + sw * 0.95)
                + 0.32 * math.sin(a * 3.0 - p_t * 1.18)
                + 0.22 * math.sin(a * 5.0 + p_t * 1.70)
            )
            rad = r * (1.0 + deform * w)
            pts.append(QPointF(cx + cs[i] * rad, cy + sn[i] * rad))
        path = QPainterPath()
        m0 = QPointF((pts[-1].x() + pts[0].x()) * 0.5, (pts[-1].y() + pts[0].y()) * 0.5)
        path.moveTo(m0)
        for i in range(n):
            nxt = pts[(i + 1) % n]
            mid = QPointF((pts[i].x() + nxt.x()) * 0.5, (pts[i].y() + nxt.y()) * 0.5)
            path.quadTo(pts[i], mid)
        path.closeSubpath()
        return path

    def paint(
        self,
        p: QPainter,
        cx: float,
        cy: float,
        r: float,
        primary: QColor,
        accent: QColor,
        bg: QColor,
        hi: QColor | None = None,
        sec: QColor | None = None,
        motion: float = 1.0,
    ) -> None:
        if r < 6.0 or not p.isActive():
            return

        light = bg.lightness() > 140
        hi_c = hi if hi is not None else (_mix(primary, QColor(255, 255, 255), 0.50) if not light else _mix(primary, bg, 0.25))
        sec_c = sec if sec is not None else _mix(primary, accent, 0.55)

        # Harmonized matte-luminous liquid palette blended smoothly by state weights.
        core = _mix(primary, accent, 0.28 + 0.52 * self._speaking + 0.35 * self._listening)
        core = _mix(core, hi_c, 0.18 * self._thinking)
        lobe_a = _mix(hi_c, accent, 0.42 + 0.30 * self._listening)
        lobe_b = _mix(sec_c, primary, 0.45)
        lobe_c = _mix(accent, hi_c, 0.28 + 0.42 * self._amp)
        if self._muted > 0.01:
            grey = _mix(bg, primary, 0.28 if light else 0.34)
            core = _mix(core, grey, 0.72 * self._muted)
            lobe_a = _mix(lobe_a, grey, 0.72 * self._muted)
            lobe_b = _mix(lobe_b, grey, 0.72 * self._muted)
            lobe_c = _mix(lobe_c, grey, 0.72 * self._muted)

        rad = r * self._radius_mod

        # 1) Cached soft ambient aura, clamped inside widget bounds (zero clipped edge).
        eq = int(max(0, min(12, round(self._energy * 12))))
        bounds = p.window()
        max_ar = min(
            rad * 1.85,
            cx - bounds.left() - 2.0,
            bounds.right() - cx - 2.0,
            cy - bounds.top() - 2.0,
            bounds.bottom() - cy - 2.0,
        )
        if max_ar > 18.0:
            pm = self._aura(int(max_ar), core, lobe_b, bg, eq)
            p.drawPixmap(int(round(cx - pm.width() / 2.0)), int(round(cy - pm.height() / 2.0)), pm)

        # 2) Subtle drifting processing arcs outside the liquid contour.
        if self._thinking > 0.03:
            p.save()
            p.setBrush(Qt.BrushStyle.NoBrush)
            orb_r = rad * (1.13 + 0.025 * math.sin(self._phase * 2.0))
            base_deg = math.degrees(self._swirl * 1.45)
            for k, span, alpha in ((0, 74, 0.46), (1, 46, 0.26)):
                pen = QPen(_rgba(hi_c if k == 0 else accent, alpha * self._thinking), max(2.0, r * 0.020))
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                p.setPen(pen)
                p.drawArc(
                    QRectF(cx - orb_r, cy - orb_r, orb_r * 2.0, orb_r * 2.0),
                    int((base_deg + k * 185.0) * 16),
                    int(span * 16),
                )
            p.restore()

        # 3) Pure matte-luminous liquid body (NO specular hotspot, NO glass arc, NO hard rim).
        blob = self._blob_path(cx, cy, rad, motion)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setClipPath(blob)

        # Subtle harmonic hue shifts for rich velvety fluid depth.
        hue = primary.hueF()
        if hue < 0.0:
            hue = 0.60
        sat = max(0.32, min(0.72, primary.saturationF() + 0.18))
        irid_a = QColor.fromHsvF((hue + 0.08) % 1.0, sat * 0.88, 0.90 if not light else 0.70)
        irid_b = QColor.fromHsvF((hue - 0.06) % 1.0, sat * 0.86, 0.78 if not light else 0.60)
        lobe_a = _mix(lobe_a, irid_a, 0.40 * (1.0 - self._muted))
        lobe_b = _mix(lobe_b, irid_b, 0.36 * (1.0 - self._muted))

        # Deep matte velvet fluid base (smooth radial falloff with no glassy bounce).
        sw = self._swirl
        pt = self._phase
        drift_x = math.cos(sw * 0.42) * rad * 0.14
        drift_y = math.sin(pt * 0.46) * rad * 0.14
        base_g = QRadialGradient(cx + drift_x, cy + drift_y, rad * 1.18)
        if light:
            base_g.setColorAt(0.0, _mix(core, hi_c, 0.28))
            base_g.setColorAt(0.50, _mix(core, lobe_b, 0.48))
            base_g.setColorAt(0.86, _mix(lobe_b, irid_b, 0.55))
            base_g.setColorAt(1.0, _mix(bg, irid_b, 0.72))
        else:
            base_g.setColorAt(0.0, _mix(core, hi_c, 0.24))
            base_g.setColorAt(0.44, _mix(core, lobe_b, 0.58))
            base_g.setColorAt(0.82, _mix(bg, lobe_b, 0.52))
            base_g.setColorAt(1.0, _mix(bg, irid_b, 0.34))
        p.fillPath(blob, QBrush(base_g))

        # Broad counter-flowing liquid color clouds (soft matte turbulence).
        lobes = (
            (math.cos(sw * 0.72) * 0.38, math.sin(sw * 0.64) * 0.34, 0.90 + 0.14 * self._amp, lobe_a, 0.68 if not light else 0.56),
            (math.cos(-sw * 0.58 + 2.2) * 0.42, math.sin(-sw * 0.75 + 2.2) * 0.36, 0.86 + 0.12 * self._amp, lobe_b, 0.64 if not light else 0.52),
            (math.cos(pt * 0.90 + 4.1) * 0.30, math.sin(pt * 0.80 + 4.1) * 0.32, 0.78 + 0.18 * self._v_open, lobe_c, 0.54 if not light else 0.44),
        )
        p.setPen(Qt.PenStyle.NoPen)
        for ox, oy, lr, col, a in lobes:
            lx = cx + ox * rad
            ly = cy + oy * rad
            lrad = rad * lr
            lg = QRadialGradient(lx, ly, lrad)
            lg.setColorAt(0.0, _rgba(col, a * (0.88 + 0.22 * self._amp)))
            lg.setColorAt(0.48, _rgba(col, a * 0.38))
            lg.setColorAt(1.0, _rgba(col, 0.0))
            p.setBrush(QBrush(lg))
            p.drawEllipse(QPointF(lx, ly), lrad, lrad)

        # Wide velvety liquid drift bands (no crisp plastic lines).
        p.setBrush(Qt.BrushStyle.NoBrush)
        for k in range(2):
            phase_k = sw * (0.84 + k * 0.30) + k * 2.45
            ry = rad * (0.18 + 0.14 * k + 0.12 * self._amp)
            ribbon = QPainterPath()
            steps = 28
            for i in range(steps + 1):
                u = (i / steps) * 2.0 - 1.0
                rx = cx + u * rad * 1.15
                env = max(0.0, 1.0 - u * u) ** 1.15
                yy = cy + math.sin(u * 2.3 + phase_k) * ry * env + (k - 0.5) * rad * 0.18
                if i == 0:
                    ribbon.moveTo(rx, yy)
                else:
                    ribbon.lineTo(rx, yy)
            r_col = hi_c if k == 0 else lobe_a
            base_a = (0.16 + 0.16 * self._speaking + 0.12 * self._listening) * (1.0 - 0.68 * self._muted)
            w_band = max(10.0, rad * (0.28 - k * 0.05) * (1.0 + 0.35 * self._amp))
            p.setPen(QPen(_rgba(r_col, base_a), w_band, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawPath(ribbon)

        # Gentle deep inner breath core (matte luminous glow, not specular white).
        core_r = rad * (0.48 + 0.22 * self._amp + 0.10 * self._v_open)
        cg = QRadialGradient(cx, cy, core_r)
        cg.setColorAt(0.0, _rgba(lobe_c, (0.26 + 0.26 * self._amp) * (1.0 - 0.68 * self._muted)))
        cg.setColorAt(0.60, _rgba(core, 0.10 + 0.12 * self._amp))
        cg.setColorAt(1.0, _rgba(core, 0.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(cg))
        p.drawEllipse(QPointF(cx, cy), core_r, core_r)

        p.restore()
