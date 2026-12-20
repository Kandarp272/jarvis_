"""Native Windows-first screen agent package.

Keep imports lazy here so action/plugin discovery never pays the cost of
importing pywinauto, comtypes, mss, Pillow, psutil, or pyautogui.
"""
from __future__ import annotations

__all__ = [
    "grammar",
    "gate",
    "observe",
    "execute",
    "planner",
    "runner",
]
