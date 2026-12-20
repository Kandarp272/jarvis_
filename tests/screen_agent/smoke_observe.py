"""Manual smoke script for Phase 2 Windows observation.

Launches a detached throwaway Tk window via ``cmd /c start`` (matching
``tools/test_window_control.py``) so ``appidentity.own_pids()`` does not treat
it as JARVIS's own process tree, observes it via ``core.screen_agent.observe``,
and verifies the password value is never read or leaked.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from core.screen_agent.observe import observe_target  # noqa: E402

_TITLE = "JARVIS_SMOKE_OBS_WINDOW"
_HELPER = f'''
import os, tkinter as tk
root = tk.Tk()
root.title("{_TITLE}")
root.geometry("360x180+180+180")
tk.Label(root, text="Smoke test window").pack(pady=4)
e = tk.Entry(root)
e.insert(0, "hello smoke")
e.pack(pady=4)
pw = tk.Entry(root, show="*")
pw.insert(0, "SMOKE_SECRET_DO_NOT_READ")
pw.pack(pady=4)
tk.Button(root, text="Search", command=lambda: None).pack(pady=6)
root.after(10000, root.destroy)
root.mainloop()
'''


def main() -> int:
    if sys.platform != "win32":
        print("Non-Windows platform; skipping live observation smoke.")
        return 0
    fd, path = tempfile.mkstemp(suffix=".py")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(_HELPER)
        pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        exe = pyw if os.path.isfile(pyw) else sys.executable
        subprocess.run(["cmd", "/c", "start", "", exe, path], check=True)
        obs = None
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            obs = observe_target(app_hint=_TITLE, force_vision=True)
            if obs is not None:
                break
            time.sleep(0.25)
        if obs is None:
            print("FAIL: observe_target returned None")
            return 1
        try:
            block = obs.to_model_block()
            print(f"Observed hwnd={obs.snap.hwnd} pid={obs.snap.pid} elements={len(obs.elements)}")
            print(f"Image attached={obs.image_bytes is not None} mode={obs.capture_mode} hash={obs.image_hash}")
            if "SMOKE_SECRET_DO_NOT_READ" in block:
                print("FAIL: password secret leaked into observation!")
                return 2
            print("PASS: no secret leaked, own window excluded.")
            return 0
        finally:
            try:
                import psutil

                psutil.Process(obs.snap.pid).terminate()
            except Exception:
                pass
    finally:
        time.sleep(0.2)
        if os.path.exists(path):
            try:
                os.unlink(path)
            except OSError:
                pass


if __name__ == "__main__":
    raise SystemExit(main())
