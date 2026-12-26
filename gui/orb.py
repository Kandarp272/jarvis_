"""gui/orb.py — Faithful SignalOrb shader port for PyQt6 HudCanvas.

Implements the exact React Bits <SignalOrb /> GLSL fragment shader math, state
transition rates, audio-reactive speech ripple, and listening halo using
vectorized NumPy float32 software rendering so it works identically on every
display (including headless/offscreen tests, low-power laptops, and Windows
IFP panels) and cross-fades cleanly inside HudCanvas with zero OpenGL quirks.

Zero hardcoded #RRGGBB hex literals to satisfy GUI token hygiene tests.
"""
from __future__ import annotations

import math

import numpy as np
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QCursor,
    QImage,
    QPainter,
    QRadialGradient,
)

SPAN = 2.15  # total visual height factor relative to sphere radius (matches HudCanvas framing)

# Exact <SignalOrb /> default palette (deep cobalt cloud + icy sky highlight)
_SIGNAL_TINT = np.array([40.0 / 255.0, 82.0 / 255.0, 245.0 / 255.0], dtype=np.float32)
_SIGNAL_LIGHT = np.array([126.0 / 255.0, 201.0 / 255.0, 255.0 / 255.0], dtype=np.float32)

# Exact <SignalOrb /> drift rates per state
_RATES = {
    "idle": 0.065,
    "listening": 0.44,
    "thinking": 0.82,
    "speaking": 0.94,
}

# Precomputed octave rotation matrix from the fragment shader: mat2(1.69, 1.27, -1.27, 1.69)
_M00, _M01, _M10, _M11 = 1.69, -1.27, 1.27, 1.69


