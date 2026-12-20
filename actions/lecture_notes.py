"""Lecture record → transcribe → CBSE notes for Veridic 1.0 (Hindi + English).

One call does the whole loop: records the mic for `duration_s`, saves WAV to
memory/lectures/, transcribes + extracts topics via the shared Gemini ladder,
and mirrors bilingual notes to the HUD content panel. Offline-first: the audio
is always kept even when transcription fails.
"""
from __future__ import annotations

import json
import re
import sys
import time
import wave
from pathlib import Path

from core import gemini


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


_BASE = _base_dir()
_LECT_DIR = _BASE / "memory" / "lectures"


def _log(msg: str, player=None) -> None:
    try:
        print(f"[Lecture] {msg}")
    except UnicodeEncodeError:
        print(("[Lecture] " + msg).encode("ascii", "replace").decode("ascii"))
    if player:
        try:
            player.write_log(f"VERIDIC: {msg}")
        except Exception:
            pass


def _record_wav(duration_s: float) -> tuple[Path | None, str]:
    """Record mono 16kHz WAV. Returns (path, error)."""
    try:
        import sounddevice as sd
    except ImportError:
        return None, "sounddevice not installed"
    secs = max(10.0, min(300.0, float(duration_s or 60.0)))
    sr = 16000
    try:
        frames = sd.rec(int(secs * sr), samplerate=sr, channels=1, dtype="int16")
        sd.wait()
    except Exception as e:
        return None, f"mic record failed: {e}"
    try:
        _LECT_DIR.mkdir(parents=True, exist_ok=True)
        path = _LECT_DIR / f"lecture_{time.strftime('%Y%m%d_%H%M%S')}.wav"
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(sr)
            w.writeframes(frames.tobytes())
        return path, ""
    except Exception as e:
        return None, f"wav save failed: {e}"


def _transcribe(path: Path) -> str:
    """Audio → transcript via Gemini ladder (REST, audio inline)."""
    try:
        from google.genai import types as _gt
    except ImportError:
        return ""
    try:
        data = path.read_bytes()
    except Exception:
        return ""
    if len(data) > 20 * 1024 * 1024:
        return ""  # ~5min cap sanity; larger files need chunking
    try:
        part = _gt.Part.from_bytes(data=data, mime_type="audio/wav")
        resp = gemini.call(
            ["Transcribe this classroom lecture audio word for word. "
             "Reply with the transcript only, no commentary.",
             part],
            tier=gemini.SMART, timeout_ms=120000)
        return (getattr(resp, "text", None) or "").strip()
    except Exception as e:
        print(f"[Lecture] transcribe failed: {e}")
        return ""


def _to_notes(transcript: str, class_name: str) -> str:
    prompt = (
        f"You are a CBSE school teacher. Below is a classroom lecture transcript"
        f"{f' for {class_name}' if class_name else ''}.\n"
        "Produce TWO parts:\n"
        "PART 1 — English: topics covered (bullets), key points, 2-line summary.\n"
        "PART 2 — Hindi: वही विषय-बिंदु, मुख्य बातें, 2-पंक्ति सारांश (सरल हिंदी).\n"
        "Rules: plain text only — NEVER LaTeX. ASCII formulas only (CO2 not CO₂). "
        "Use **bold** for headings (HUD renders it). Under 700 words.\n\n"
        f"TRANSCRIPT:\n{transcript[:12000]}"
    )
    text = gemini.text(prompt, tier=gemini.SMART, timeout_ms=90000, default="")
    return text


def _clean_speech(text: str) -> str:
    t = re.sub(r"\*\*(.+?)\*\*", r"\1", text or "")
    t = t.replace("***", "---")
    return "\n".join(("• " + s[2:].strip()) if s.strip().startswith(("* ", "- ")) else ln
                      for ln, s in ((ln, ln.strip()) for ln in t.split("\n")))


def _list() -> str:
    try:
        files = sorted(_LECT_DIR.glob("lecture_*.wav"))
    except Exception:
        files = []
    if not files:
        return "No lectures recorded yet. / अभी तक कोई लेक्चर रिकॉर्ड नहीं है।"
    lines = []
    for p in files[-10:]:
        try:
            kb = p.stat().st_size // 1024
        except Exception:
            kb = 0
        lines.append(f"• {p.name} ({kb} KB)")
    return "Recorded lectures:\n" + "\n".join(lines) + "\n/ रिकॉर्ड किए गए लेक्चर ऊपर हैं।"


def lecture_notes(parameters: dict, player=None) -> str:
    action = str(parameters.get("action", "record") or "record").strip().lower()
    class_name = str(parameters.get("class_name", "") or "").strip()
    try:
        duration = float(parameters.get("duration_s", 60) or 60)
    except Exception:
        duration = 60.0

    if action == "list":
        msg = _list()
        _log(msg, player)
        return msg
    if action not in ("record", "notes"):
        action = "record"

    _log(f"Recording {duration:.0f}s lecture… speak now. / लेक्चर रिकॉर्ड हो रहा है… बोलिए।", player)
    path, err = _record_wav(duration)
    if path is None:
        msg = f"Recording failed: {err}. / रिकॉर्डिंग विफल: {err}।"
        _log(msg, player)
        return msg

    transcript = _transcribe(path)
    if not transcript:
        msg = (f"Audio saved ({path.name}) but transcription failed — retry notes later. "
               f"/ ऑडियो सहेजा गया ({path.name}), पर ट्रांसक्रिप्शन विफल — बाद में पुनः प्रयास करें।")
        _log(msg, player)
        return msg

    notes = _to_notes(transcript, class_name)
    if not notes:
        msg = (f"Transcript ready ({len(transcript)} chars) but notes failed. "
               f"Audio kept: {path.name}. / ट्रांसक्रिप्ट तैयार है, नोट्स विफल।")
        _log(msg, player)
        return transcript[:1500]

    if player:
        try:
            if hasattr(player, "show_content"):
                player.show_content(f"LECTURE — {(class_name or path.stem)[:32]} (CBSE)", notes[:4000])
        except Exception:
            pass
    _log(f"Lecture notes ready from {path.name} (EN+HI).", player)
    return _clean_speech(notes)[:2000]


TOOL = {
    "name": "lecture_notes",
    "description": (
        "Record a classroom lecture and make CBSE notes (English + Hindi). Use when the user says "
        "record lecture, lecture record karo, notes from lecture. Records the mic, transcribes via "
        "Gemini, extracts topics into bilingual notes on the HUD panel. 'list' shows recordings."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "'record' to capture + transcribe (default), 'list' for recordings.",
                "enum": ["record", "list"],
            },
            "duration_s": {"type": "STRING", "description": "Seconds to record, 10-300 (default 60)"},
            "class_name": {"type": "STRING", "description": "e.g. VII-B Science"},
        },
        "required": [],
    },
    "handler": lecture_notes,
}
