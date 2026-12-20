"""tools/gui_shot.py — render the JARVIS window offscreen to a PNG.

Usage:
    python tools/gui_shot.py out.png [width height]

Defaults to 980x700. Sets QT_QPA_PLATFORM=offscreen before Qt is imported so
it runs without a display (CI, headless shells).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_LOGGING_RULES", "qt.multimedia.*=false")
# Pin scale 1.0 so the PNG is exactly the requested pixel size.
os.environ["QT_SCALE_FACTOR"] = "1"
# Offscreen Qt has no bundled fonts; point it at the system font directory so
# text renders instead of tofu boxes.
if not os.environ.get("QT_QPA_FONTDIR"):
    _fonts = Path("C:/Windows/Fonts")
    if _fonts.is_dir():
        os.environ["QT_QPA_FONTDIR"] = str(_fonts)

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("usage: python tools/gui_shot.py out.png [width height]")
        return 2
    out = Path(argv[1])
    width = int(argv[2]) if len(argv) > 2 else 980
    height = int(argv[3]) if len(argv) > 3 else 700

    from PyQt6.QtCore import QEventLoop, QTimer
    from ui import JarvisUI

    ui = JarvisUI(str(ROOT / "face.png"))
    win = ui._win
    # Hide the first-run setup overlay so the shell itself is captured.
    ov = getattr(win, "_overlay", None)
    if ov is not None and ov.isVisible():
        ov.hide()
    win.resize(width, height)
    win.show()
    app = ui._app
    # Let layout, timers and deferred paints settle before grabbing.
    loop = QEventLoop()
    QTimer.singleShot(350, loop.quit)
    loop.exec()
    app.processEvents()
    pix = win.grab()
    if pix.isNull() or pix.width() == 0 or pix.height() == 0:
        print("gui_shot: grab produced an empty pixmap")
        return 1
    out.parent.mkdir(parents=True, exist_ok=True)
    if not pix.save(str(out), "PNG"):
        print(f"gui_shot: could not write {out}")
        return 1
    print(f"gui_shot: wrote {out} ({pix.width()}x{pix.height()})")
    win.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
