"""gui/hud.py — The centre of the HUD: the avatar or the reactor core, the state line and the waveform.

Split out of ui.py in Mark LVII; behaviour unchanged."""
from __future__ import annotations

import json
import math
import os
import platform
import random
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil

from PyQt6.QtCore import (
    QEasingCurve, QLineF, QMimeData, QObject, QParallelAnimationGroup, QPointF,
    QPoint, QPropertyAnimation, QRect, QRectF, QSize, QSizeF, Qt, QTimer,
    QUrl, QVariantAnimation, pyqtSignal,
)
from PyQt6.QtGui import (
    QBrush, QColor, QConicalGradient, QDragEnterEvent, QDropEvent, QFont,
    QFontDatabase, QKeySequence, QLinearGradient, QPainter, QPainterPath,
    QPen, QPixmap, QPolygonF, QRadialGradient, QShortcut,
)
from PyQt6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QMainWindow, QPushButton, QScrollArea, QSizePolicy, QSplitter,
    QGraphicsScene, QGraphicsView, QGraphicsPixmapItem,
    QStackedWidget, QTextEdit, QVBoxLayout, QWidget, QProgressBar, QSlider,
)

from gui.theme import (
    C,
    HoloAvatar,
    qcol,
)

from gui.style import blend, chamfer, elide_caption, px_font, serif_font, with_alpha

try:
    from gui.reactor import Reactor3D
except Exception:      # pragma: no cover — the classic core still draws
    Reactor3D = None

try:
    from gui.orb import LivingOrb
except Exception:      # pragma: no cover
    LivingOrb = None


