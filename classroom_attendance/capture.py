"""Dedicated capture thread. Holds one latest frame and drops stale frames.

The OpenCV capture is opened by core.cameras, which owns camera choice and the
single-owner claim. This module never calls cv2.VideoCapture itself.
"""
from __future__ import annotations

import threading
import time

from classroom_attendance.config import resolve_path


class LatestFrameCapture:
    """Reader thread + one-slot mailbox (never a queue)."""

    def __init__(self, cap, on_frame=None):
        self.cap = cap
        self.on_frame = on_frame
        self._cond = threading.Condition()
        self._latest = None
        self._seq = 0
        self._stop = threading.Event()
        self._thread = None
        self.frames = 0
        self.dropped = 0
        self.last_error = ""

    def start(self):
        self._thread = threading.Thread(target=self._read_loop, name="classroom-capture", daemon=True)
        self._thread.start()
        return self

    def _read_loop(self):
        while not self._stop.is_set():
            try:
                ok, frame = self.cap.read()
            except Exception as exc:
                self.last_error = f"{type(exc).__name__}: {exc}"
                ok, frame = False, None
            if not ok or frame is None:
                self.last_error = "camera returned no frame"
                time.sleep(0.02)
                continue
            with self._cond:
                if self._latest is not None:
                    self.dropped += 1
                self._latest = frame
                self._seq += 1
                self._cond.notify_all()
            self.frames += 1

    def latest(self, timeout: float = 0.5):
        """Block until a new frame arrives, or return None on timeout/stop."""
        with self._cond:
            if not self._cond.wait_for(lambda: self._latest is not None or self._stop.is_set(), timeout):
                return None
            if self._stop.is_set():
                return None
            frame, self._latest = self._latest, None
            return frame

    def stop(self):
        self._stop.set()
        with self._cond:
            self._cond.notify_all()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        try:
            self.cap.release()
        except Exception:
            pass


def open_configured_camera(cfg: dict):
    """Open the classroom camera through core.cameras. Respects other camera users."""
    from core import cameras
    cam = cfg["camera"]
    source = str(cam.get("source", "core")).lower()
    owner = "classroom_attendance"
    if not cameras.claim(owner, source=source, index=cam.get("index"), url=cam.get("rtsp_url", "")):
        return None
    cap = None
    try:
        if source == "rtsp":
            cap = cameras.open_rtsp(str(cam.get("rtsp_url") or ""))
        elif source == "usb":
            cap = cameras.open_usb(int(cam.get("index", 0)), int(cam.get("width", 1920)),
                                   int(cam.get("height", 1080)), int(cam.get("fps", 30)),
                                   str(cam.get("fourcc", "MJPG")))
        else:
            # "core": the camera chosen in the app. If it is the user's only
            # webcam, use separate_from_webcam to decide whether sharing is allowed.
            if not cam.get("separate_from_webcam", True) and cameras.other_camera_user(owner):
                cap = None
            else:
                idx = cameras.chosen()
                cap = cameras.open_usb(int(idx if idx is not None else cam.get("index", 0)),
                                       int(cam.get("width", 1920)), int(cam.get("height", 1080)),
                                       int(cam.get("fps", 30)), str(cam.get("fourcc", "MJPG")))
        if cap is None or not cap.isOpened():
            if cap is not None:
                cap.release()
            cameras.release(owner)
            return None
        # Drop old buffered frames.
        try:
            cap.set(cameras_prop_buffersize(), 1)
        except Exception:
            pass
        return cap
    except Exception:
        if cap is not None:
            cap.release()
        cameras.release(owner)
        return None


def cameras_prop_buffersize():
    from core import cameras
    return cameras.buffersize_prop()
