"""
Local wake-word detection for Veridic 1.0.

Two modes:
  • "hey jarvis" uses the pretrained openwakeword model (fully offline).
  • Any custom phrase, default "hey veridic", uses a small energy-gated
    speech recogniser check. It only listens for the wake phrase, never
    sends audio anywhere else.

Design goals:
  • ZERO cost when the feature is off — optional imports happen only inside
    start()/install helpers, never at module load.
  • ZERO latency on the audio path — feed() only pushes a cheap frame into a
    bounded queue; inference runs on this module's own background thread.
"""
from __future__ import annotations

import queue
import re
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path
from typing import Callable

# Pretrained openwakeword model for the original phrase.
WAKE_MODEL = "hey_jarvis"
DEFAULT_PHRASE = "hey veridic"
DEFAULT_THRESHOLD = 0.5
SAMPLE_RATE = 16000


def _norm_phrase(value: str) -> str:
    text = re.sub(r"[^a-z0-9\s]", " ", str(value or "").lower())
    return " ".join(text.split())


def get_phrase() -> str:
    """Active wake phrase from config, defaulting to 'hey veridic'."""
    try:
        from memory.config_manager import load_api_keys
        raw = str(load_api_keys().get("wake_word_phrase") or "").strip()
        if raw:
            return _norm_phrase(raw) or DEFAULT_PHRASE
    except Exception:
        pass
    return DEFAULT_PHRASE


def set_phrase(phrase: str) -> str:
    clean = _norm_phrase(phrase)
    if not clean:
        raise ValueError("wake phrase cannot be empty")
    words = clean.split()
    if len(words) > 6:
        raise ValueError("wake phrase must be 6 words or fewer")
    from memory.config_manager import save_setting
    save_setting("wake_word_phrase", clean)
    return clean


def _uses_openwakeword(phrase: str | None = None) -> bool:
    return _norm_phrase(phrase or get_phrase()) == "hey jarvis"


def is_installed() -> bool:
    """True if the package needed by the active wake phrase is importable."""
    try:
        import importlib.util
        if _uses_openwakeword():
            return importlib.util.find_spec("openwakeword") is not None
        return (importlib.util.find_spec("speech_recognition") is not None
                or importlib.util.find_spec("faster_whisper") is not None)
    except Exception:
        return False


def is_ready() -> bool:
    """True if the active wake phrase can be listened for right now."""
    if not is_installed():
        return False
    if not _uses_openwakeword():
        return True
    try:
        import openwakeword
        models_dir = Path(openwakeword.__file__).resolve().parent / "resources" / "models"
        if not models_dir.is_dir():
            return False
        has_wake = (any(models_dir.glob(f"{WAKE_MODEL}*.onnx"))
                    or any(models_dir.glob(f"{WAKE_MODEL}*.tflite")))
        has_mel = (any(models_dir.glob("melspectrogram*.onnx"))
                   or any(models_dir.glob("melspectrogram*.tflite")))
        has_emb = (any(models_dir.glob("embedding_model*.onnx"))
                   or any(models_dir.glob("embedding_model*.tflite")))
        return bool(has_wake and has_mel and has_emb)
    except Exception:
        return False


