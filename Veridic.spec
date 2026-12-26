# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for Veridic (Windows --onedir, windowed, full installed bundle).

Notes:
- config/api_keys.json, memory/, and board_lessons/ are NEVER bundled into the binary;
  they live externally right next to dist/Veridic/Veridic.exe.
- Editable dynamic folders (actions/, plugins/, core/prompt.txt) are copied beside the
  exe by tools/build_exe.ps1 (and core/prompt.txt + models/ + locales/ + dashboard/static/
  are also bundled inside _internal/ as safe fallbacks).
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve()

_CANDIDATE_HIDDEN = [
    "PIL", "PIL.Image", "PIL.ImageDraw", "PIL.ImageFont", "PIL.ImageTk",
    "PyQt6", "PyQt6.QtCore", "PyQt6.QtGui", "PyQt6.QtWidgets", "PyQt6.QtSvg", "PyQt6.QtSvgWidgets",
    "PyPDF2", "av", "babel", "certifi", "comtypes", "cryptography", "cv2",
    "ddgs", "docx", "duckduckgo_search", "edge_tts", "fastapi", "faster_whisper",
    "fitz", "google.genai", "httpx", "insightface", "kokoro", "mediapipe",
    "miniaudio", "mss", "numpy", "onnxruntime", "openpyxl", "openwakeword",
    "paddleocr", "pandas", "pdfplumber", "piper", "playwright", "pptx",
    "psutil", "py3langid", "pyautogui", "pycaw", "pydub", "pygetwindow",
    "pymupdf", "pynvml", "pyperclip", "pywinauto", "qrcode", "rapidocr_onnxruntime",
    "reportlab", "requests", "scipy", "send2trash", "sounddevice",
    "speech_recognition", "uvicorn", "vosk", "win32clipboard", "win32com",
    "win32com.client", "wmi", "yaml", "youtube_transcript_api", "yt_dlp",
    "ui", "main",
]

# Include installed internal packages cleanly so dynamic plugins can import core/gui/memory/providers.
hiddenimports: list[str] = []
datas: list[tuple[str, str]] = [
    (str(ROOT / "assets" / "fonts"), "assets/fonts"),
    (str(ROOT / "core" / "prompt.txt"), "core"),
    (str(ROOT / "locales"), "locales"),
    (str(ROOT / "models"), "models"),
    (str(ROOT / "dashboard" / "static"), "dashboard/static"),
]
binaries: list[tuple[str, str]] = []

for pkg in ("core", "gui", "memory", "providers", "agents", "dashboard"):
    if (ROOT / pkg).is_dir():
        try:
            hiddenimports.extend(collect_submodules(pkg))
        except Exception:
            pass

for mod in _CANDIDATE_HIDDEN:
    top = mod.split(".")[0]
    if top in ("ui", "main") or importlib.util.find_spec(top) is not None:
        hiddenimports.append(mod)

# Collect runtime data/DLLs for native & data-file-heavy packages that are installed.
for heavy in ("certifi", "cv2", "ddgs", "google.genai", "mediapipe", "onnxruntime",
              "pymupdf", "sounddevice", "playwright", "rapidocr_onnxruntime"):
    if importlib.util.find_spec(heavy.split(".")[0]) is None:
        continue
    try:
        if heavy in ("certifi", "google.genai"):
            datas.extend(collect_data_files(heavy))
        else:
            d, b, h = collect_all(heavy)
            datas.extend(d)
            binaries.extend(b)
            hiddenimports.extend(h)
    except Exception:
        pass

hiddenimports = sorted(set(hiddenimports))

# Exclude non-Windows / test / dev bloat.
excludes = [
    "pytest", "pytest_asyncio", "unittest", "tkinter",
    "AppKit", "ApplicationServices", "Quartz", "Xlib", "pyatspi",
    "jeepney", "secretstorage",
]

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Veridic",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=str(ROOT / "config" / "jarvis.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="Veridic",
)