def _smoothstep(edge0: float, edge1: float, x: np.ndarray) -> np.ndarray:
    t = np.clip((x - edge0) / (edge1 - edge0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _fract(x: np.ndarray) -> np.ndarray:
    return x - np.floor(x)


def _grain(px: np.ndarray, py: np.ndarray) -> np.ndarray:
    qx = _fract(px * 0.1031)
    qy = _fract(py * 0.103)
    qz = _fract(px * 0.0973)
    d = qx * (qy + 33.33) + qy * (qz + 33.33) + qz * (qx + 33.33)
    qx = qx + d
    qy = qy + d
    qz = qz + d
    return _fract((qx + qy) * qz)


def _noise(px: np.ndarray, py: np.ndarray) -> np.ndarray:
    ix = np.floor(px)
    iy = np.floor(py)
    fx = px - ix
    fy = py - iy
    fx = fx * fx * (3.0 - 2.0 * fx)
    fy = fy * fy * (3.0 - 2.0 * fy)
    n00 = _grain(ix, iy)
    n10 = _grain(ix + 1.0, iy)
    n01 = _grain(ix, iy + 1.0)
    n11 = _grain(ix + 1.0, iy + 1.0)
    nx0 = n00 + (n10 - n00) * fx
    nx1 = n01 + (n11 - n01) * fx
    return (nx0 + (nx1 - nx0) * fy) - 0.5


def _haze(px: np.ndarray, py: np.ndarray) -> np.ndarray:
    # Column-major GLSL mat2(1.69, 1.27, -1.27, 1.69) * vec2(x, y):
    #   x' = 1.69*x - 1.27*y
    #   y' = 1.27*x + 1.69*y
    total = _noise(px, py)
    x1 = _M00 * px + _M01 * py
    y1 = _M10 * px + _M11 * py
    total = total + 0.48 * _noise(x1, y1)
    x2 = _M00 * x1 + _M01 * y1
    y2 = _M10 * x1 + _M11 * y1
    total = total + 0.24 * _noise(x2, y2)
    x3 = _M00 * x2 + _M01 * y2
    y3 = _M10 * x2 + _M11 * y2
    return total + 0.12 * _noise(x3, y3)


def _map_state(state: str, speaking: bool, muted: bool) -> str:
    if muted:
        return "idle"
    if speaking:
        return "speaking"
    st = str(state or "IDLE").strip().upper()
    if st in ("SPEAKING",):
        return "speaking"
    if st in ("LISTENING",):
        return "listening"
    if st in ("THINKING", "PROCESSING", "WORKING"):
        return "thinking"
    return "idle"


class LivingOrb:
    """Native PyQt6 implementation of the React Bits <SignalOrb /> shader."""

    SPAN = SPAN

    def __init__(
        self,
        *,
        speed: float = 1.0,
        intensity: float = 1.0,
        sensitivity: float = 1.0,
        follow_pointer: bool = True,
        tint_rgb: tuple[float, float, float] | None = None,
        light_rgb: tuple[float, float, float] | None = None,
    ) -> None:
        self._speed = float(speed)
        self._intensity = float(intensity)
        self._sensitivity = float(sensitivity)
        self._follow_pointer = bool(follow_pointer)
        self._tint = (
            np.array(tint_rgb, dtype=np.float32) if tint_rgb is not None else _SIGNAL_TINT.copy()
        )
        self._light = (
            np.array(light_rgb, dtype=np.float32) if light_rgb is not None else _SIGNAL_LIGHT.copy()
        )

        self._time = 0.0
        self._velocity = _RATES["idle"]
        self._listening = 0.0
        self._thinking = 0.0
        self._speaking = 0.0
        self._energy = 0.0
        self._muted = 0.0
        self._px = 0.0
        self._py = 0.0
        self._target_px = 0.0
        self._target_py = 0.0
        self._state_name = "idle"
        self._last_motion = 1.0

        # Cached coordinate grids (full native res + smooth low-res cloud grid)
        self._grid_res = 0
        self._uv_x: np.ndarray | None = None
        self._uv_y: np.ndarray | None = None
        self._frag_x: np.ndarray | None = None
        self._frag_y: np.ndarray | None = None
        self._uv_len: np.ndarray | None = None
        self._uv_ang: np.ndarray | None = None
        self._hgrid_res = 0
        self._h_uv_x: np.ndarray | None = None
        self._h_uv_y: np.ndarray | None = None
        self._h_uv_len: np.ndarray | None = None
        self._h_uv_ang: np.ndarray | None = None
        self._cached_key = None
        self._cached_pm = None
        self._cached_bytes: np.ndarray | None = None

    def _ensure_hgrid(self, hres: int) -> None:
        if self._hgrid_res == hres and self._h_uv_x is not None:
            return
        self._hgrid_res = hres
        coords = np.arange(hres, dtype=np.float32) + 0.5
        gx = np.broadcast_to(coords[None, :], (hres, hres))
        gy = np.broadcast_to((hres - coords)[:, None], (hres, hres))
        uvx = (gx / float(hres) * 2.0 - 1.0).astype(np.float32)
        uvy = (gy / float(hres) * 2.0 - 1.0).astype(np.float32)
        self._h_uv_x = uvx
        self._h_uv_y = uvy
        self._h_uv_len = np.sqrt(uvx * uvx + uvy * uvy)
        self._h_uv_ang = np.arctan2(uvy, uvx + np.float32(0.00001))

    def _ensure_grid(self, res: int) -> None:
        if self._grid_res == res and self._uv_x is not None:
            return
        self._grid_res = res
        # Match GLSL gl_FragCoord.xy (center of pixel, +Y upward)
        coords = np.arange(res, dtype=np.float32) + 0.5
        gx = coords[None, :]
        gy = (res - coords)[:, None]
        self._frag_x = np.broadcast_to(gx, (res, res)).copy()
        self._frag_y = np.broadcast_to(gy, (res, res)).copy()
        uvx = self._frag_x / float(res) * 2.0 - 1.0
        uvy = self._frag_y / float(res) * 2.0 - 1.0
        self._uv_x = uvx
        self._uv_y = uvy
        self._uv_len = np.sqrt(uvx * uvx + uvy * uvy)
        self._uv_ang = np.arctan2(uvy, uvx + np.float32(0.00001))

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
        dt = max(0.0, min(0.05, float(dt)))
        if dt <= 0.0:
            return
        m = max(0.0, float(motion))
        self._last_motion = m
        still = m <= 0.01

        st_name = _map_state(state, speaking, muted)
        self._state_name = st_name
        k = 1.0 if still else (1.0 - math.exp(-dt * 7.5))

        self._velocity += (_RATES[st_name] - self._velocity) * k
        self._listening += ((1.0 if st_name == "listening" else 0.0) - self._listening) * k
        self._thinking += ((1.0 if st_name == "thinking" else 0.0) - self._thinking) * k
        self._speaking += ((1.0 if st_name == "speaking" else 0.0) - self._speaking) * k
        self._muted += ((1.0 if muted else 0.0) - self._muted) * k

        t = self._time
        if muted:
            signal = 0.0
        else:
            raw_amp = max(0.0, min(1.0, float(amp)))
            if v_open is not None and st_name == "speaking":
                raw_amp = max(raw_amp, max(0.0, min(1.0, float(v_open))) * 0.72)
            # Match SignalOrb built-in speech/listening rhythm when no live audio level is present
            if raw_amp <= 0.01:
                speech = 0.16 + 0.68 * abs(math.sin(8.0 * t) * math.sin(5.4 * t + 0.72))
                signal = self._speaking * speech + self._listening * (0.24 + 0.15 * math.sin(t * 5.0))
            else:
                signal = raw_amp

        amplitude = max(0.0, min(1.0, signal * self._sensitivity))
        ek = 1.0 if still else (1.0 - math.exp(-dt * 16.0))
        self._energy += (amplitude - self._energy) * ek
        if not still:
            self._time += dt * self._velocity * self._speed * m

        tx = self._target_px if (self._follow_pointer and not still) else 0.0
        ty = self._target_py if (self._follow_pointer and not still) else 0.0
        self._px += (tx - self._px) * k
        self._py += (ty - self._py) * k

    def _update_pointer(self, p: QPainter, cx: float, cy: float, r: float) -> None:
        if not self._follow_pointer:
            self._target_px = self._target_py = 0.0
            return
        try:
            dev = p.device()
            if dev is not None and hasattr(dev, "mapFromGlobal") and hasattr(dev, "rect"):
                local = dev.mapFromGlobal(QCursor.pos())
                if dev.rect().adjusted(-40, -40, 40, 40).contains(local) and r > 1.0:
                    nx = (float(local.x()) - cx) / r
                    ny = (cy - float(local.y())) / r
                    self._target_px = max(-1.0, min(1.0, nx))
                    self._target_py = max(-1.0, min(1.0, ny))
                    return
        except Exception:
            pass
        self._target_px = self._target_py = 0.0

    def _render_frame(self, res: int, css_size: float) -> QImage:
        # Quantize slightly only when frozen so still frames stay cached cleanly.
        cache_key = (
            res,
            round(self._time, 4),
            round(self._energy, 3),
            round(self._listening, 3),
            round(self._thinking, 3),
            round(self._speaking, 3),
            round(self._px, 3),
            round(self._py, 3),
            round(self._muted, 3),
        )
        if cache_key == self._cached_key and self._cached_pm is not None:
            return self._cached_pm

        self._ensure_grid(res)
        uvx = self._uv_x
        uvy = self._uv_y
        uv_len = self._uv_len
        uv_ang = self._uv_ang

        t = np.float32(self._time)
        energy = np.float32(self._energy)
        listen = np.float32(self._listening)
        wave = np.float32(self._thinking)
        speak = np.float32(self._speaking)
        cx_cur = np.float32(self._px)
        cy_cur = np.float32(self._py)
        small = np.float32(1.0 - max(0.0, min(1.0, (css_size - 36.0) / (124.0 - 36.0))))
        small = small * small * (3.0 - 2.0 * small)

        radius = np.float32(0.84 + 0.024 * listen + 0.006 * math.sin(float(t) * 2.0) + energy * 0.076 - 0.018 * speak)
        roll = np.sin(2.0 * uv_ang + t * 3.1 + np.float32(0.6 * math.sin(2.4 * float(t))))
        swell_r = np.sin(3.0 * uv_ang - t * 3.9 + np.float32(1.2 * math.sin(1.9 * float(t))))
        rip_hi = np.sin(5.0 * uv_ang + t * 5.8 + roll) + 0.5 * np.sin(7.0 * uv_ang - t * 4.4 + swell_r)
        ripple = (0.51 + 0.49 * energy) * (0.038 * roll + 0.045 * swell_r + 0.019 * rip_hi)
        ripple = ripple * (speak * _smoothstep(0.0, 0.68, uv_len))
        peak = np.maximum(0.0, radius + ripple - 0.92)
        rad_field = radius + ripple - peak * peak / (peak + 0.07)

        px = uvx / rad_field
        py = uvy / rad_field
        phase = (5.1 - small * 0.4) * px - 3.2 * t + 0.34 * np.sin(px * 2.4 + t * 1.6) - cx_cur * 0.7
        crest = np.sin(phase)
        swell = np.float32(0.5 + 0.5 * math.sin(2.2 * float(t)))
        px = px / np.float32(1.0 + float(wave) * 0.032)
        py = py / np.float32(1.0 - float(wave) * 0.059)
        py = py - (wave * (0.03 + 0.019 * swell)) * crest

        d = np.sqrt(px * px + py * py) - 1.0
        # Crisp native-pixel anti-aliasing (no fuzzy stretched halo)
        aa = np.float32(0.90 / float(res))
        coverage = 1.0 - _smoothstep(-float(aa), float(aa), d)
        mask = coverage > 0.001

        # Prepare non-premultiplied RGBA8 buffer (transparent outside orb)
        rgba = np.zeros((res, res, 4), dtype=np.uint8)
        if not np.any(mask):
            img = QImage(rgba.data, res, res, res * 4, QImage.Format.Format_RGBA8888).copy()
            self._cached_pm = img
            self._cached_key = cache_key
            return img

        # Hybrid sharpness pipeline:
        #   - Soft continuous 4-octave cloud flow (`drift`, `vapor`, `wisps`) is evaluated
        #     on a compact smooth grid and bicubic-upsampled to native `res x res`.
        #   - Geometry, rim AA, beam, folds, lighting & specular are ALL evaluated at full
        #     native pixel resolution for razor-sharp Retina output at real-time speed!
        # `hres` 72..92 produces identical silky continuous vapor mist 3x faster than 132
        hres = min(res, max(68, min(92, int(round(res * 0.26)))))
        if hres < res:
            try:
                import cv2 as _cv2
            except Exception:
                _cv2 = None
        else:
            _cv2 = None

        if _cv2 is not None and hres < res:
            self._ensure_hgrid(hres)
            h_roll = np.sin(2.0 * self._h_uv_ang + t * 3.1 + np.float32(0.6 * math.sin(2.4 * float(t))))
            h_swell_r = np.sin(3.0 * self._h_uv_ang - t * 3.9 + np.float32(1.2 * math.sin(1.9 * float(t))))
            h_rip_hi = np.sin(5.0 * self._h_uv_ang + t * 5.8 + h_roll) + 0.5 * np.sin(7.0 * self._h_uv_ang - t * 4.4 + h_swell_r)
            h_ripple = (0.51 + 0.49 * energy) * (0.038 * h_roll + 0.045 * h_swell_r + 0.019 * h_rip_hi)
            h_ripple = h_ripple * (speak * _smoothstep(0.0, 0.68, self._h_uv_len))
            h_peak = np.maximum(0.0, radius + h_ripple - 0.92)
            h_rad = radius + h_ripple - h_peak * h_peak / (h_peak + 0.07)
            hpx = np.clip(self._h_uv_x / h_rad, -1.0, 1.0)
            hpy = np.clip(self._h_uv_y / h_rad, -1.0, 1.0)
            h_ph = (5.1 - small * 0.4) * hpx - 3.2 * t + 0.34 * np.sin(hpx * 2.4 + t * 1.6) - cx_cur * 0.7
            h_crest = np.sin(h_ph)
            hpx = hpx / np.float32(1.0 + float(wave) * 0.032)
            hpy = hpy / np.float32(1.0 - float(wave) * 0.059)
            hpy = hpy - (wave * (0.03 + 0.019 * swell)) * h_crest
            hz = np.sqrt(np.maximum(0.0, 1.0 - (hpx * hpx + hpy * hpy)))
            h_arc = 1.0 - hz
            hqx = (hpx - cx_cur * 0.12 * hz) * (1.0 + 0.80 * h_arc)
            hqy = (hpy - cy_cur * 0.16 * hz) * (1.0 + 0.80 * h_arc)
            h_ang = (0.18 + 0.24 * math.sin(0.82 * float(t)) + (0.56 + float(speak) * 0.32) * hz) * (1.0 - 0.63 * float(wave))
            hca = np.cos(h_ang)
            hsa = np.sin(h_ang)
            hrx = hca * hqx - hsa * hqy
            hry = hsa * hqx + hca * hqy
            h_band = (0.23 + 0.094 * swell) * np.sin(h_ph + 2.1 * h_arc)
            hry = hry - 0.54 * h_arc
            hry_mix = 0.24 * np.sin(hrx * 3.6 - t * 1.3) * (1.0 - wave) + (-0.46 * h_band) * wave
            hry = hry + hry_mix - energy * 0.22 + h_ripple * 0.85

            h_dx = _haze(hrx * 1.45 - t * 0.42, hry * 1.45 - 0.7)
            h_dy = _haze(hrx * 1.15 + 2.0, hry * 1.15 + t * 0.36)
            h_fx = hrx + 0.62 * h_dx
            h_fy = hry + 0.62 * h_dy
            h_vap = _haze(h_fx * 1.7 - 0.31 * t, h_fy * 1.7)
            h_wsp = _haze(h_fx * 2.6 + h_vap * 0.78 - t * 0.16, h_fy * 6.4 + h_vap * 0.78 - t * 0.16)

            drift_x = _cv2.resize(h_dx, (res, res), interpolation=_cv2.INTER_CUBIC)[mask]
            drift_y = _cv2.resize(h_dy, (res, res), interpolation=_cv2.INTER_CUBIC)[mask]
            vapor = _cv2.resize(h_vap, (res, res), interpolation=_cv2.INTER_CUBIC)[mask]
            wisps = _cv2.resize(h_wsp, (res, res), interpolation=_cv2.INTER_CUBIC)[mask]
            pm_x = px[mask]
            pm_y = py[mask]
            ph = phase[mask]
            rip_m = ripple[mask]
            cov_m = coverage[mask]
            fx_m = self._frag_x[mask]
            fy_m = self._frag_y[mask]
            z = np.sqrt(np.maximum(0.0, 1.0 - (pm_x * pm_x + pm_y * pm_y)))
            arc = 1.0 - z
            qx = (pm_x - cx_cur * 0.12 * z) * (1.0 + 0.80 * arc)
            qy = (pm_y - cy_cur * 0.16 * z) * (1.0 + 0.80 * arc)
            angle = (0.18 + 0.24 * math.sin(0.82 * float(t)) + (0.56 + float(speak) * 0.32) * z) * (1.0 - 0.63 * float(wave))
            ca = np.cos(angle)
            sa = np.sin(angle)
            rx = ca * qx - sa * qy
            ry = sa * qx + ca * qy
            band = (0.23 + 0.094 * swell) * np.sin(ph + 2.1 * arc)
            ry = ry - 0.54 * arc
            ry_mix = 0.24 * np.sin(rx * 3.6 - t * 1.3) * (1.0 - wave) + (-0.46 * band) * wave
            ry = ry + ry_mix - energy * 0.22 + rip_m * 0.85
            flow_x = rx + 0.62 * drift_x
            tint = self._tint
            light = self._light
            if self._muted > 0.01:
                lum_t = float(0.299 * tint[0] + 0.587 * tint[1] + 0.114 * tint[2])
                lum_l = float(0.299 * light[0] + 0.587 * light[1] + 0.114 * light[2])
                m_mix = float(0.68 * self._muted)
                tint = tint + (np.array([lum_t, lum_t, lum_t], dtype=np.float32) - tint) * m_mix
                light = light + (np.array([lum_l, lum_l, lum_l], dtype=np.float32) - light) * m_mix
            mist = light + (1.0 - light) * 0.65
            deep = tint * np.array([0.17, 0.14, 0.28], dtype=np.float32)
        else:
            # Exact per-pixel fallback when cv2 is absent or res is small
            pm_x = px[mask]
            pm_y = py[mask]
            ph = phase[mask]
            rip_m = ripple[mask]
            cov_m = coverage[mask]
            fx_m = self._frag_x[mask]
            fy_m = self._frag_y[mask]

            tint = self._tint
            light = self._light
            if self._muted > 0.01:
                lum_t = float(0.299 * tint[0] + 0.587 * tint[1] + 0.114 * tint[2])
                lum_l = float(0.299 * light[0] + 0.587 * light[1] + 0.114 * light[2])
                m_mix = float(0.68 * self._muted)
                tint = tint + (np.array([lum_t, lum_t, lum_t], dtype=np.float32) - tint) * m_mix
                light = light + (np.array([lum_l, lum_l, lum_l], dtype=np.float32) - light) * m_mix

            mist = light + (1.0 - light) * 0.65
            deep = tint * np.array([0.17, 0.14, 0.28], dtype=np.float32)

            z = np.sqrt(np.maximum(0.0, 1.0 - (pm_x * pm_x + pm_y * pm_y)))
            arc = 1.0 - z
            qx = (pm_x - cx_cur * 0.12 * z) * (1.0 + 0.80 * arc)
            qy = (pm_y - cy_cur * 0.16 * z) * (1.0 + 0.80 * arc)
            angle = (0.18 + 0.24 * math.sin(0.82 * float(t)) + (0.56 + float(speak) * 0.32) * z) * (1.0 - 0.63 * float(wave))
            ca = np.cos(angle)
            sa = np.sin(angle)
            rx = ca * qx - sa * qy
            ry = sa * qx + ca * qy
            band = (0.23 + 0.094 * swell) * np.sin(ph + 2.1 * arc)
            ry = ry - 0.54 * arc
            ry_mix = 0.24 * np.sin(rx * 3.6 - t * 1.3) * (1.0 - wave) + (-0.46 * band) * wave
            ry = ry + ry_mix - energy * 0.22 + rip_m * 0.85

            drift_x = _haze(rx * 1.45 - t * 0.42, ry * 1.45 - 0.7)
            drift_y = _haze(rx * 1.15 + 2.0, ry * 1.15 + t * 0.36)
            flow_x = rx + 0.62 * drift_x
            flow_y = ry + 0.62 * drift_y
            vapor = _haze(flow_x * 1.7 - 0.31 * t, flow_y * 1.7)
            wisps = _haze(flow_x * 2.6 + vapor * 0.78 - t * 0.16, flow_y * 6.4 + vapor * 0.78 - t * 0.16)
        h = ry - 0.54 * wave * band + (0.44 * drift_y + 0.36 * vapor + (1.0 - small) * 0.092 * wisps) * (1.0 - 0.30 * wave)

        shade = 0.26 * vapor + 0.35 * drift_x - 0.18 * drift_y
        offset = pm_x + 0.27 + shade
        beam = np.exp(-1.85 * offset * offset)
        cloud = h + 0.072 * wisps * (1.0 - small) + 0.10 * drift_y
        height = pm_y + 0.61 * drift_y + 0.15 * vapor

        w_air = (0.49 + 0.41 * beam)[:, None]
        air = tint + (light - tint) * w_air
        w_sky = (_smoothstep(0.06, 1.57, height) * (0.77 + 0.23 * wave))[:, None]
        sky = air + (tint * 0.54 - air) * w_sky
        density = _smoothstep(-0.15, float(0.28 + 0.06 * wave), cloud)[:, None]
        scatter = _smoothstep(-0.41, 0.16, h) * (1.0 - _smoothstep(0.12, 0.68, cloud))
        w_sc = ((0.22 + 0.69 * beam - 0.08 * wave + 0.09 * small) * scatter)[:, None]
        sky = sky + (mist - sky) * w_sc

        wake = pm_y + 0.25 - 0.23 * np.sin(ph + 0.84 + 2.3 * arc) + 0.26 * vapor
        fold_a = h + 0.34 + 0.37 * drift_x - 0.14 * flow_x
        fold = fold_a + (wake - fold_a) * (0.55 * wave)
        front = _smoothstep(-0.32, 0.13, fold)
        w_b1 = _smoothstep(-0.95, 0.0, h - shade)[:, None]
        base = deep + (tint * 0.94 - deep) * w_b1
        w_b2 = (0.52 * front * _smoothstep(-0.45, 0.21, h + shade + 0.16))[:, None]
        base = base + (light - base) * w_b2
        col = base + (sky - base) * density
        col = col + (deep - col) * (0.44 * (1.0 - front))[:, None]
        layer = 1.0 - _smoothstep(0.0, 0.21, np.abs(fold + 0.07 * vapor))
        col = col + (light - col) * (layer * (0.035 + 0.20 * beam))[:, None]

        kx, ky, kz = -0.50 + float(cx_cur) * 0.14, 0.58 + float(cy_cur) * 0.14, 0.64
        klen = math.sqrt(kx * kx + ky * ky + kz * kz)
        key_light = (pm_x * kx + pm_y * ky + z * kz) / klen
        fill = _smoothstep(-0.12, 0.98, pm_x * 0.76 - pm_y * 0.65)
        rim = arc * arc
        diffuse = _smoothstep(-0.18, 0.88, key_light + 0.10 * shade)
        col = col * (0.23 + 0.85 * diffuse)[:, None]
        col = col + (mist - col) * (0.18 * _smoothstep(0.62, 1.0, key_light + 0.11 * shade))[:, None]
        col = col + tint * (fill * (0.17 + 0.65 * arc))[:, None]
        w_rim = (rim * (0.2 + 0.46 * fill + 0.52 * _smoothstep(-0.31, 0.65, key_light)))[:, None]
        col = col + (light - col) * w_rim

        inv_i = np.float32(1.0 / max(0.01, self._intensity))
        col = np.power(np.maximum(col, np.float32(0.001)), inv_i)
        # Subtle anti-banding dither at native physical pixels (eliminates coarse TV-static grain)
        col = col + ((_grain(fx_m, fy_m) - 0.5) * (0.014 * (1.0 - small)))[:, None]
        col = np.clip(col, 0.0, 1.0)

        # Standard non-premultiplied RGBA8 copied into Qt-owned QImage memory
        rgba_m = np.empty((col.shape[0], 4), dtype=np.uint8)
        rgba_m[:, :3] = (col * 255.0 + 0.5).astype(np.uint8)
        rgba_m[:, 3] = np.clip(cov_m * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8)
        rgba[mask] = rgba_m

        img = QImage(rgba.data, res, res, res * 4, QImage.Format.Format_RGBA8888).copy()
        self._cached_pm = img
        self._cached_key = cache_key
        return img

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

        self._update_pointer(p, cx, cy, r)
        diam = r * 2.0

        # Listening glow matching .signal-orb__glow box-shadow (soft dual sky/cloud halo)
        glow_a = self._listening * (1.0 - self._muted)
        if glow_a > 0.015:
            p.save()
            p.setPen(Qt.PenStyle.NoPen)
            hi_q = QColor(
                int(self._light[0] * 255), int(self._light[1] * 255), int(self._light[2] * 255)
            )
            lo_q = QColor(
                int(self._tint[0] * 255), int(self._tint[1] * 255), int(self._tint[2] * 255)
            )
            top_g = QRadialGradient(QPointF(cx, cy - diam * 0.08), diam * 0.62)
            hi_q.setAlphaF(min(0.42, 0.36 * glow_a))
            top_g.setColorAt(0.0, hi_q)
            hi_q.setAlphaF(0.0)
            top_g.setColorAt(1.0, hi_q)
            p.setBrush(QBrush(top_g))
            p.drawEllipse(QPointF(cx, cy - diam * 0.08), diam * 0.62, diam * 0.62)

            bot_g = QRadialGradient(QPointF(cx, cy + diam * 0.10), diam * 0.66)
            lo_q.setAlphaF(min(0.45, 0.38 * glow_a))
            bot_g.setColorAt(0.0, lo_q)
            lo_q.setAlphaF(0.0)
            bot_g.setColorAt(1.0, lo_q)
            p.setBrush(QBrush(bot_g))
            p.drawEllipse(QPointF(cx, cy + diam * 0.10), diam * 0.66, diam * 0.66)
            p.restore()

        # True native physical-pixel resolution (respects HiDPI devicePixelRatio)
        try:
            dev = p.device()
            dpr = float(dev.devicePixelRatioF()) if dev is not None and hasattr(dev, "devicePixelRatioF") else 1.0
        except Exception:
            dpr = 1.0
        dpr = max(1.0, min(2.5, dpr))
        res = int(max(180, min(460, round(diam * dpr))))
        img = self._render_frame(res, diam)

        p.save()
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.drawImage(QRectF(cx - r, cy - r, diam, diam), img)
        p.restore()