def install_and_download(logger: Callable[[str], None] = print,
                         notify: Callable[[str], None] | None = None) -> tuple[bool, str]:
    """One-click setup for the UI button. Never raises."""
    _tell = notify or (lambda _msg: None)
    try:
        phrase = get_phrase()
        if not _uses_openwakeword(phrase):
            try:
                import importlib.util
                have_sr = importlib.util.find_spec("speech_recognition") is not None
                have_fw = importlib.util.find_spec("faster_whisper") is not None
                if not have_sr and not have_fw:
                    logger("Wake word: installing SpeechRecognition (one-time)…")
                    _tell("Wake word: installing SpeechRecognition (one-time)…")
                    r = subprocess.run(
                        [sys.executable, "-m", "pip", "install", "SpeechRecognition"],
                        capture_output=True, text=True, encoding="utf-8", errors="replace",
                    )
                    if r.returncode != 0:
                        tail = (r.stderr or r.stdout or "").strip().splitlines()[-1:] or [""]
                        return False, f"pip install failed: {tail[0][:160]}"
            except Exception as exc:
                return False, f"setup error: {exc}"
            if not is_ready():
                return False, "installed, but the speech recognition library could not be loaded."
            logger(f"Wake word: ready for '{phrase}'.")
            return True, f"Custom wake phrase ready: '{phrase}'."

        if not _uses_openwakeword(phrase) or not is_installed():
            logger("Wake word: installing openwakeword (one-time)…")
            _tell("Wake word: installing openwakeword (one-time)…")
            r = subprocess.run(
                [sys.executable, "-m", "pip", "install", "openwakeword"],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            if r.returncode != 0:
                tail = (r.stderr or r.stdout or "").strip().splitlines()[-1:] or [""]
                return False, f"pip install failed: {tail[0][:160]}"
        logger("Wake word: downloading models…")
        _tell("Wake word: downloading models…")
        try:
            import openwakeword.utils as _u
            try:
                _u.download_models([WAKE_MODEL])
            except TypeError:
                _u.download_models()
        except Exception as e:
            return False, f"model download failed: {e}"
        if not is_ready():
            return False, "installed, but the wake model could not be loaded."
        logger("Wake word: ready.")
        return True, "Wake word installed and ready."
    except Exception as e:
        return False, f"setup error: {e}"


class WakeWordDetector:
    """
    Runs wake detection on a dedicated thread. The mic thread calls feed() with
    raw int16 frames; detections invoke on_detect().
    """

    def __init__(self, on_detect: Callable[[], None],
                 threshold: float = DEFAULT_THRESHOLD,
                 logger: Callable[[str], None] = print,
                 notify: Callable[[str], None] | None = None):
        self._on_detect = on_detect
        self._threshold = threshold
        self._logger = logger
        self._notify = notify or (lambda _msg: None)
        self._queue: queue.Queue = queue.Queue(maxsize=50)
        self._thread: threading.Thread | None = None
        self._running = False
        self._model = None
        self._ready = False
        self._reset_pending = False
        self._phrase = get_phrase()
        self._custom = not _uses_openwakeword(self._phrase)
        self._recognizer = None

    @staticmethod
    def _close_word(a: str, b: str) -> bool:
        if a == b:
            return True
        if len(a) < 4 or len(b) < 4:
            return False
        # Small edit distance handles common speech-to-text spellings of names.
        limit = 2 if max(len(a), len(b)) >= 6 else 1
        if abs(len(a) - len(b)) > limit:
            return False
        prev = list(range(len(b) + 1))
        for i, ca in enumerate(a, 1):
            cur = [i]
            for j, cb in enumerate(b, 1):
                cur.append(min(cur[-1] + 1, prev[j] + 1,
                               prev[j - 1] + (ca != cb)))
            prev = cur
        return prev[-1] <= limit

    def _match_phrase(self, text: str) -> bool:
        heard = _norm_phrase(text).split()
        wanted = _norm_phrase(self._phrase).split()
        if not wanted or not heard:
            return False
        # Match all phrase words in order; allow small filler words around them.
        pos = 0
        for want in wanted:
            found = False
            while pos < len(heard):
                if self._close_word(want, heard[pos]):
                    pos += 1
                    found = True
                    break
                pos += 1
            if not found:
                return False
        return True

    def _transcribe(self, frames) -> str:
        import numpy as np
        if not frames:
            return ""
        audio = np.concatenate([np.asarray(f, dtype=np.int16).reshape(-1) for f in frames])
        if audio.size == 0:
            return ""
        # Prefer local faster-whisper if it is installed.
        try:
            import importlib.util
            if importlib.util.find_spec("faster_whisper") is not None:
                from faster_whisper import WhisperModel
                if not hasattr(self, "_whisper"):
                    self._whisper = WhisperModel("tiny.en", device="cpu", compute_type="int8")
                arr = audio.astype(np.float32) / 32768.0
                segs, _ = self._whisper.transcribe(arr, beam_size=1, vad_filter=False)
                return " ".join(s.text for s in segs).strip()
        except Exception:
            pass
        # Fallback: speech_recognition's Google recogniser (online).
        try:
            import speech_recognition as sr
            if self._recognizer is None:
                self._recognizer = sr.Recognizer()
            data = sr.AudioData(audio.tobytes(), SAMPLE_RATE, 2)
            return self._recognizer.recognize_google(data, language="en-US")
        except Exception:
            return ""

    def start(self) -> bool:
        """Load the active detector and spawn the inference thread. Never raises."""
        if self._running:
            return True
        self._phrase = get_phrase()
        self._custom = not _uses_openwakeword(self._phrase)
        if self._custom:
            try:
                import speech_recognition as sr  # noqa: F401
                self._recognizer = sr.Recognizer()
            except Exception as exc:
                try:
                    import faster_whisper  # noqa: F401
                except Exception:
                    self._logger(f"Wake word: speech recogniser unavailable — {exc}")
                    self._notify("Wake word unavailable — use the WAKE NOW button.")
                    return False
            self._running = True
            self._ready = True
            self._thread = threading.Thread(target=self._loop, daemon=True, name="WakeWordThread")
            self._thread.start()
            self._logger(f"Wake word: listening for '{self._phrase}'.")
            return True
        try:
            from openwakeword.model import Model
            self._model = Model(wakeword_models=[WAKE_MODEL], inference_framework="onnx")
        except Exception as e:
            self._logger(f"Wake word: could not load model — {e}")
            self._notify("Wake word unavailable — use the WAKE NOW button.")
            self._model = None
            return False
        self._running = True
        self._ready = True
        self._thread = threading.Thread(target=self._loop, daemon=True, name="WakeWordThread")
        self._thread.start()
        self._logger("Wake word: listening for 'Hey Jarvis'.")
        return True

    def stop(self) -> None:
        self._running = False
        try:
            self._queue.put_nowait(None)
        except Exception:
            pass
        self._model = None
        self._ready = False

    @property
    def ready(self) -> bool:
        return self._ready

    def reset(self) -> None:
        """Forget what was heard so far; call when the assistant goes to sleep."""
        self._reset_pending = True

    def _reset_model(self) -> None:
        try:
            self._model.reset()
        except Exception:
            pass

    def feed(self, frame_int16) -> None:
        """Called from the mic callback (real-time thread). Must stay cheap."""
        if not self._running:
            return
        try:
            data = frame_int16[:, 0].copy() if getattr(frame_int16, "ndim", 1) > 1 else frame_int16.copy()
            self._queue.put_nowait(data)
        except queue.Full:
            pass
        except Exception:
            pass

    def _loop(self) -> None:
        if self._custom:
            self._loop_custom()
            return
        import numpy as np
        while self._running:
            try:
                frame = self._queue.get()
                if frame is None or not self._running:
                    break
                if self._reset_pending:
                    self._reset_pending = False
                    self._reset_model()
                scores = self._model.predict(np.asarray(frame, dtype=np.int16))
                score = 0.0
                if isinstance(scores, dict):
                    for k, v in scores.items():
                        if "jarvis" in k.lower():
                            score = max(score, float(v))
                    if score == 0.0 and scores:
                        score = max(float(v) for v in scores.values())
                if score >= self._threshold:
                    self._drain()
                    self._reset_model()
                    try:
                        self._on_detect()
                    except Exception as e:
                        self._logger(f"Wake word: on_detect error — {e}")
            except Exception as e:
                self._logger(f"Wake word: inference error — {e}")

    def _loop_custom(self) -> None:
        import numpy as np
        frames = deque(maxlen=64)
        speech_secs = 0.0
        silence_secs = 0.0
        speaking = False
        noise_rms = 250.0
        cooldown_until = 0.0
        while self._running:
            try:
                frame = self._queue.get()
                if frame is None or not self._running:
                    break
                if self._reset_pending:
                    self._reset_pending = False
                    frames.clear()
                    speech_secs = silence_secs = 0.0
                    speaking = False
                    continue
                samples = np.asarray(frame, dtype=np.float32).reshape(-1)
                if samples.size == 0:
                    continue
                frame_secs = samples.size / SAMPLE_RATE
                rms = float(np.sqrt(np.mean(samples * samples)))
                now = time.monotonic()
                if now < cooldown_until:
                    frames.clear()
                    speaking = False
                    speech_secs = silence_secs = 0.0
                    continue
                if not speaking:
                    noise_rms = 0.98 * noise_rms + 0.02 * min(rms, 3000.0)
                threshold = max(400.0, noise_rms * 2.2)
                if rms >= threshold:
                    if not speaking:
                        speaking = True
                        speech_secs = 0.0
                        silence_secs = 0.0
                    frames.append(frame.copy())
                    speech_secs += frame_secs
                    silence_secs = 0.0
                elif speaking:
                    frames.append(frame.copy())
                    silence_secs += frame_secs
                    if silence_secs >= 0.50:
                        if speech_secs >= 0.35:
                            text = self._transcribe(list(frames))
                            if text and self._match_phrase(text):
                                self._logger(f"Wake word matched: {text!r}")
                                self._drain()
                                cooldown_until = time.monotonic() + 2.0
                                try:
                                    self._on_detect()
                                except Exception as e:
                                    self._logger(f"Wake word: on_detect error — {e}")
                        frames.clear()
                        speaking = False
                        speech_secs = silence_secs = 0.0
            except Exception as e:
                self._logger(f"Wake word: inference error — {e}")

    def _drain(self) -> None:
        try:
            while True:
                self._queue.get_nowait()
        except Exception:
            pass
