"""gui/animations.py — Restraint-first motion timing and interruptible helpers."""
from __future__ import annotations

from PyQt6.QtCore import QEasingCurve, QVariantAnimation


# Motion tokens (milliseconds)
DUR_HOVER = 120
DUR_PRESS = 80
DUR_SIDEBAR = 220
DUR_PAGE = 200
DUR_DIALOG_IN = 220
DUR_DIALOG_OUT = 160
DUR_AVATAR = 350
DUR_VOICE = 380
DUR_MESSAGE = 180
DUR_THEME = 220


def motion_scale() -> float:
    try:
        from gui.look import LOOK
        return float(LOOK.motion)
    except Exception:
        return 1.0


def reduced_motion() -> bool:
    return motion_scale() <= 0.0


def animate_variant(anim: QVariantAnimation, start, end, duration_ms: int,
                    curve=QEasingCurve.Type.OutCubic, animate: bool = True) -> bool:
    """Safely retarget an interruptible QVariantAnimation; returns True if animating."""
    anim.stop()
    if animate and not reduced_motion() and start != end:
        anim.setEasingCurve(curve)
        anim.setDuration(max(1, int(duration_ms)))
        anim.setStartValue(start)
        anim.setEndValue(end)
        anim.start()
        return True
    return False
