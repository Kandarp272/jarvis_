"""gui/attendance_panel.py — live classroom attendance pop-up.

One pop-up at a time, fitted between the header and the dock by MainWindow's
_show_popup, like every other HUD pop-up. It only reads a snapshot dict, so the
worker thread never touches a widget.
"""
from __future__ import annotations

from core.qt.QtCore import Qt
from core.qt.QtGui import QFont
from core.qt.QtWidgets import QHBoxLayout, QLabel, QPushButton, QTextEdit, QVBoxLayout, QWidget

from core.i18n import t
from gui.overlays import _HudOverlay
from gui.style import hud_font, px_font
from gui.theme import C

MARK = {"present": "✓", "late": "!", "absent": "○"}


def format_attendance(data: dict) -> str:
    """Plain text for the panel. Names are shown to a person, never run as code."""
    state = str(data.get("state") or "").upper()
    sid = str(data.get("session_id") or "—")
    lines = [f"SESSION  {sid}    STATE  {state}"]
    if data.get("message"):
        lines.append(str(data["message"]))
    records = data.get("records") or []
    if records:
        lines.append("")
        lines.append(f"ROSTER  {len(records)}")
        for r in records:
            mark = MARK.get(r.get("status"), "·")
            conf = r.get("confidence")
            conf_txt = f"  conf {float(conf):.3f}" if conf is not None else ""
            lines.append(f"  {mark}  {r.get('person_id', '?')}  —  {r.get('status', 'absent')}"
                         f"  ({int(r.get('confirmations') or 0)} confirmations){conf_txt}")
    elif state == "RUNNING":
        lines.append("")
        lines.append("No roster records yet. Faces are being tracked.")
    return "\n".join(lines)


class AttendancePanel(_HudOverlay):
    """Read-only live panel. Thread-safe updates arrive through MainWindow signals."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            AttendancePanel {{
                background: {C.PANEL2};
                border: 1px solid {C.BORDER_A};
                border-radius: 24px;
            }}
        """)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(8)
        hdr_row = QHBoxLayout()
        hdr_row.setContentsMargins(0, 0, 0, 0)
        hdr_row.setSpacing(8)
        hdr = QLabel(t("attendance.panel.title"))
        hdr.setFont(px_font(15, QFont.Weight.DemiBold))
        hdr.setStyleSheet(f"color: {C.TEXT}; background: transparent;")
        hdr_row.addWidget(hdr)
        hdr_row.addStretch(1)
        close_btn = QPushButton("Close")
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setFont(px_font(12, QFont.Weight.Medium))
        close_btn.setStyleSheet(f"""
            QPushButton {{ background: transparent; color: {C.TEXT_MED};
                border: 1px solid {C.BORDER}; border-radius: 12px; padding: 4px 12px; }}
            QPushButton:hover {{ color: {C.TEXT}; background: {C.HOVER}; border-color: {C.BORDER_A}; }}
        """)
        close_btn.clicked.connect(self.hide)
        hdr_row.addWidget(close_btn)
        lay.addLayout(hdr_row)
        self._meta = QLabel("Recognition active")
        self._meta.setFont(hud_font(8))
        self._meta.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
        lay.addWidget(self._meta)
        self._body = QTextEdit()
        self._body.setReadOnly(True)
        self._body.setFont(px_font(13))
        self._body.setFrameShape(QTextEdit.Shape.NoFrame)
        self._body.setStyleSheet(f"QTextEdit {{ background: transparent; color: {C.TEXT};"
                                 f" border: none; }}")
        lay.addWidget(self._body, 1)
        self.resize(520, 360)

    def update_state(self, data: dict) -> None:
        active = bool(data.get("active"))
        self._meta.setText(t("attendance.panel.active") if active
                           else t("attendance.panel.inactive"))
        self._body.setPlainText(format_attendance(data))
        self.adjustSize()
