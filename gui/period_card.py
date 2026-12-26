"""gui/period_card.py — Walk-In Opening Ritual card & 60s warm-up timer pill.

Renders a calm, touch-friendly Period Card over the Smart Blackboard when a
lecture is opened via School Hub, Telegram `[Open Board Ready]`, or voice:
  - Displays class/section, subject, teacher (or amber proxy badge), room/time,
    last topic stopped, tagged homework, quiz watch-out, and pacing note.
  - One tap `Start Period` dismisses the card, drops a 60-second warm-up
    challenge onto the board (never fabricating unverified facts), and launches
    a floating countdown pill with Pause / +30s / Done controls.

Zero hardcoded hex literals: strictly uses `gui.theme.C` and `gui.style.px_font`.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPen,
)
from PyQt6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from gui.style import px_font
from gui.theme import C, qcol


def _salutation(now: datetime | None = None) -> str:
    hr = (now or datetime.now()).hour
    if hr < 12:
        return "Good morning"
    if hr < 17:
        return "Good afternoon"
    return "Good evening"


def build_period_greeting(brief: dict[str, Any], now: datetime | None = None) -> str:
    """Build a respectful, natural opening greeting alongside the human teacher."""
    b = dict(brief or {})
    sal = _salutation(now)
    teacher = str(b.get("teacher_name") or "").strip()
    sec = str(b.get("section_name") or b.get("grade") or "class").strip()
    subj = str(b.get("subject") or "").strip()
    nxt = str(b.get("next_topic") or "").strip()
    who = f"{teacher} and {sec}" if teacher else sec
    base = f"{sal}, {who}!"
    if subj and nxt:
        return f"{base} Today in {subj}, we pick up right at {nxt}."
    if nxt:
        return f"{base} Today we continue with {nxt}."
    if subj:
        return f"{base} Ready for {subj}."
    return f"{base} Ready when you are."


def pick_warmup_for_brief(brief: dict[str, Any]) -> dict[str, Any]:
    """Choose a verified Spot-the-Bug warm-up or an honest recall prompt from brief data."""
    b = dict(brief or {})
    topic_blob = " ".join(
        str(b.get(k) or "") for k in ("next_topic", "last_topic", "subject")
    ).strip()
    low = topic_blob.lower()

    # Reuse mathematically verified offline Spot-the-Bug bank when topic matches
    if any(k in low for k in ("quadratic", "discriminant", "sridharacharya", "ohm", "resistor", "pythagoras", "hypotenuse")):
        try:
            from core.exit_quiz import build_spot_the_bug
            bug = build_spot_the_bug(topic_blob, grade=str(b.get("grade") or "Grade 10"))
            if bug and bug.get("notes"):
                return {
                    "kind": "spot_the_bug",
                    "title": str(bug.get("title") or "Spot the Bug"),
                    "notes": str(bug["notes"]),
                    "laser_cues": list(bug.get("laser_cues") or []),
                    "seconds": 60,
                    "has_verified_bug": True,
                }
        except Exception:
            pass

    # Honest brief-grounded recall warm-up (zero fabricated questions)
    last = str(b.get("last_topic") or "").strip()
    hw = str(b.get("hw_summary") or "").strip()
    weak = str(b.get("weak_point") or "").strip()
    nxt = str(b.get("next_topic") or "").strip()
    lines = ["60-Second Warm-Up"]
    if last:
        lines.append(f"1. Quick recall: state the key rule from '{last}'.")
    if hw:
        lines.append(f"2. Open homework: {hw}.")
    if weak:
        lines.append(f"3. Watch out: {weak}.")
    if nxt and len(lines) < 3:
        lines.append(f"2. Prediction: what do we already know about '{nxt}'?")
    if len(lines) == 1:
        lines.append("Write one question you remember from last class.")
    return {
        "kind": "recall",
        "title": "60-Second Warm-Up",
        "notes": "\n".join(lines),
        "laser_cues": [],
        "seconds": 60,
        "has_verified_bug": False,
    }


class _GradientCard(QFrame):
    """Rounded card frame with a subtle top PRI -> GREEN accent strip."""

    def paintEvent(self, ev) -> None:
        super().paintEvent(ev)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        grad = QLinearGradient(22.0, 0.0, max(23.0, self.width() - 22.0), 0.0)
        grad.setColorAt(0.0, qcol(C.PRI))
        grad.setColorAt(0.55, qcol(C.ACC))
        grad.setColorAt(1.0, qcol(C.GREEN))
        p.fillRect(QRectF(22.0, 1.0, max(0.0, self.width() - 44.0), 4.0), grad)


class PeriodOpeningCard(QFrame):
    """Centered translucent Walk-In Period Card floating above the Smart Blackboard."""

    start_requested = pyqtSignal(dict, bool)     # (brief, include_warmup)
    spot_bug_requested = pyqtSignal(dict)        # (brief)
    blank_requested = pyqtSignal()

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("PeriodCardScrim")
        self.setStyleSheet("QFrame#PeriodCardScrim { background: transparent; border: none; }")
        self._brief: dict[str, Any] = {}
        self._warmup: dict[str, Any] = {}
        self.hide()

        self._card = _GradientCard(self)
        self._card.setObjectName("PeriodOpeningCard")
        self._card.setStyleSheet(
            f"#PeriodOpeningCard {{ background: {C.CARD_BG}; border: 1.5px solid {C.BORDER_A};"
            " border-radius: 24px; }"
        )
        cl = QVBoxLayout(self._card)
        cl.setContentsMargins(28, 24, 28, 22)
        cl.setSpacing(12)

        # Eyebrow + time chip + close
        top = QHBoxLayout()
        top.setSpacing(8)
        self._eyebrow = QLabel("NEXT LECTURE")
        self._eyebrow.setFont(px_font(11, QFont.Weight.Bold))
        self._eyebrow.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._eyebrow.setFixedHeight(26)
        top.addWidget(self._eyebrow)

        self._time_pill = QLabel("")
        self._time_pill.setFont(px_font(11, QFont.Weight.Medium))
        self._time_pill.setStyleSheet(
            f"color: {C.TEXT_MED}; background: {C.PANEL2}; border: 1px solid {C.BORDER};"
            " border-radius: 13px; padding: 0 10px;"
        )
        self._time_pill.setFixedHeight(26)
        top.addWidget(self._time_pill)
        top.addStretch(1)

        close_btn = QPushButton("×")
        close_btn.setFixedSize(36, 36)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setFont(px_font(20, QFont.Weight.Normal))
        close_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {C.TEXT_MED}; border: none; border-radius: 12px; }}"
            f"QPushButton:hover {{ background: {C.HOVER}; color: {C.TEXT}; }}"
        )
        close_btn.clicked.connect(self.dismiss)
        top.addWidget(close_btn)
        cl.addLayout(top)

        # Hero Class & Subject
        self._hero = QLabel("Grade 10-A · Mathematics")
        self._hero.setWordWrap(True)
        self._hero.setFont(px_font(28, QFont.Weight.Bold))
        self._hero.setStyleSheet(f"color: {C.TEXT}; background: transparent; border: none;")
        cl.addWidget(self._hero)

        self._teacher_lbl = QLabel("")
        self._teacher_lbl.setFont(px_font(13, QFont.Weight.Medium))
        self._teacher_lbl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent; border: none;")
        cl.addWidget(self._teacher_lbl)

        # Brief info rows
        self._rows_wrap = QFrame(self._card)
        self._rows_wrap.setStyleSheet(
            f"QFrame {{ background: {C.PANEL2}; border: 1px solid {C.BORDER}; border-radius: 16px; }}"
        )
        rl = QVBoxLayout(self._rows_wrap)
        rl.setContentsMargins(16, 12, 16, 12)
        rl.setSpacing(9)

        self._row_last = self._make_info_row("LAST TIME", C.PRI)
        self._row_hw = self._make_info_row("HOMEWORK", C.AMB)
        self._row_today = self._make_info_row("TODAY", C.GREEN)
        self._row_watch = self._make_info_row("WATCH OUT", C.RED)
        for frame, _ in (self._row_last, self._row_hw, self._row_today, self._row_watch):
            rl.addWidget(frame)
        cl.addWidget(self._rows_wrap)

        # Optional pacing banner
        self._pacing_lbl = QLabel("")
        self._pacing_lbl.setWordWrap(True)
        self._pacing_lbl.setFont(px_font(12, QFont.Weight.Medium))
        self._pacing_lbl.setStyleSheet(
            f"color: {C.AMB}; background: {C.PANEL2}; border: 1px solid {C.AMB};"
            " border-radius: 12px; padding: 7px 12px;"
        )
        cl.addWidget(self._pacing_lbl)

        # Warm-up toggle
        self._warmup_chk = QCheckBox("Start with 60-second warm-up on the board")
        self._warmup_chk.setChecked(True)
        self._warmup_chk.setFont(px_font(13, QFont.Weight.Medium))
        self._warmup_chk.setStyleSheet(
            f"QCheckBox {{ color: {C.TEXT}; spacing: 10px; background: transparent; }}"
            f"QCheckBox::indicator {{ width: 18px; height: 18px; border-radius: 6px;"
            f" border: 1.4px solid {C.BORDER_A}; background: {C.PANEL2}; }}"
            f"QCheckBox::indicator:checked {{ border-color: {C.PRI}; background: {C.PRI}; }}"
        )
        cl.addWidget(self._warmup_chk)

        # Actions row (touch-friendly 46px buttons)
        btns = QHBoxLayout()
        btns.setSpacing(10)

        self._start_btn = QPushButton("Start Period")
        self._start_btn.setMinimumHeight(46)
        self._start_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._start_btn.setFont(px_font(14, QFont.Weight.Bold))
        self._start_btn.setStyleSheet(
            f"QPushButton {{ background: {C.PRI}; color: {C.BG}; border: none; border-radius: 14px; padding: 0 22px; }}"
            f"QPushButton:hover {{ background: {C.ACC}; }}"
        )
        self._start_btn.clicked.connect(self._on_start)
        btns.addWidget(self._start_btn, 2)

        self._bug_btn = QPushButton("Spot the Bug")
        self._bug_btn.setMinimumHeight(46)
        self._bug_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._bug_btn.setFont(px_font(13, QFont.Weight.DemiBold))
        self._bug_btn.setStyleSheet(
            f"QPushButton {{ background: {C.PANEL2}; color: {C.AMB}; border: 1.2px solid {C.AMB};"
            " border-radius: 14px; padding: 0 16px; }}"
            f"QPushButton:hover {{ background: {C.HOVER}; }}"
        )
        self._bug_btn.clicked.connect(self._on_bug)
        btns.addWidget(self._bug_btn, 1)

        self._blank_btn = QPushButton("Open Blank")
        self._blank_btn.setMinimumHeight(46)
        self._blank_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._blank_btn.setFont(px_font(13, QFont.Weight.Medium))
        self._blank_btn.setStyleSheet(
            f"QPushButton {{ background: {C.PANEL2}; color: {C.TEXT_MED}; border: 1px solid {C.BORDER};"
            " border-radius: 14px; padding: 0 14px; }}"
            f"QPushButton:hover {{ background: {C.HOVER}; color: {C.TEXT}; }}"
        )
        self._blank_btn.clicked.connect(self._on_blank)
        btns.addWidget(self._blank_btn, 1)

        cl.addLayout(btns)

    def _make_info_row(self, label: str, accent_token: str) -> tuple[QWidget, QLabel]:
        row = QWidget()
        row.setStyleSheet("background: transparent; border: none;")
        hl = QHBoxLayout(row)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(12)
        key = QLabel(label)
        key.setFixedWidth(92)
        key.setFont(px_font(10, QFont.Weight.Bold))
        key.setStyleSheet(f"color: {accent_token}; background: transparent; border: none;")
        val = QLabel("")
        val.setWordWrap(True)
        val.setFont(px_font(14, QFont.Weight.Medium))
        val.setStyleSheet(f"color: {C.TEXT}; background: transparent; border: none;")
        hl.addWidget(key, 0, Qt.AlignmentFlag.AlignTop)
        hl.addWidget(val, 1)
        return row, val

    def show_brief(self, brief: dict[str, Any]) -> None:
        self._brief = dict(brief or {})
        self._warmup = pick_warmup_for_brief(self._brief)

        is_proxy = bool(self._brief.get("is_proxy"))
        eyebrow_c = C.AMB if is_proxy else C.PRI
        self._eyebrow.setText("PROXY HANDOFF" if is_proxy else "OPENING LECTURE")
        self._eyebrow.setStyleSheet(
            f"color: {eyebrow_c}; background: {C.PANEL2}; border: 1px solid {eyebrow_c};"
            " border-radius: 13px; padding: 0 12px;"
        )

        st = str(self._brief.get("start_time") or "").strip()
        et = str(self._brief.get("end_time") or "").strip()
        rm = str(self._brief.get("room") or "").strip()
        tp = " – ".join(x for x in (st, et) if x)
        if rm:
            tp = f"{tp} · Rm {rm}" if tp else f"Rm {rm}"
        self._time_pill.setText(tp or "Ready")
        self._time_pill.setVisible(bool(tp or True))

        sec = str(self._brief.get("section_name") or self._brief.get("grade") or "").strip()
        subj = str(self._brief.get("subject") or "").strip()
        hero = "  ·  ".join(x for x in (sec, subj) if x) or str(self._brief.get("next_topic") or "New Lecture")
        self._hero.setText(hero)

        teacher = str(self._brief.get("teacher_name") or "").strip()
        if teacher:
            role = "Substitute teacher" if is_proxy else "Allotted teacher"
            self._teacher_lbl.setText(f"{role}: {teacher}")
            self._teacher_lbl.show()
        else:
            self._teacher_lbl.hide()

        def _set_row(pair: tuple[QWidget, QLabel], text: str, force_show: bool = False) -> None:
            fr, lb = pair
            txt = str(text or "").strip()
            if txt or force_show:
                lb.setText(txt or "First logged session — start fresh!")
                fr.show()
            else:
                fr.hide()

        _set_row(self._row_last, str(self._brief.get("last_topic") or ""), force_show=True)
        _set_row(self._row_hw, str(self._brief.get("hw_summary") or ""))
        _set_row(self._row_today, str(self._brief.get("next_topic") or hero), force_show=True)
        _set_row(self._row_watch, str(self._brief.get("weak_point") or ""))

        pacing = str(self._brief.get("pacing_note") or "").strip()
        self._pacing_lbl.setText(pacing)
        self._pacing_lbl.setVisible(bool(pacing))

        has_bug = bool(self._warmup.get("has_verified_bug"))
        self._bug_btn.setVisible(has_bug)
        self._warmup_chk.setText(
            "Start with 60s Spot-the-Bug warm-up" if has_bug else "Start with 60-second recall warm-up"
        )
        self._warmup_chk.setChecked(True)

        self.position_over_parent()
        self.show()
        self.raise_()

    def position_over_parent(self) -> None:
        par = self.parentWidget()
        if par is None:
            return
        self.setGeometry(par.rect())
        w = min(610, max(380, par.width() - 80))
        self._card.setFixedWidth(w)
        self._card.adjustSize()
        h = min(par.height() - 96, self._card.sizeHint().height())
        self._card.setGeometry((par.width() - w) // 2, max(44, (par.height() - h) // 2), w, h)

    def _on_start(self) -> None:
        brief = dict(self._brief)
        want_wu = self._warmup_chk.isChecked()
        self.hide()
        self.start_requested.emit(brief, want_wu)

    def _on_bug(self) -> None:
        brief = dict(self._brief)
        self.hide()
        self.spot_bug_requested.emit(brief)

    def _on_blank(self) -> None:
        self.hide()
        self.blank_requested.emit()

    def dismiss(self) -> None:
        self.hide()

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        scrim = qcol(C.BG)
        scrim.setAlphaF(0.62)
        p.fillRect(self.rect(), scrim)


class WarmupTimerBar(QFrame):
    """Compact floating 60-second warm-up countdown pill docked on the canvas."""

    timer_finished = pyqtSignal()

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("WarmupTimerPill")
        self._remaining = 60
        self._paused = False
        self._tmr = QTimer(self)
        self._tmr.setInterval(1000)
        self._tmr.timeout.connect(self._tick)

        hl = QHBoxLayout(self)
        hl.setContentsMargins(14, 7, 10, 7)
        hl.setSpacing(8)

        self._tag = QLabel("WARM-UP")
        self._tag.setFont(px_font(10, QFont.Weight.Bold))
        hl.addWidget(self._tag)

        self._clock = QLabel("01:00")
        self._clock.setFont(px_font(16, QFont.Weight.Bold))
        self._clock.setMinimumWidth(52)
        self._clock.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hl.addWidget(self._clock)

        self._pause_b = self._pill_btn("Pause", self.toggle_pause)
        hl.addWidget(self._pause_b)
        hl.addWidget(self._pill_btn("+30s", lambda: self.add_seconds(30)))
        hl.addWidget(self._pill_btn("Done", self.stop))

        self._apply_style("normal")
        self.hide()

    def _pill_btn(self, text: str, slot) -> QPushButton:
        b = QPushButton(text)
        b.setFixedHeight(30)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setFont(px_font(11, QFont.Weight.DemiBold))
        b.setStyleSheet(
            f"QPushButton {{ background: {C.PANEL2}; color: {C.TEXT}; border: 1px solid {C.BORDER};"
            " border-radius: 9px; padding: 0 9px; }}"
            f"QPushButton:hover {{ background: {C.HOVER}; }}"
        )
        b.clicked.connect(slot)
        return b

    def _apply_style(self, state: str) -> None:
        acc = C.GREEN if state == "done" else (C.AMB if state == "warn" else C.PRI)
        self.setStyleSheet(
            f"#WarmupTimerPill {{ background: {C.CARD_BG}; border: 1.4px solid {acc}; border-radius: 16px; }}"
        )
        self._tag.setStyleSheet(f"color: {acc}; background: transparent; border: none;")
        self._clock.setStyleSheet(f"color: {C.TEXT}; background: transparent; border: none;")

    def start(self, seconds: int = 60, label: str = "WARM-UP") -> None:
        self._remaining = max(5, int(seconds or 60))
        self._paused = False
        self._tag.setText(label.upper())
        self._pause_b.setText("Pause")
        self._refresh_clock()
        self.adjustSize()
        self.show()
        self.raise_()
        self._tmr.start()

    def toggle_pause(self) -> None:
        if self._remaining <= 0:
            return
        self._paused = not self._paused
        self._pause_b.setText("Resume" if self._paused else "Pause")

    def add_seconds(self, extra: int = 30) -> None:
        self._remaining = max(0, self._remaining + int(extra))
        self._refresh_clock()
        if not self._tmr.isActive() and self._remaining > 0:
            self._tmr.start()

    def stop(self) -> None:
        self._tmr.stop()
        self.hide()

    def _refresh_clock(self) -> None:
        m, s = divmod(max(0, self._remaining), 60)
        self._clock.setText(f"{m:02d}:{s:02d}")
        if self._remaining <= 0:
            self._apply_style("done")
            self._tag.setText("TIME'S UP")
        elif self._remaining <= 15:
            self._apply_style("warn")
        else:
            self._apply_style("normal")

    def _tick(self) -> None:
        if self._paused:
            return
        if self._remaining > 0:
            self._remaining -= 1
            self._refresh_clock()
            if self._remaining == 0:
                self._tmr.stop()
                self.timer_finished.emit()