class StageWell(QFrame):
    """Borderless avatar stage sitting directly on `C.BG`. Holds the
    HUD/camera/video stack and optional compact bottom status strip."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("StageWell")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(0)

    def add_stage(self, widget: QWidget) -> None:
        self._lay.addWidget(widget, 1)

    def add_bottom(self, widget: QWidget) -> None:
        """A small centred strip under the stage (the interactive state pill)."""
        row = QHBoxLayout()
        row.setContentsMargins(0, 2, 0, 6)
        row.setSpacing(0)
        row.addStretch(1)
        row.addWidget(widget)
        row.addStretch(1)
        self._lay.addLayout(row)

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.fillRect(self.rect(), qcol(C.BG))
        p.end()


class HudCanvas(QWidget):
    def __init__(self, face_path: str, assistant_name: str = "VERIDIC 1.0", parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setMinimumSize(120, 120)
        self.face_height = 320
        self._size_animation = QVariantAnimation(self)
        self._size_animation.setDuration(350)
        self._size_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._size_animation.valueChanged.connect(self._resize_face)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self.muted    = False
        self.speaking = False
        self.state    = "INITIALISING"
        self._caption_text = ""   # interim spoken words; "" → state-word fallback
        self.show_caption = True  # False in conversation view to avoid duplicate text
        self._assistant_name = assistant_name

        # The holographic head that fills the HUD. If it could not be imported
        # we fall back to the old glowing core so the panel is never empty.
        self._avatar = None
        if HoloAvatar is not None:
            try:
                self._avatar = HoloAvatar()
            except Exception:
                self._avatar = None

        # The reactor core in three dimensions (gui/reactor.py). The flat ring
        # stack it replaced is kept whole as _paint_core_classic, and it is
        # what draws if the model could not be built.
        self._reactor = None
        if Reactor3D is not None:
            try:
                self._reactor = Reactor3D()
            except Exception:
                self._reactor = None

        self._orb = None
        if LivingOrb is not None:
            try:
                self._orb = LivingOrb()
            except Exception:
                self._orb = None

        # Cross-fade state for instant, silky Avatar <-> Orb switches.
        self._prev_style: str | None = None
        self._swap_t = 1.0
        self._swap_anim = QVariantAnimation(self)
        self._swap_anim.setDuration(260)
        self._swap_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._swap_anim.valueChanged.connect(self._on_swap_tick)
        self._swap_anim.finished.connect(self._on_swap_done)
        self._paint_ms = 6.0
        self._amp_vel = 0.0

        # Which centrepiece to draw. Read once here and changed live by the
        # settings toggle; the avatar object is kept either way so switching
        # back is instant and costs no reload.
        try:
            from memory.config_manager import get_hud_style
            self.hud_style = get_hud_style()
        except Exception:
            self.hud_style = "face"
        self._core_phase = 0.0

        self._tick       = 0
        self._scale      = 1.0
        self._tgt_scale  = 1.0
        self._halo       = 55.0
        self._tgt_halo   = 55.0
        self._last_t     = time.time()
        self._step_t     = time.time()
        self._blink      = True
        self._blink_tick = 0

        # Rescaled-face cache: the smooth rescale is expensive, so we keep the
        # last result and only rebuild it when the (quantised) size changes.

        # Repaint throttle counter (idle frames drop to ~20 Hz — see _step()).
        self._paint_tick = 0

        # Live audio reactivity: _live_amp is written from the audio threads
        # (0.0–1.0), _amp_disp is the smoothed value the paint code reads.
        self._live_amp  = 0.0
        self._amp_disp  = 0.0
        # (frames, start_time, hop) posted by the playback thread — see
        # push_visemes(). None means "no schedule; use the plain level".
        self._visemes = None
        self._vis_i = None        # first schedule frame not yet handed to the mouth
        self._base_scale = 1.0    # slow "breathing" target; amp is added per-frame
        self._base_halo  = 55.0

        # Motion phase (scaled by the user's motion choice). Boot, parallax,
        # motes and connector pulses are retired with the flat-matte cull.
        self._mphase = 0.0
        self._boot_t0 = None
        self._lines: list = []
        self._par = (0.0, 0.0)

        self._tmr = QTimer(self)
        self._tmr.timeout.connect(self._step)
        self._tmr.start(16)

    def _resize_face(self, height):
        self.face_height = height
        self.update()

    def _on_swap_tick(self, value) -> None:
        self._swap_t = float(value)
        self.update()

    def _on_swap_done(self) -> None:
        self._swap_t = 1.0
        self._prev_style = None
        self.update()

    def set_hud_style(self, style: str, animate: bool = True) -> None:
        """Swap between face, orb, core, and deck without resetting state or audio."""
        s = str(style or "face").strip().lower()
        if s == self.hud_style:
            return
        if animate and self.isVisible():
            self._prev_style = self.hud_style
            self._swap_t = 0.0
            self.hud_style = s
            self._swap_anim.stop()
            self._swap_anim.setStartValue(0.0)
            self._swap_anim.setEndValue(1.0)
            self._swap_anim.start()
        else:
            self._swap_anim.stop()
            self._prev_style = None
            self._swap_t = 1.0
            self.hud_style = s
            self.update()

    def set_face_height(self, target, animate):
        self._size_animation.stop()
        if animate and self.isVisible() and self.face_height != target:
            self._size_animation.setStartValue(self.face_height)
            self._size_animation.setEndValue(target)
            self._size_animation.start()
        else:
            self._resize_face(target)

    def glance(self, dx: float, dy: float, hold: float = 1.1) -> None:
        """Ask the avatar to look somewhere for a moment (see HoloAvatar.glance)."""
        try:
            if self._avatar is not None:
                self._avatar.glance(dx, dy, hold)
        except Exception:
            pass

    def push_visemes(self, frames, hop: float, at: float) -> None:
        """Thread-safe: hand over a schedule of (level, openness, width) frames.

        The playback thread writes up to 200 ms of audio in one go, so a single
        averaged level would only move the mouth five times a second — enough to
        flap, nowhere near enough to articulate. It instead posts the whole
        slice's worth of 20 ms frames here and `_step()` plays them out against
        the wall clock, in step with the audio going to the speakers.

        `at` is the wall-clock time this batch will *begin to sound*, which the
        caller tracks as a playback cursor. It is not the time of the call, and
        the difference is the whole point: `stream.write` returns once the buffer
        accepts the samples, so consecutive batches are handed over far faster
        than they play. Anchoring each one to "now" made every batch start while
        its predecessor was still sounding, so each schedule replaced the last
        after a couple of frames and the mouth only ever played the opening
        instant of every 200 ms — the reason it did not match the words.

        Successive batches are therefore *appended* into one continuous
        timeline, not swapped in. A paragraph is one schedule; the mouth stops
        falling into a gap at every chunk boundary and having to climb back out.
        """
        try:
            if not frames:
                return
            hop = max(1e-3, float(hop))
            at = float(at)
            new = list(frames)
            cur = self._visemes
            if cur is not None:
                old, t0, ohop = cur
                if abs(ohop - hop) < 1e-6:
                    # Where in the existing timeline does this batch land?
                    i = int(round((at - t0) / hop))
                    if 0 <= i <= len(old) + 1:
                        # Continues (or slightly overlaps) what is already
                        # queued: extend rather than restart. Drop whatever has
                        # already been played so the list cannot grow without
                        # bound over a long reply.
                        merged = old[:i] + new
                        played = int((time.time() - t0) / hop) - 2
                        if played > 60:
                            merged = merged[played:]
                            t0 += played * hop
                            if self._vis_i is not None:
                                self._vis_i = max(0, self._vis_i - played)
                        self._visemes = (merged, t0, hop)
                        return
            self._visemes = (new, at, hop)
            self._vis_i = None
        except Exception:
            pass

    def set_audio_level(self, level: float) -> None:
        """Thread-safe entry point for the audio threads. Stores the louder of
        the incoming level and the current value so brief gaps between chunks
        don't make the waveform stutter; _step() decays it back down."""
        try:
            lv = float(level)
        except (TypeError, ValueError):
            return
        if lv < 0.0:
            lv = 0.0
        elif lv > 1.0:
            lv = 1.0
        if lv > self._live_amp:
            self._live_amp = lv

    def set_caption(self, text: str) -> None:
        """Store the interim spoken-words caption (Qt thread — reached via
        MainWindow._apply_caption from JarvisUI.set_caption's signal).
        Empty text clears the caption; paint then falls back to the
        state word on the same line. Never raises."""
        try:
            self._caption_text = str(text or "")
        except Exception:
            self._caption_text = ""
        try:
            self.update()
        except Exception:
            pass

    @staticmethod
    def _wrap_caption(text: str, max_w: float, fm) -> list:
        """Greedy word-wrap of `text` to `max_w` px under font metrics `fm`.
        A single word wider than the line is split by characters, so the
        result never exceeds the width and the loop always terminates."""
        lines, cur = [], ""
        for word in [w for w in str(text).split(" ") if w]:
            while fm.horizontalAdvance(word) > max_w:
                if cur:
                    lines.append(cur)
                    cur = ""
                n = 1
                while n < len(word) and fm.horizontalAdvance(word[:n + 1]) <= max_w:
                    n += 1
                lines.append(word[:n])
                word = word[n:]
            if not word:
                continue
            cand = word if not cur else cur + " " + word
            if not cur or fm.horizontalAdvance(cand) <= max_w:
                cur = cand
            else:
                lines.append(cur)
                cur = word
        if cur or not lines:
            lines.append(cur)
        return lines

    def _fit_caption_lines(self, raw: str, max_w: float, fm) -> list:
        """At most two caption lines: elide_caption's 110-char tail budget,
        shrunk until the wrapped text fits two lines at this width. The
        ellipsis/step-down keeps the most recent words (word-boundary
        trimming happens inside elide_caption on each re-elision)."""
        budget = 110
        lines = self._wrap_caption(elide_caption(raw, budget), max_w, fm)
        while len(lines) > 2 and budget > 20:
            budget = max(20, min(budget - 1, int(budget * 2 / len(lines)) - 2))
            lines = self._wrap_caption(elide_caption(raw, budget), max_w, fm)
        return lines[-2:] if len(lines) > 2 else lines

    def _step(self):
        if not self.isVisible() or self.window().isMinimized():
            self._step_t = time.time()
            return
        self._tick += 1
        now = time.time()

        # ── Live audio reactivity ────────────────────────────────────────────
        # A viseme schedule, if one is playing, gives both the level and the
        # mouth shape for this exact instant; otherwise fall back to the peak
        # level the audio threads pushed in.
        v_open = v_wide = v_level = None
        v_seq = None
        sched = self._visemes if self.speaking else None
        if sched is not None:
            frames, t0, hop = sched
            i = math.floor((now - t0) / hop)
            if 0 <= i < len(frames):
                # Hand over *every* frame since the last tick, not just the one
                # under the cursor. This timer runs at 60 Hz but the paint is
                # throttled and the machine may be busy, so a tick can span two
                # or three 20 ms frames — and a consonant closure is only two
                # frames long. Sampling one and discarding the rest is how the
                # closures between words went missing.
                j = self._vis_i if self._vis_i is not None else i
                v_seq = frames[max(0, j):i + 1]
                self._vis_i = max(j, i + 1)
                v_level, v_open, v_wide = frames[i]
                if v_seq:
                    peak = max(f[0] for f in v_seq)
                    if peak > self._live_amp:
                        self._live_amp = peak
            elif i >= len(frames):
                self._visemes = None        # schedule spent
                self._vis_i = None

        # Audio threads push peaks into _live_amp; decay it toward silence so
        # gaps between chunks fade out instead of freezing, then smooth with a
        # critically damped spring for liquid, jitter-free responsiveness.
        dt = now - self._step_t
        self._step_t = now
        dt_c = min(0.08, max(0.001, dt))
        self._live_amp *= 0.86 ** (dt_c / 0.016)
        k_a = 190.0 if self._live_amp > self._amp_disp else 95.0
        d_a = 2.0 * math.sqrt(k_a) * 0.90
        self._amp_vel += (k_a * (self._live_amp - self._amp_disp) - d_a * self._amp_vel) * dt_c
        self._amp_disp = max(0.0, min(1.0, self._amp_disp + self._amp_vel * dt_c))
        amp = self._amp_disp

        # Integrated, not derived from absolute time: multiplying wall-clock by
        # a rate that changes with state jumps the rings the instant JARVIS
        # starts talking. Same lesson the head's sway taught.
        self._core_phase += dt_c
        motion = 1.0
        try:
            from gui.look import LOOK
            motion = float(LOOK.motion)
            self._mphase += dt_c * motion
        except Exception:
            pass

        swapping = self._prev_style is not None and self._swap_t < 1.0
        need_face = self.hud_style == "face" or (swapping and self._prev_style == "face")
        need_orb = self.hud_style == "orb" or (swapping and self._prev_style == "orb")
        need_reactor = self.hud_style in ("core", "deck") or (swapping and self._prev_style in ("core", "deck"))

        if self._avatar is not None and need_face:
            self._avatar.step(dt, amp, speaking=self.speaking,
                              muted=self.muted, state=self.state,
                              v_open=v_open, v_wide=v_wide or 0.0,
                              v_level=v_level, v_seq=v_seq,
                              v_hop=(sched[2] if sched is not None else 0.02))
        if self._orb is not None and need_orb:
            self._orb.step(dt_c, amp, speaking=self.speaking,
                           muted=self.muted, state=self.state,
                           v_open=v_open, motion=motion)
        if need_reactor:
            if self._reactor is not None:
                self._reactor.step(dt, self.speaking,
                                   self.state in ("THINKING", "PROCESSING"), self.muted)
            # Fallback core: slow "breathing" base target, lifted by the level.
            if now - self._last_t > (0.12 if self.speaking else 0.5):
                if self.speaking:
                    self._base_scale = 1.03
                    self._base_halo  = 122.0
                elif self.muted:
                    self._base_scale = random.uniform(0.998, 1.002)
                    self._base_halo  = random.uniform(15, 28)
                else:
                    self._base_scale = random.uniform(1.001, 1.008)
                    self._base_halo  = random.uniform(48, 68)
                self._last_t = now

            if self.muted:
                self._tgt_scale, self._tgt_halo = self._base_scale, self._base_halo
            elif self.speaking:
                self._tgt_scale = self._base_scale + amp * 0.13
                self._tgt_halo  = self._base_halo  + amp * 95.0
            else:
                self._tgt_scale = self._base_scale + amp * 0.06
                self._tgt_halo  = self._base_halo  + amp * 75.0

            sp = 0.38 if self.speaking else (0.30 if amp > 0.02 else 0.15)
            self._scale += (self._tgt_scale - self._scale) * sp
            self._halo  += (self._tgt_halo  - self._halo)  * sp

        self._blink_tick += 1
        if self._blink_tick >= 38:
            self._blink = not self._blink
            self._blink_tick = 0
            _blinked = True
        else:
            _blinked = False

        # Adaptive frame pacing: run true 60 FPS whenever paint cost stays fast,
        # and back off cleanly only if a frame is genuinely heavy.
        self._paint_tick = (self._paint_tick + 1) % 24
        blinking = self._avatar is not None and self._avatar._blink > 0.01
        animating = (
            (self._size_animation.state() == QVariantAnimation.State.Running if hasattr(self, "_size_animation") else False)
            or swapping
        )
        active = (self.speaking or amp > 0.015 or blinking or animating
                  or self.state in ("THINKING", "PROCESSING", "LISTENING"))
        if active:
            stride = 1 if self._paint_ms < 14.0 else (2 if self._paint_ms < 26.0 else 3)
        elif self.hud_style == "orb" and self._paint_ms < 15.0:
            stride = 2
        else:
            stride = 3 if self._paint_ms < 18.0 else 6
        if _blinked or self._paint_tick % stride == 0:
            self.update()

    def _on_screen(self) -> bool:
        """True only when this canvas can actually be seen by the user."""
        try:
            if not self.isVisible():
                return False
            win = self.window()
            return not (win.isMinimized() or win.isHidden())
        except Exception:
            return True      # never let a visibility check stop the HUD drawing

    # ── reactor core ─────────────────────────────────────────────────────────
    # The centrepiece for anyone who did not want a face looking back at them.
    # Built from the same budget as the head — software QPainter, no GPU — and
    # from the same principle: everything on it means something. The rings turn
    # at a rate the state sets, the spectrum ring is the real audio level, and
    # the core brightens with the voice. Nothing here is decoration that moves
    # for its own sake, which is what made the old glowing orb feel dead.

    def _core_colours(self):
        if self.muted:
            return qcol(C.MUTED_C), qcol(C.MUTED_C)
        if self.speaking:
            return qcol(C.PRI), qcol(C.ACC)
        if self.state in ("THINKING", "PROCESSING"):
            return qcol(C.PRI), qcol(C.ACC2)
        if self.state == "LISTENING":
            return qcol(C.PRI), qcol(C.GREEN)
        return qcol(C.PRI), qcol(C.PRI_DIM)

    def _paint_core(self, p: QPainter, cx: float, cy: float, r: float,
                    W: float = 0.0, H: float = 0.0):
        """Draw the reactor core centred on (cx, cy) with core radius r.

        The 3-D model when it was built, the flat ring stack otherwise. Going
        back to the flat one for good is this method calling
        _paint_core_classic, which is kept whole for exactly that."""
        if self._reactor is None:
            return self._paint_core_classic(p, cx, cy, r, W, H)
        main, acc = self._core_colours()
        amp = self._amp_disp
        live = (self.speaking or amp > 0.04) and not self.muted
        self._reactor.paint(p, cx, cy, r, main, acc, qcol(C.WHITE), amp, live,
                            self._assistant_name or "")

    def set_readouts(self, cpu: float, mem: float, net: str) -> None:
        """The computer's state for the arcs around the core (the window's
        metrics timer, every 2 s)."""
        self._ro = (max(0.0, min(100.0, float(cpu))), max(0.0, min(100.0, float(mem))), str(net or ""))

    # ── Mark 58 HUD helpers ──────────────────────────────────────────────────
    def set_connectors(self, lines) -> None:
        """The lines from the panels to the core, in this widget's space, for
        the pulses that run along them."""
        self._lines = [list(l) for l in (lines or [])]

    def start_boot(self) -> None:
        """Build-up animation retired (flat matte); kept for existing callers."""
        self._boot_t0 = None

    def _boot(self, start: float, dur: float = 0.38) -> float:
        """How far one layer of the core has built itself, 0..1, smoothed."""
        if self._boot_t0 is None:
            return 1.0
        b = (time.time() - self._boot_t0) / 2.4
        if b >= 1.6:
            self._boot_t0 = None
            return 1.0
        x = max(0.0, min(1.0, (b - start) / dur))
        return x * x * (3 - 2 * x)

    def _band(self):
        W, H = self.width(), self.height()
        cx, cy = W / 2, H / 2
        fw = min(W, H)
        sy = min(cy + fw * 0.38, H - 74.0)
        band_t = 30.0
        band_h = max(60.0, sy - 14.0 - band_t)
        if self.hud_style in ("face", "orb"):
            has_cap = bool(self.show_caption and self._caption_text and not self.muted)
            has_wave = bool(not self.muted and (self.speaking or self.state == "LISTENING"
                                                or self._amp_disp >= 0.025))
            has_think = bool(not self.muted and self.state in ("THINKING", "PROCESSING"))
            band_t = min(14.0, H * 0.05)
            reserved = 10.0
            if has_cap:
                reserved += 50.0
            if has_wave:
                reserved += 28.0
            elif has_think:
                reserved += 18.0
            sy = max(band_t + 4.0, H - reserved)
            band_h = max(4.0, sy - band_t - 6.0)
        return W, H, cx, sy, band_t, band_h

    def core_geometry(self):
        """(cx, cy, r) of the centrepiece, in this widget's space."""
        W, H, cx, sy, band_t, band_h = self._band()
        from gui.look import LOOK
        if self.hud_style == "deck":
            k = 2.3 if LOOK.hud else 2.12
            r = min(W * (0.33 if LOOK.hud else 0.36), band_h / k)
            return cx, band_t + band_h / 2.0, r
        fw = min(W, H)
        if self.hud_style == "orb" and self._orb is not None:
            r_orb = min(self.face_height * 0.47, fw * 0.36, band_h * 0.43)
            return cx, band_t + band_h / 2.0, max(24.0, r_orb)
        if self.hud_style == "face" and self._avatar is not None:
            r_head = min(self.face_height / self._avatar.SPAN, fw * 0.355, band_h / (self._avatar.SPAN + 0.08))
            head_cy = band_t + (band_h - self._avatar.SPAN * r_head) / 2.0 + r_head
            return cx, head_cy, r_head * 1.05
        if self._reactor is not None:
            ext = Reactor3D.TOP + Reactor3D.BOTTOM
            r = min(W * 0.25, band_h / ext)
            core_cy = band_t + (band_h - ext * r) / 2.0 + Reactor3D.TOP * r
            # the rings reach about 1.2 core radii out to the sides
            return cx, core_cy, r * 1.2
        r = min(W * 0.46, band_h / 2.0)
        return cx, band_t + band_h / 2.0, r

    def _paint_deck(self, p: QPainter, cx0: float, cy0: float, r: float) -> None:
        """Mark 58's centrepiece, from the outside in: a bearing scale, a
        segmented ring with a running highlight, the computer's own CPU and
        memory as arcs (the assistant's name and the release written in the
        gaps), a radar sweep, two tilted orbits, three broken rings, a
        hexagon, 60 voice bars on the real audio level and a breathing core.

        At start-up it builds itself from the core outward; with parallax on,
        the inner layers lean toward the cursor more than the outer ones,
        which reads as depth. All flat 2-D, a few hundred primitives."""
        t = self._mphase * 2.08
        amp = self._amp_disp
        if self.muted:
            main = acc = qcol(C.MUTED_C)
        elif self.speaking:
            main, acc = qcol(C.PRI), qcol(C.AMB)
        elif self.state in ("THINKING", "PROCESSING"):
            main, acc = qcol(C.PRI), qcol(C.ACC2)
        elif self.state == "LISTENING":
            main, acc = qcol(C.PRI), qcol(C.GREEN)
        else:
            main, acc = qcol(C.PRI), qcol(C.PRI)
        cpu, mem, net = getattr(self, "_ro", (0.0, 0.0, ""))
        par_x, par_y = self._par

        def at(depth):
            return cx0 + par_x * depth * 12.0, cy0 + par_y * depth * 9.0

        def arc(c, rad, width, start_deg, span_deg, col, alpha, cap=Qt.PenCapStyle.FlatCap):
            pen = QPen(with_alpha(col, max(0.0, min(1.0, alpha))), width)
            pen.setCapStyle(cap)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawArc(QRectF(c[0] - rad, c[1] - rad, rad * 2, rad * 2),
                      int(start_deg * 16), int(span_deg * 16))

        def arc_text(c, text, rad, centre_deg, size, col, bottom=False):
            p.setFont(px_font(size, QFont.Weight.DemiBold, spacing=0))
            fm = p.fontMetrics()
            step = math.degrees((fm.horizontalAdvance("M") * 1.05) / max(1.0, rad))
            n = len(text)
            p.setPen(QPen(col))
            for i, ch in enumerate(text):
                off = (i - (n - 1) / 2) * step
                ang = centre_deg - off if bottom else centre_deg + off
                ar = math.radians(ang)
                p.save()
                p.translate(c[0] + math.cos(ar) * rad, c[1] + math.sin(ar) * rad)
                p.rotate(ang - 90 if bottom else ang + 90)
                p.drawText(QRectF(-8, -8, 16, 16), Qt.AlignmentFlag.AlignCenter, ch)
                p.restore()

        # 1 · bearing scale (flat matte: the glow behind it is retired)
        b = self._boot(0.62, 0.5)
        if b > 0:
            c = at(0.0)
            p.setPen(QPen(with_alpha(main, 0.35), 1))
            for i in range(int(180 * b)):
                deg = i * 2
                a = math.radians(deg - 90)
                long_ = deg % 10 == 0
                r0 = r * (0.965 if long_ else 0.98)
                p.drawLine(QLineF(c[0] + math.cos(a) * r0, c[1] + math.sin(a) * r0,
                                  c[0] + math.cos(a) * r, c[1] + math.sin(a) * r))
            if r > 150 and b >= 1.0:
                p.setFont(px_font(8, mono=True))
                p.setPen(QPen(with_alpha(main, 0.55)))
                for deg in range(0, 360, 30):
                    a = math.radians(deg - 90)
                    tx, ty = c[0] + math.cos(a) * r * 1.055, c[1] + math.sin(a) * r * 1.055
                    p.drawText(QRectF(tx - 16, ty - 7, 32, 14), Qt.AlignmentFlag.AlignCenter, f"{deg:03d}")
            # four reticle brackets just outside, turning slowly
            arc_r = r * 1.0 + 6
            for k in range(4):
                st = 45 + k * 90 + t * 2.5
                arc(c, arc_r, 2.2, st - 9, 18, main, 0.85 * b)

        # 2 · segmented ring with a running highlight
        b = self._boot(0.52)
        if b > 0:
            c = at(0.2)
            seg_r = r * 0.90 * (0.75 + 0.25 * b)
            head = (t * 22.0) % 360.0
            for i in range(36):
                st = i * 10 - t * 6
                d = ((head - (st % 360.0)) % 360.0)
                hot = max(0.0, 1.0 - d / 90.0)
                arc(c, seg_r, max(2.0, r * 0.012), st, 7.0, main,
                    (0.35 + (0.25 if i % 3 == 0 else 0) + 0.55 * hot) * b)

        # 3 · the readings: CPU left, memory right; name and release between
        b = self._boot(0.44)
        if b > 0:
            c = at(0.35)
            rr, wd = r * 0.80, max(5.0, r * 0.045)
            for side, value, label in ((-1, cpu, "CPU"), (1, mem, "MEM")):
                centre = 180.0 if side < 0 else 0.0
                start = centre - 55.0 if side < 0 else centre + 55.0
                span = 110.0 if side < 0 else -110.0
                arc(c, rr, wd, start, span, main, 0.10 * b)
                hot = qcol(C.AMB) if value >= 85 else main
                arc(c, rr, wd, start, span * value / 100.0 * b, hot, 0.9 * b)
                arc(c, rr, wd * 2.4, start, span * value / 100.0 * b, hot, 0.10 * b)
                if r > 120 and b >= 1.0:
                    inner_x = c[0] + side * (rr - wd - r * 0.035)
                    al = Qt.AlignmentFlag.AlignRight if side > 0 else Qt.AlignmentFlag.AlignLeft
                    bx = inner_x - 90 if side > 0 else inner_x
                    p.setFont(px_font(9, QFont.Weight.DemiBold, spacing=1.6))
                    p.setPen(QPen(with_alpha(main, 0.75)))
                    p.drawText(QRectF(bx, c[1] - 24, 90, 14), al | Qt.AlignmentFlag.AlignVCenter, label)
                    p.setFont(px_font(14, QFont.Weight.DemiBold, mono=True))
                    p.setPen(QPen(hot if value >= 85 else qcol(C.WHITE)))
                    p.drawText(QRectF(bx, c[1] - 9, 90, 20), al | Qt.AlignmentFlag.AlignVCenter, f"{value:.0f}%")
            if r > 140 and b >= 1.0:
                fs = max(8.0, min(11.0, r * 0.034))
                name = str(self._assistant_name or "").upper()[:18]
                arc_text(c, " ".join(name), rr, -90.0, fs, with_alpha(C.WHITE, 0.85))
                arc_text(c, "MARK  LVIII", rr, 90.0, fs * 0.85, with_alpha(main, 0.6), bottom=True)
            if net and r > 120 and b >= 1.0:
                p.setFont(px_font(9, mono=True))
                p.setPen(QPen(with_alpha(main, 0.65)))
                p.drawText(QRectF(c[0] - 80, c[1] + r * 0.62, 160, 14), Qt.AlignmentFlag.AlignCenter, f"NET  {net}")

        # 4 · radar sweep
        b = self._boot(0.36)
        if b > 0:
            c = at(0.5)
            sweep_r = r * 0.70 * (0.7 + 0.3 * b)
            ang = (t * 40.0) % 360.0
            cg = QConicalGradient(c[0], c[1], -ang)
            cg.setColorAt(0.0, with_alpha(main, 0.22 * b))
            cg.setColorAt(0.12, with_alpha(main, 0.0))
            cg.setColorAt(1.0, with_alpha(main, 0.0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(cg))
            p.drawEllipse(QPointF(c[0], c[1]), sweep_r, sweep_r)
            arc(c, sweep_r, 1.0, 0.0, 360.0, main, 0.25 * b)

        # 5 · two tilted orbits, a light running on each
        b = self._boot(0.30)
        if b > 0:
            c = at(0.75)
            for k, (tilt, rx, ry, sp) in enumerate(((24.0, 0.68, 0.20, 0.9), (-38.0, 0.62, 0.17, -1.3))):
                p.save()
                p.translate(c[0], c[1])
                p.rotate(tilt + t * (2.0 if k == 0 else -1.6))
                pen = QPen(with_alpha(main, 0.30 * b), 1)
                pen.setDashPattern([3, 4])
                p.setPen(pen)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(QPointF(0, 0), r * rx * b, r * ry * b)
                a = t * sp
                dx, dy = math.cos(a) * r * rx * b, math.sin(a) * r * ry * b
                dg = QRadialGradient(dx, dy, 7)
                dg.setColorAt(0.0, with_alpha(C.WHITE, 0.95 * b))
                dg.setColorAt(0.4, with_alpha(acc, 0.6 * b))
                dg.setColorAt(1.0, with_alpha(acc, 0.0))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QBrush(dg))
                p.drawEllipse(QPointF(dx, dy), 7, 7)
                p.restore()

        # 6 · three broken rings
        b = self._boot(0.22)
        if b > 0:
            c = at(0.6)
            for k, (rad, sp, n, alpha) in enumerate(((0.60, 18, 3, 0.7), (0.52, -26, 5, 0.5), (0.45, 34, 2, 0.8))):
                gap = 360.0 / n
                for j in range(n):
                    arc(c, r * rad * (0.7 + 0.3 * b), 1.6 if k != 2 else 3.0, j * gap + t * sp,
                        gap * 0.62 * b, acc if k == 2 else main, alpha * b)

        # 7 · hexagon frame
        b = self._boot(0.14)
        if b > 0:
            c = at(0.9)
            hr = r * 0.36 * b
            rot = t * 0.25 + amp * 0.4
            hexa = QPolygonF([QPointF(c[0] + math.cos(rot + i * math.pi / 3) * hr,
                                      c[1] + math.sin(rot + i * math.pi / 3) * hr) for i in range(6)])
            p.setPen(QPen(with_alpha(main, 0.55 * b), 1.3))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPolygon(hexa)
            p.setPen(QPen(with_alpha(main, 0.25 * b), 1))
            for i in range(6):
                a = rot + i * math.pi / 3
                p.drawLine(QLineF(c[0] + math.cos(a) * hr, c[1] + math.sin(a) * hr,
                                  c[0] + math.cos(a) * hr * 1.18, c[1] + math.sin(a) * hr * 1.18))

        # 8 · voice bars
        b = self._boot(0.06)
        if b > 0:
            c = at(1.0)
            inner = r * 0.17
            lw = max(2.0, r * 0.011)
            for i in range(60):
                if i / 60 > b:
                    break
                a = i / 60 * math.tau - math.pi / 2
                idle = 0.10 + 0.06 * math.sin(t * 2.0 + i * 0.9)
                live = amp * (0.55 + 0.45 * abs(math.sin(t * 6.0 + i * 0.7)))
                h = r * 0.15 * max(idle, min(1.0, live * 1.7))
                pen = QPen(with_alpha(acc, 0.95 if amp > 0.04 else 0.55), lw)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                p.setPen(pen)
                p.drawLine(QLineF(c[0] + math.cos(a) * inner, c[1] + math.sin(a) * inner,
                                  c[0] + math.cos(a) * (inner + h), c[1] + math.sin(a) * (inner + h)))

        # 9 · the core: lights first
        b = self._boot(0.0, 0.25)
        c = at(1.1)
        breathe = 1.0 + 0.05 * math.sin(t * 2.2) + 0.25 * amp
        cr = r * 0.13 * breathe * (0.3 + 0.7 * b)
        core = QRadialGradient(c[0], c[1], cr)
        core.setColorAt(0.0, with_alpha(C.WHITE, 0.97))
        core.setColorAt(0.35, with_alpha(acc, 0.75))
        core.setColorAt(1.0, with_alpha(acc, 0.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(core))
        p.drawEllipse(QPointF(c[0], c[1]), cr, cr)
        arc(c, r * 0.135 * (0.3 + 0.7 * b), 1.4, 0.0, 360.0, acc, 0.8 * b)

    def _paint_core_classic(self, p: QPainter, cx: float, cy: float, r: float,
                            W: float = 0.0, H: float = 0.0):
        """Draw the reactor at (cx, cy) with outer radius r, using the whole
        canvas (W x H) for the marks that frame it."""
        main, acc = self._core_colours()
        bg = qcol(C.BG)
        amp = self._amp_disp
        t = self._core_phase
        live = (self.speaking or amp > 0.04) and not self.muted

        def blend(col: QColor, a: float) -> QColor:
            """Pre-mix onto the background instead of asking Qt to composite.
            The raster engine's opaque path is several times faster than its
            translucent one, and everything here is a line or an arc."""
            k = max(0.0, min(1.0, a))
            return QColor(int(bg.red()   + (col.red()   - bg.red())   * k),
                          int(bg.green() + (col.green() - bg.green()) * k),
                          int(bg.blue()  + (col.blue()  - bg.blue())  * k))

        p.setBrush(Qt.BrushStyle.NoBrush)

        # 1. The atmosphere. One radial gradient doing what a stack of discs did
        #    badly: a wide, soft body of light that gives the thing presence
        #    before any detail is read. This single element decides whether the
        #    HUD looks vast or looks small, so it is drawn first and drawn big.
        # Concentrated rather than spread: a gradient reaching the outer rim
        # washes the whole disc a flat dim blue and reads as fog. Ending it at
        # two thirds leaves it a body of light with somewhere to fall off to,
        # which is what makes it look lit rather than tinted.
        lift = 1.0 + 0.55 * amp + (0.18 if self.speaking else 0.0)
        p.setPen(Qt.PenStyle.NoPen)
        for gr, a0, a1 in ((r * 0.70, 0.30, 0.0), (r * 0.34, 0.34, 0.0)):
            g = QRadialGradient(cx, cy, gr)
            g.setColorAt(0.00, blend(main, min(0.95, a0 * lift)))
            g.setColorAt(0.45, blend(main, min(0.95, a0 * lift * 0.52)))
            g.setColorAt(0.78, blend(main, min(0.95, a0 * lift * 0.18)))
            g.setColorAt(1.00, blend(main, a1))
            p.setBrush(QBrush(g))
            p.drawEllipse(QRectF(cx - gr, cy - gr, gr * 2, gr * 2))
        p.setBrush(Qt.BrushStyle.NoBrush)

        # 2. Frame marks at the corners of the whole canvas, not of the circle.
        #    They are what set the scale: the eye reads the reactor as filling
        #    the room rather than sitting in the middle of it.
        if W > 40 and H > 40:
            m, arm = min(W, H) * 0.035, min(W, H) * 0.055
            p.setPen(QPen(blend(main, 0.45), 1.4))
            for sx, sy in ((1, 1), (-1, 1), (1, -1), (-1, -1)):
                x = cx + sx * (W / 2 - m)
                y = cy + sy * (H / 2 - m)
                p.drawLine(QLineF(x, y, x - sx * arm, y))
                p.drawLine(QLineF(x, y, x, y - sy * arm))

        # 3. Crosshair across the full canvas, broken around the core so it
        #    frames the reactor rather than crossing it.
        p.setPen(QPen(blend(main, 0.16), 1))
        gap = r * 0.62
        if W > 40:
            p.drawLine(QLineF(cx - W / 2, cy, cx - gap, cy))
            p.drawLine(QLineF(cx + gap, cy, cx + W / 2, cy))
        if H > 40:
            p.drawLine(QLineF(cx, cy - H / 2, cx, cy - gap))
            p.drawLine(QLineF(cx, cy + gap, cx, cy + H / 2))

        # 4. Two thin outer circles. Sparse on purpose — a dense ring reads as a
        #    grey band at this size, and restraint is what made the original
        #    look expensive.
        for rr, a in ((1.00, 0.34), (0.93, 0.16)):
            rad = r * rr
            p.setPen(QPen(blend(main, a), 1))
            p.drawEllipse(QRectF(cx - rad, cy - rad, rad * 2, rad * 2))

        # 5. Long, sparse graduations: 24 majors reaching well in from the rim,
        #    with shorter minors between them.
        major, minor = [], []
        for i in range(72):
            a = math.radians(i * 5.0)
            ca, sa = math.cos(a), math.sin(a)
            if i % 3 == 0:
                major.append(QLineF(cx + ca * r * 0.885, cy + sa * r * 0.885,
                                    cx + ca * r * 0.985, cy + sa * r * 0.985))
            else:
                minor.append(QLineF(cx + ca * r * 0.945, cy + sa * r * 0.945,
                                    cx + ca * r * 0.985, cy + sa * r * 0.985))
        p.setPen(QPen(blend(main, 0.42), 1.3))
        p.drawLines(major)
        p.setPen(QPen(blend(main, 0.18), 1))
        p.drawLines(minor)

        # 6. Sweeping arcs. Long spans, not dashes — the original's grandeur
        #    came from a few big strokes. Speed is the state: idle drifts,
        #    thinking hurries, speaking runs.
        rate = 1.0 + (1.9 if self.state in ("THINKING", "PROCESSING") else 0.0) \
                   + (1.2 if self.speaking else 0.0)
        for k, (rr, span, count, dirn, col, a, wid) in enumerate((
                (0.955, 118, 2, +1, acc,  0.75, 2.0),
                (0.845, 82,  3, -1, main, 0.38, 1.3),
                (0.760, 150, 1, +1, acc,  0.45, 1.6),
                (0.660, 64,  4, -1, main, 0.26, 1.1),
                (0.545, 128, 2, +1, main, 0.30, 1.2))):
            rad = r * rr
            p.setPen(QPen(blend(col, a), wid))
            box = QRectF(cx - rad, cy - rad, rad * 2, rad * 2)
            base = (t * rate * (9 + k * 6) * dirn) % 360.0
            for sgm in range(count):
                p.drawArc(box, int((base + sgm * (360.0 / count)) * 16),
                          int(span * 16))

        # 7. The voice, as a ring of graduations that grow with it. Kept out at
        #    a wide radius so it never crowds the middle.
        n = 60
        ring = r * 0.415
        spikes = []
        for i in range(n):
            a = math.radians(i * (360.0 / n))
            ca, sa = math.cos(a), math.sin(a)
            wob = 0.5 + 0.5 * math.sin(t * 2.3 + i * 0.42)
            idle = 0.018 + 0.012 * math.sin(t * 1.2 + i * 0.7)
            h = r * (idle + (amp * 0.20 * wob if live else 0.0))
            spikes.append(QLineF(cx + ca * ring, cy + sa * ring,
                                 cx + ca * (ring + h), cy + sa * (ring + h)))
        p.setPen(QPen(blend(acc if live else main, 0.25 + 0.5 * amp), 1.6))
        p.drawLines(spikes)

        # 8. The inner ring the name sits in.
        inner = r * 0.355
        p.setPen(QPen(blend(acc, 0.30 + 0.45 * amp), 1.5))
        p.drawEllipse(QRectF(cx - inner, cy - inner, inner * 2, inner * 2))

        # 9. The name, sized from the string rather than from the radius alone:
        #    "VERIDIC 1.0" and a name someone renamed to "MAX" are very
        #    different widths, and a fixed fraction of r spills one of them past
        #    the ring it is supposed to sit inside.
        name = self._assistant_name or ""
        if name:
            space = max(1.0, r * 0.018)
            fsz = max(8, int(min(r * 0.105,
                                 (inner * 1.75) / max(1, len(name)) * 1.6 - space)))
            f = px_font(fsz * 1.33, QFont.Weight.Bold)
            f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, space)
            p.setFont(f)
            p.setPen(QPen(blend(qcol(C.WHITE), 0.6 + 0.4 * min(1.0, amp * 2)), 1))
            p.drawText(QRectF(cx - r, cy - fsz, r * 2, fsz * 2),
                       Qt.AlignmentFlag.AlignCenter, name)

    def _draw_centrepiece(self, p: QPainter, style: str, cx: float, cy_band: float,
                          band_t: float, band_h: float, W: float, fw: float, motion: float) -> None:
        if self.muted:
            main = acc = qcol(C.MUTED_C)
        else:
            main = qcol(C.PRI)
            if self.speaking:
                acc = qcol(C.ACC)
            elif self.state in ("THINKING", "PROCESSING"):
                acc = qcol(C.ACC2)
            elif self.state == "LISTENING":
                acc = qcol(C.GREEN)
            else:
                acc = qcol(C.PRI)
        if style == "deck":
            gx, gy, r = self.core_geometry()
            self._paint_deck(p, gx, gy, r)
        elif style == "orb" and self._orb is not None:
            r_orb = max(24.0, min(self.face_height * 0.47, fw * 0.36, band_h * 0.43))
            self._orb.paint(
                p, cx, band_t + band_h / 2.0, r_orb, main, acc, qcol(C.BG),
                hi=qcol(C.AVATAR_HI), sec=qcol(C.AVATAR_SEC), motion=motion,
            )
        elif self._avatar is not None and style == "face":
            r_head = min(self.face_height / self._avatar.SPAN, fw * 0.355, band_h / (self._avatar.SPAN + 0.08))
            head_cy = band_t + (band_h - self._avatar.SPAN * r_head) / 2.0 + r_head
            self._avatar.paint(p, cx, head_cy, r_head, main, acc, qcol(C.BG))
        elif self._reactor is not None:
            ext = Reactor3D.TOP + Reactor3D.BOTTOM
            r = min(W * 0.25, band_h / ext)
            core_cy = band_t + (band_h - ext * r) / 2.0 + Reactor3D.TOP * r
            self._paint_core(p, cx, core_cy, r, W, band_h)
        else:
            r = min(W * 0.46, band_h / 2.0)
            self._paint_core_classic(p, cx, band_t + band_h / 2.0, r, W, band_h)

    def paintEvent(self, _):
        t0 = time.perf_counter()
        p = QPainter(self)
        if not p.isActive():      # device not ready (e.g. 0-size during layout) — skip cleanly
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        from gui.look import LOOK
        W, H, cx, sy, band_t, band_h = self._band()
        # Flat matte ground: grid/hex/stars, glow, motes and connectors retired.
        p.fillRect(QRectF(0, 0, W, H), qcol(C.BG))
        hud = LOOK.hud
        fw = min(W, H)
        motion = float(LOOK.motion)

        if self._prev_style is not None and self._swap_t < 1.0:
            p.save()
            p.setOpacity(max(0.0, 1.0 - self._swap_t))
            self._draw_centrepiece(p, self._prev_style, cx, sy, band_t, band_h, W, fw, motion)
            p.restore()
            p.save()
            p.setOpacity(min(1.0, self._swap_t))
            self._draw_centrepiece(p, self.hud_style, cx, sy, band_t, band_h, W, fw, motion)
            p.restore()
        else:
            self._draw_centrepiece(p, self.hud_style, cx, sy, band_t, band_h, W, fw, motion)

        # State colour drives the waveform. The state word itself is now the
        # clickable StatusPill under the stage, so it is not painted twice.
        if self.muted:
            col = qcol(C.MUTED_C)
        elif self.speaking:
            col = qcol(C.AMB if self.hud_style == "deck" else C.ACC)
        elif self.state in ("THINKING", "PROCESSING"):
            col = qcol(C.ACC2)
        elif self.state == "LISTENING":
            col = qcol(C.GREEN)
        else:
            col = qcol(C.PRI)
        # Spoken-words caption below the avatar (suppressed when conversation
        # transcript is already streaming the same interim text).
        caption_lines, cap_h, tw = [], 0.0, 0.0
        if self.show_caption and not self.muted:
            try:
                raw_caption = " ".join(str(getattr(self, "_caption_text", "") or "").split())
                if raw_caption:
                    p.setFont(px_font(15))
                    _fm = p.fontMetrics()
                    caption_lines = self._fit_caption_lines(
                        raw_caption, max(40.0, min(W - 36.0, 680.0)), _fm)
                    cap_h = _fm.lineSpacing() * len(caption_lines)
                    tw = max((_fm.horizontalAdvance(_l) for _l in caption_lines),
                             default=0.0)
                    p.setPen(QPen(qcol(C.TEXT)))
                    for _i, _line in enumerate(caption_lines):
                        p.drawText(QRectF(18, sy + _i * _fm.lineSpacing(),
                                          max(1.0, W - 36.0), _fm.lineSpacing()),
                                   Qt.AlignmentFlag.AlignCenter, _line)
            except Exception:
                caption_lines, cap_h = [], 0.0
        amp = self._amp_disp
        is_listening = (self.state == "LISTENING" and not self.muted)
        is_thinking = (self.state in ("THINKING", "PROCESSING") and not self.muted)
        if self.hud_style in ("face", "orb"):
            if self.muted or (not self.speaking and not is_listening and not is_thinking and amp < 0.025):
                p.end()
                self._paint_ms = self._paint_ms * 0.8 + ((time.perf_counter() - t0) * 1000.0) * 0.2
                return
            if is_thinking and not self.speaking and amp < 0.025:
                # Minimal restrained 3-dot pulse under centrepiece while processing.
                dy = sy + cap_h + (10.0 if caption_lines else 8.0)
                t_d = self._mphase * 3.8
                p.setPen(Qt.PenStyle.NoPen)
                for i in range(3):
                    pulse = 0.35 + 0.65 * (0.5 + 0.5 * math.sin(t_d - i * 0.9))
                    rad = 2.4 + 0.7 * pulse
                    p.setBrush(QBrush(with_alpha(C.ACC2, pulse)))
                    p.drawEllipse(QPointF(cx + (i - 1) * 11.0, dy), rad, rad)
                p.end()
                self._paint_ms = self._paint_ms * 0.8 + ((time.perf_counter() - t0) * 1000.0) * 0.2
                return
            # Crisp restrained audio waveform for Listening / Speaking (bar-pill style).
            wy = sy + cap_h + (16.0 if caption_lines else 14.0)
            wy = min(H - 12.0, wy)
            bars = 28
            bar_w = 2.5
            gap = 3.5
            span_w = bars * bar_w + (bars - 1) * gap
            x0 = cx - span_w / 2.0
            t_w = self._mphase * 5.2
            base_col = col if (self.speaking or amp > 0.04 or is_listening) else qcol(C.PRI)
            p.setPen(Qt.PenStyle.NoPen)
            for i in range(bars):
                u = i / max(1, bars - 1)
                env = math.sin(u * math.pi) ** 1.35
                wave = 0.55 + 0.45 * math.sin(t_w * (1.2 if self.speaking else 0.75) + i * 0.62)
                min_h = 3.0
                if self.speaking:
                    h_bar = min_h + env * (2.5 + amp * 20.0) * wave
                else:
                    h_bar = min_h + env * (2.0 + amp * 16.0) * wave
                h_bar = min(h_bar, 20.0)
                alpha = (0.38 + 0.56 * env) if (self.speaking or amp > 0.04) else (0.28 + 0.42 * env)
                p.setBrush(QBrush(with_alpha(base_col, alpha)))
                p.drawRoundedRect(QRectF(x0 + i * (bar_w + gap), wy - h_bar / 2.0, bar_w, h_bar),
                                  bar_w / 2.0, bar_w / 2.0)
            p.end()
            self._paint_ms = self._paint_ms * 0.8 + ((time.perf_counter() - t0) * 1000.0) * 0.2
            return
        if hud:
            # With a caption above it, centre the oscilloscope in the space
            # left below the caption and scale it to fit that space, so the
            # waveform band stays inside the widget at minimum size.
            if caption_lines:
                _wave_top, _wave_bot = sy + cap_h + 4.0, H - 4.0
                wy = (_wave_top + _wave_bot) / 2.0
                _osc_scale = min(1.0, max(0.0, (_wave_bot - _wave_top) / 2.0)
                                 / max(1.0, 1.5 + amp * 26.0))
            else:
                wy, _osc_scale = min(H - 12, sy + 50), 1.0
            span = min(W * 0.40, 140.0)
            N = 120
            t = self._mphase * 2.08
            path = QPainterPath()
            for i in range(N + 1):
                u = i / N
                env = math.sin(u * math.pi) ** 1.5
                x = cx - span / 2 + u * span
                if self.muted:
                    yv = 0.0
                else:
                    wave = (math.sin(u * 23 + t * 7.0) * 0.55 + math.sin(u * 41 - t * 11.0) * 0.30
                            + math.sin(u * 9 + t * 3.0) * 0.15)
                    yv = env * (1.5 + amp * 26.0) * wave * _osc_scale
                (path.moveTo if i == 0 else path.lineTo)(QPointF(x, wy - yv))
            base = col if (amp > 0.05 or self.muted) else qcol(C.PRI)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(with_alpha(base, 0.12), 5))
            p.drawPath(path)
            p.setPen(QPen(with_alpha(base, 0.9), 1.5))
            p.drawPath(path)
            p.setPen(QPen(with_alpha(base, 0.25), 1))
            p.drawLine(QLineF(cx - span / 2 - 20, wy, cx - span / 2 - 4, wy))
            p.drawLine(QLineF(cx + span / 2 + 4, wy, cx + span / 2 + 20, wy))
        else:
            # waveform — the real audio level, mirrored below its baseline.
            # With a caption, sit the baseline lower and cap the bars to the
            # space left below the caption (see the oscilloscope branch).
            if caption_lines:
                wy = H - 16.0
                _hcap = max(6.0, min(24.0, wy - (sy + cap_h + 4.0)))
            else:
                wy, _hcap = sy + 50, 24.0
            N = 48
            span = min(W * 0.60, 420.0)
            bw = span / N
            mid = (N - 1) / 2.0
            wx0 = cx - span / 2
            for i in range(N):
                if self.muted:
                    hgt, c = 1.5, qcol(C.MUTED_C)
                else:
                    env = (1.0 - abs(i - mid) / mid) ** 0.7
                    shimmer = 0.55 + 0.45 * math.sin(self._tick * 0.18 + i * 0.7)
                    idle = 2.0 + 1.5 * math.sin(self._tick * 0.09 + i * 0.6)
                    hgt = max(1.5, min(_hcap, idle + amp * 22.0 * env * shimmer))
                    c = (blend(col, 0.35 + 0.65 * env) if amp > 0.05
                         else blend(C.PRI, 0.28 + 0.2 * env))
                x = wx0 + i * bw
                w = max(1.5, bw - 2.0)
                p.fillRect(QRectF(x, wy - hgt, w, hgt), c)
                p.fillRect(QRectF(x, wy + 1.5, w, hgt * 0.45), blend(c, 0.30))

        p.end()   # end deterministically so the backing store never flushes an active painter
        self._paint_ms = self._paint_ms * 0.8 + ((time.perf_counter() - t0) * 1000.0) * 0.2
