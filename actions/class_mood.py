"""Shikshak-style classroom engagement check for Veridic 1.0.

Real-time attention signal from the webcam: faces visible + smile/activity
heuristic → focus index. Honest estimate (no emotion AI model bundled), fully
local — no frames leave the machine, nothing uploaded.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path


def _log(msg: str, player=None) -> None:
    try:
        print(f"[Mood] {msg}")
    except UnicodeEncodeError:
        print(("[Mood] " + msg).encode("ascii", "replace").decode("ascii"))
    if player:
        try:
            player.write_log(f"VERIDIC: {msg}")
        except Exception:
            pass


def _sample(duration_s: float = 12.0) -> dict:
    try:
        import cv2
    except ImportError:
        return {"ok": False, "reason": "opencv (cv2) not installed"}
    try:
        face_path = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
        smile_path = Path(cv2.data.haarcascades) / "haarcascade_smile.xml"
    except Exception:
        return {"ok": False, "reason": "haar data missing"}
    face_cascade = cv2.CascadeClassifier(str(face_path))
    smile_cascade = cv2.CascadeClassifier(str(smile_path)) if smile_path.is_file() else None
    if face_cascade.empty():
        return {"ok": False, "reason": "cascade load failed"}

    cam_idx = 0
    try:
        import json as _j
        cfg = _j.loads((Path(__file__).resolve().parent.parent / "config" / "api_keys.json").read_text(encoding="utf-8"))
        cam_idx = int(cfg.get("camera_index", 0))
    except Exception:
        pass
    try:
        backend = cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_ANY
    except AttributeError:
        backend = 0
    cap = cv2.VideoCapture(cam_idx, backend)
    if not cap.isOpened():
        cap = cv2.VideoCapture(0)
    if not cap.isOpened():
        return {"ok": False, "reason": "camera not available"}

    faces_hist, smile_hist, frames = [], [], 0
    t_end = time.time() + max(5.0, min(60.0, float(duration_s or 12.0)))
    try:
        while time.time() < t_end:
            ok, frame = cap.read()
            if not ok or frame is None:
                time.sleep(0.2)
                continue
            frames += 1
            try:
                gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                faces = face_cascade.detectMultiScale(gray, scaleFactor=1.15, minNeighbors=5, minSize=(60, 60))
                faces_hist.append(len(faces))
                smiles = 0
                if smile_cascade is not None:
                    for (x, y, w, h) in faces[:6]:
                        roi = gray[y:y + h, x:x + w]
                        s = smile_cascade.detectMultiScale(roi, scaleFactor=1.7, minNeighbors=22, minSize=(25, 25))
                        smiles += len(s)
                smile_hist.append(smiles)
            except Exception:
                pass
            time.sleep(0.3)
    finally:
        try:
            cap.release()
        except Exception:
            pass
    if not faces_hist:
        return {"ok": False, "reason": "no frames captured"}
    avg_faces = sum(faces_hist) / len(faces_hist)
    max_faces = max(faces_hist)
    smile_rate = (sum(1 for s in smile_hist if s > 0) / len(smile_hist)) if smile_hist else 0.0
    # Heuristic focus index 0-100: stable face presence + some activity.
    stability = 1.0 - (max(0.0, (max_faces - avg_faces)) / max(1.0, max_faces))
    focus = int(max(0, min(100, round(100 * (0.65 * stability + 0.35 * min(1.0, avg_faces / max(1.0, max_faces)) + 0.1 * smile_rate)))))
    return {"ok": True, "avg_faces": round(avg_faces, 1), "max_faces": max_faces,
            "frames": frames, "smile_rate": round(smile_rate, 2), "focus": focus}


def class_mood(parameters: dict, player=None) -> str:
    action = str(parameters.get("action", "check") or "check").strip().lower()
    class_name = str(parameters.get("class_name", "") or "").strip() or "Class"
    try:
        duration = float(parameters.get("duration_s", 12) or 12)
    except Exception:
        duration = 12.0
    if action not in ("check", "watch"):
        action = "check"
    if action == "watch":
        duration = max(duration, 25.0)

    _log(f"Checking engagement for {class_name}… / {class_name} की सक्रियता देखी जा रही है…", player)
    res = _sample(duration)
    if not res.get("ok"):
        msg = (f"Engagement check unavailable: {res.get('reason')}. "
               f"/ सक्रियता जांच उपलब्ध नहीं: {res.get('reason')}।")
        _log(msg, player)
        return msg

    focus = res["focus"]
    if focus >= 70:
        verdict_en, verdict_hi = "Class looks engaged.", "कक्षा सक्रिय दिख रही है।"
    elif focus >= 40:
        verdict_en, verdict_hi = "Mixed attention — consider a quick question break.", "मिली-जुली एकाग्रता — एक छोटा प्रश्न पूछकर देखिए।"
    else:
        verdict_en, verdict_hi = "Low engagement — topic may be losing students.", "कम जुड़ाव — विषय छात्रों से छूट रहा हो सकता है।"
    full = (f"{class_name} focus index: {focus}/100. Faces ~{res['avg_faces']} "
            f"(max {res['max_faces']}, {res['frames']} frames). {verdict_en}\n"
            f"{class_name} फोकस इंडेक्स: {focus}/100. चेहरे ~{res['avg_faces']}। {verdict_hi}\n"
            f"(Heuristic estimate, local only — no video stored. / अनुमानित मान, केवल स्थानीय।)")
    if player:
        try:
            if hasattr(player, "show_content"):
                player.show_content(f"ENGAGEMENT — {class_name[:28]}", full)
        except Exception:
            pass
    _log(full, player)
    return full


TOOL = {
    "name": "class_mood",
    "description": (
        "Shikshak-style classroom engagement check. Use when the user says check mood, "
        "focus, dhyaan, engagement, class active hai kya. Samples the webcam briefly and "
        "returns a 0-100 focus index with advice. Local-only heuristic, no video stored. "
        "Always replies in English + Hindi."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "'check' quick (~12s, default), 'watch' longer (~25s+).",
                "enum": ["check", "watch"],
            },
            "class_name": {"type": "STRING", "description": "e.g. VII-B"},
            "duration_s": {"type": "STRING", "description": "Seconds to sample, 5-60"},
        },
        "required": [],
    },
    "handler": class_mood,
}
