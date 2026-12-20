"""Veridic 1.0 Plugin: Classroom IP Camera & RTSP Stream Controller.

Connects to classroom CCTV, ceiling-mounted IP cameras, or phone streams (RTSP /
HTTP MJPEG), verifies connection, manages presets, and bridges feeds directly
into TEJAS for whole-classroom attendance scanning.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent

_CFG_FILE = _base_dir() / "config" / "api_keys.json"
_CAM_FILE = _base_dir() / "memory" / "ip_cameras.json"

PLUGIN = {
    "name": "ip_camera_stream",
    "description": (
        "Connect, test, and manage classroom IP cameras and CCTV RTSP streams for "
        "monitoring and TEJAS attendance. Supports RTSP, HTTP MJPEG, and DroidCam/IP Webcam. "
        "Triggered when the user says 'connect IP camera', 'switch to ceiling camera', "
        "'test CCTV', 'RTSP stream connect karo', or 'CCTV se attendance lo'."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "'test' check camera stream, 'set_default' save as primary camera, 'list' show saved cameras, 'scan' take attendance via IP camera, 'view' stream to HUD.",
                "enum": ["test", "set_default", "list", "scan", "view"],
            },
            "stream_url": {"type": "STRING", "description": "RTSP or HTTP stream URL, e.g. 'rtsp://admin:1234@192.168.1.50/live' or 'http://192.168.1.5:8080/video'"},
            "camera_name": {"type": "STRING", "description": "Friendly name for this camera, e.g. 'Classroom Ceiling', 'Back Wall'"},
            "duration_s": {"type": "STRING", "description": "Duration to view or scan in seconds (default: 10)"},
        },
        "required": [],
    },
}


def _load_cameras() -> dict:
    if _CAM_FILE.exists():
        try:
            return json.loads(_CAM_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"cameras": []}


def _save_cameras(data: dict) -> None:
    _CAM_FILE.parent.mkdir(parents=True, exist_ok=True)
    _CAM_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _test_stream(url: str, timeout_s: float = 5.0) -> tuple[bool, str]:
    try:
        import cv2
        cap = cv2.VideoCapture(url)
        t_start = time.time()
        while time.time() - t_start < timeout_s:
            if cap.isOpened():
                ret, frame = cap.read()
                if ret and frame is not None:
                    h, w = frame.shape[:2]
                    fps = cap.get(cv2.CAP_PROP_FPS) or 25
                    cap.release()
                    return True, f"Online ({w}x{h} @ {int(fps)}fps)"
            time.sleep(0.2)
        cap.release()
        return False, "Could not read video frames within timeout"
    except Exception as exc:
        return False, str(exc)


def run(parameters: dict, player=None, session_memory=None) -> str:
    raw_action = str(parameters.get("action", "list") or "list").strip().lower()
    stream_url = str(parameters.get("stream_url", "") or "").strip()
    cam_name = str(parameters.get("camera_name", "") or "").strip()

    try:
        duration_s = float(parameters.get("duration_s", 10) or 10)
    except (ValueError, TypeError):
        duration_s = 10.0

    cam_data = _load_cameras()
    cameras = cam_data.get("cameras", [])

    if not stream_url and cam_name:
        for c in cameras:
            if cam_name.lower() in c.get("name", "").lower():
                stream_url = c.get("url", "")
                break

    if not stream_url and cameras and raw_action in ("test", "view", "scan"):
        stream_url = cameras[0].get("url", "")
        cam_name = cam_name or cameras[0].get("name", "Default IP Cam")

    if raw_action == "list" or (not stream_url and raw_action not in ("set_default",)):
        if not cameras:
            return "Sir, abhi tak koi IP camera configured nahi hai. Ek RTSP URL dekar 'set_default' ya 'test' karein."
        c_lines = [f"• {c.get('name')}: {c.get('url')[:45]}..." for c in cameras]
        res = f"Saved IP Cameras ({len(cameras)}):\n" + "\n".join(c_lines)
        if player:
            try:
                player.write_log(f"Veridic 1.0: {res}")
            except Exception:
                pass
        return res

    if raw_action in ("test", "check"):
        if not stream_url:
            return "Sir, test karne ke liye RTSP stream URL zaroori hai."
        if player:
            try:
                player.write_log(f"Veridic 1.0: Testing IP camera stream: {stream_url[:40]}...")
            except Exception:
                pass
        ok, detail = _test_stream(stream_url)
        if ok:
            # Auto save if name provided
            if cam_name:
                cameras = [c for c in cameras if c.get("name") != cam_name]
                cameras.append({"name": cam_name, "url": stream_url})
                _save_cameras({"cameras": cameras})
            return f"Sir, IP Camera '{cam_name or 'Stream'}' successfully connect ho gaya hai. Status: {detail}."
        else:
            return f"Sir, IP Camera connect nahi ho paya: {detail}. IP address aur network check karein."

    if raw_action == "set_default":
        if not stream_url:
            return "Sir, default set karne ke liye RTSP stream URL zaroori hai."
        name = cam_name or f"Camera {len(cameras)+1}"
        cameras = [c for c in cameras if c.get("url") != stream_url]
        cameras.insert(0, {"name": name, "url": stream_url, "default": True})
        _save_cameras({"cameras": cameras})

        # Save to api_keys.json config
        if _CFG_FILE.exists():
            try:
                cfg = json.loads(_CFG_FILE.read_text(encoding="utf-8"))
                cfg["tejas_camera_source"] = stream_url
                _CFG_FILE.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
            except Exception:
                pass
        return f"Sir, '{name}' ko default camera set kar diya hai. Ab TEJAS scan isi stream se hoga."

    if raw_action in ("scan", "scan_attendance"):
        try:
            from actions import tejas_engine as engine
            from actions import tejas_control as control
            if player:
                try:
                    player.write_log(f"Veridic 1.0: Starting TEJAS attendance scan via IP camera ({stream_url[:35]}...)...")
                except Exception:
                    pass
            # Trigger tejas scan with stream url as camera index
            res = engine.run_scan(duration_s=duration_s, camera_index=stream_url, log=lambda m: player.write_log(f"Veridic 1.0: {m}") if player else None)
            if "error" in res:
                return f"Sir, IP camera scan error: {res['error']}"
            control._send_n8n_webhook(res, player)
            p_len = len(res.get("present", []))
            a_len = len(res.get("absent", []))
            return f"Sir, IP camera se attendance poori ho gayi hai: {p_len} present, {a_len} absent. Telegram report bhej di hai."
        except Exception as e:
            return f"Sir, IP camera attendance scan mein issue aaya: {e}"

    if raw_action == "view":
        # Stream frames to HUD
        try:
            import cv2
            cap = cv2.VideoCapture(stream_url)
            if not cap.isOpened():
                return f"Sir, camera stream open nahi ho saki: {stream_url}"
            t_end = time.time() + duration_s
            while time.time() < t_end:
                ret, frame = cap.read()
                if ret and frame is not None and player and hasattr(player, "set_camera_frame"):
                    player.set_camera_frame(frame)
                time.sleep(0.04)
            cap.release()
            if player and hasattr(player, "set_camera_frame"):
                player.set_camera_frame(None)
            return f"Sir, IP camera stream {int(duration_s)}s ke liye HUD par display kar di gayi hai."
        except Exception as e:
            return f"Sir, stream playback error: {e}"

    return "Done."
