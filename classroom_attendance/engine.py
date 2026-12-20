"""FaceEngine — offline classroom attendance pipeline.

Public API: start(), stop(), enroll(), identify_frame(), delete_person(), wipe_all(),
status(), events(), subscribe(). Heavy imports are loaded in start()/first use.
"""
from __future__ import annotations

import json
import threading
import time
from collections import Counter, deque
from pathlib import Path

from classroom_attendance.align import align_face
from classroom_attendance.attendance import AttendanceManager
from classroom_attendance.config import data_dir, load_config, resolve_path
from classroom_attendance.detectors import make_detector, merge_detections
from classroom_attendance.recognizers import make_recognizer
from classroom_attendance.store import Store
from classroom_attendance.tracker import Tracker


class FaceEngine:
    def __init__(self, config_path: str | Path | None = None):
        self.cfg = load_config(config_path)
        self._started = False
        self._lock = threading.RLock()
        self._detector = None
        self._recognizer = None
        self._liveness = None
        self._capture = None
        self._tracker = Tracker(max_tracks=int(self.cfg["pipeline"].get("max_tracks", 80)))
        self._frame_i = 0
        self._last_frame = None
        self._events: deque = deque(maxlen=500)
        self._subscribers: list = []
        self._gallery_cache: dict[str, object] = {}
        self._indicator_active = False
        self._claims_camera = False
        self._want_camera = False

    # -- lifecycle -------------------------------------------------------------
    def start(self, camera: bool = True):
        """Load models and, when asked, start the latest-frame camera thread."""
        with self._lock:
            if self._started:
                return self
            self._load_models()
            self._store = Store(data_dir(self.cfg), bool(self.cfg["storage"].get("encrypt_at_rest", True)))
            self._store.prune(int(self.cfg["attendance"].get("retention_days", 365)))
            self._attendance = AttendanceManager(self._store, self.cfg)
            self._reload_gallery()
            self._started = True
        self._want_camera = bool(camera)
        if camera:
            self._start_capture()
        return self

    def _load_models(self):
        self._detector = make_detector(self.cfg)
        self._recognizer = make_recognizer(self.cfg)
        liveness = None
        if self.cfg["pipeline"].get("liveness"):
            liveness = _Liveness(self.cfg)
            if not liveness.available:
                print("[Attendance] Liveness is on, but no model works. Faces will be unverified.")
        self._liveness = liveness

    def stop(self) -> None:
        self.stop_session()
        self._stop_capture()
        with self._lock:
            for obj in (self._detector, self._recognizer, self._liveness):
                try:
                    obj and obj.close()
                except Exception:
                    pass
            self._detector = self._recognizer = self._liveness = None
            self._started = False
        self._set_indicator(False)

    def _ensure_started(self):
        if not self._started:
            raise RuntimeError("FaceEngine.start() has not been called.")

    def _start_capture(self):
        from classroom_attendance.capture import LatestFrameCapture, open_configured_camera
        self._stop_capture()
        cap = open_configured_camera(self.cfg)
        if cap is None:
            raise RuntimeError("Camera could not be opened, or another camera feature holds it.")
        self._capture = LatestFrameCapture(cap, on_frame=self._on_camera_frame)
        self._capture.start()
        self._set_indicator(True)

    def stop_camera(self) -> None:
        """Release the classroom camera (keeps models loaded)."""
        self._want_camera = False
        self._stop_capture()

    def start_camera(self) -> bool:
        """Open the configured classroom camera. False if unavailable or claimed."""
        self._ensure_started()
        self._want_camera = True
        try:
            self._start_capture()
            return self._capture is not None
        except Exception as exc:
            self._want_camera = False
            print(f"[Attendance] Camera did not start: {exc}")
            return False

    def _stop_capture(self):
        if self._capture is not None:
            self._capture.stop()
            self._capture = None
        self._set_indicator(False)

    def _on_camera_frame(self, frame):
        try:
            self.identify_frame(frame)
        except Exception as exc:
            self._emit({"type": "error", "message": f"{type(exc).__name__}: {exc}"})

    def _set_indicator(self, active: bool):
        """Visible 'recognition active' state through the app's sensor strip."""
        if active == self._indicator_active:
            return
        self._indicator_active = active
        try:
            from core import sensors
            if active:
                sensors.start("classroom_attendance", "camera", stop=self.stop)
            else:
                sensors.stop("classroom_attendance")
        except Exception:
            pass

    # -- events ----------------------------------------------------------------
    def subscribe(self, fn):
        self._subscribers.append(fn)

    def _emit(self, event: dict):
        event.setdefault("ts", time.time())
        self._events.append(event)
        for fn in list(self._subscribers):
            try:
                fn(event)
            except Exception:
                pass

    def events(self, since: int = 0) -> list[dict]:
        items = list(self._events)
        return items[since:] if since else items

    # -- gallery ---------------------------------------------------------------
    def _reload_gallery(self):
        import numpy as np
        cache = {}
        for pid, rec in self._store.people().items():
            arr = np.asarray([t["embedding"] for t in rec.get("templates", [])], dtype=np.float32)
            if len(arr):
                arr /= np.maximum(np.linalg.norm(arr, axis=1, keepdims=True), 1e-12)
                cache[pid] = arr
        self._gallery_cache = cache

    def _match(self, embedding):
        import numpy as np
        if not self._gallery_cache:
            return "unknown", 0.0, 0.0
        scores = []
        for pid, mat in self._gallery_cache.items():
            sims = mat @ embedding
            scores.append((float(sims.max()), pid))
        scores.sort(reverse=True)
        top_sim, top_id = scores[0]
        second = scores[1][0] if len(scores) > 1 else 0.0
        margin = top_sim - second
        p = self.cfg["pipeline"]
        if top_sim >= float(p["match_threshold"]) and margin >= float(p["match_margin"]):
            return top_id, top_sim, margin
        return "unknown", top_sim, margin

    # -- quality gate ----------------------------------------------------------
    def _quality(self, frame, det) -> dict:
        import cv2
        h, w = frame.shape[:2]
        x1, y1, x2, y2 = [int(round(v)) for v in det.bbox]
        x1, y1, x2, y2 = max(0, x1), max(0, y1), min(w, x2), min(h, y2)
        fw, fh = x2 - x1, y2 - y1
        if fw < 8 or fh < 8:
            return {"ok": False, "reason": "too_far", "face_width": max(0, fw), "blur": 0.0,
                    "pose": 99.0, "score": float(det.score), "quality": 0.0}
        crop = frame[y1:y2, x1:x2]
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        blur = float(cv2.Laplacian(gray, cv2.CV_64F).var())
        lm = det.landmarks.astype("float32")
        iod = float(abs(lm[1][0] - lm[0][0])) + 1e-6
        mid_x, mid_y = (lm[0][0] + lm[1][0]) / 2.0, (lm[0][1] + lm[1][1]) / 2.0
        yaw = abs(float(lm[2][0] - mid_x) / iod) * 70.0
        # The nose sits about 0.35 inter-ocular distances below the eye line on
        # a frontal face. Only the excess counts as pitch; otherwise a normal
        # frontal face reads as a large angle.
        pitch = max(0.0, abs(float(lm[2][1] - mid_y)) - 0.35 * iod) / iod * 60.0
        pose = max(yaw, pitch)
        p = self.cfg["pipeline"]
        reason = "ok"
        if fw < int(p["min_face_px"]):
            reason = "too_far"
        elif blur < float(p["min_blur"]):
            reason = "blur"
        elif pose > float(p["max_pose_deg"]):
            reason = "pose"
        elif det.score < float(p["detect_score"]):
            reason = "score"
        q = (fw / max(int(p["min_face_px"]), 1)) * min(1.0, blur / 200.0) * max(0.1, 1.0 - pose / 90.0)
        return {"ok": reason == "ok", "reason": reason, "face_width": int(fw), "blur": round(blur, 2),
                "pose": round(pose, 1), "score": round(float(det.score), 4), "quality": round(float(q), 4),
                "bbox": (x1, y1, x2, y2)}

    # -- detection with rotating tiles ----------------------------------------
    def _tiles(self, w: int, h: int):
        p = self.cfg["pipeline"]
        rows, cols = p.get("tile_grid", [2, 2])
        rows, cols = max(1, int(rows)), max(1, int(cols))
        overlap = float(p.get("tile_overlap", 0.2))
        tw = int(w / (cols - (cols - 1) * overlap))
        th = int(h / (rows - (rows - 1) * overlap))
        sx, sy = int(tw * (1 - overlap)), int(th * (1 - overlap))
        out = []
        for r in range(rows):
            for c in range(cols):
                x1 = min(c * sx, w - tw)
                y1 = min(r * sy, h - th)
                out.append((max(0, x1), max(0, y1), min(w, x1 + tw), min(h, y1 + th)))
        return out

    def detect(self, frame, tiles: bool = True):
        from classroom_attendance.detectors import Detection
        h, w = frame.shape[:2]
        p = self.cfg["pipeline"]
        main = self._detector.detect(frame)
        every = int(p.get("tile_every", 0))
        if tiles and every > 0:
            all_tiles = self._tiles(w, h)
            if all_tiles:
                x1, y1, x2, y2 = all_tiles[(self._frame_i // every) % len(all_tiles)]
                crop = frame[y1:y2, x1:x2]
                extra = []
                for d in self._detector.detect(crop, float(p.get("tile_score", 0.45))):
                    bx1, by1, bx2, by2 = d.bbox
                    lm = d.landmarks.copy() + [x1, y1]
                    extra.append(Detection((bx1 + x1, by1 + y1, bx2 + x1, by2 + y1), lm, d.score))
                main = merge_detections(main, extra)
        return main

    # -- identification --------------------------------------------------------
    def identify_frame(self, frame, now: float | None = None, tiles: bool = True) -> list[dict]:
        """Process one BGR frame. Returns one result per active track."""
        self._ensure_started()
        import numpy as np
        now = time.monotonic() if now is None else now
        self._frame_i += 1
        self._last_frame = frame
        detections = self.detect(frame, tiles=tiles)
        with self._lock:
            tracks = self._tracker.update(detections, now)
            p = self.cfg["pipeline"]
            to_embed, payload = [], []
            active = []
            for tr in tracks:
                q = self._quality(frame, type("D", (), {"bbox": tr.bbox, "landmarks": tr.landmarks,
                                                          "score": tr.score})())
                tr.quality = q
                if q["ok"]:
                    self._keep_crop(tr, frame, q)
                reverify = float(p.get("reverify_seconds", 8.0))
                need = (tr.embedding is None or q["ok"] and now - tr.last_recognised >= reverify) and q["ok"]
                if need and tr.best_crops:
                    crop, lm = tr.best_crops[0]["crop"], tr.best_crops[0]["landmarks"]
                    to_embed.append(align_face(crop, lm, self._recognizer.input_size - 112 if False else 112))
                    payload.append(tr)
                active.append(tr)
            if to_embed:
                embs = self._recognizer.embed_batch(to_embed)
                for tr, emb in zip(payload, embs):
                    tr.embedding = emb
                    tr.last_recognised = now
                    self._refresh_votes(tr)
            results = []
            for tr in active:
                q = getattr(tr, "quality", {"ok": False, "reason": "unknown"})
                live = tr.liveness
                if self._liveness is not None:
                    if not self._liveness.available:
                        tr.status = "unverified"
                    elif tr.best_crops:
                        live = self._liveness.score(tr.best_crops[0]["crop"])
                        tr.liveness = live
                        if live < float(p.get("liveness_threshold", 0.5)):
                            tr.status = "spoof_unverified"
                            tr.votes.clear()
                if tr.status not in ("unverified", "spoof_unverified"):
                    if q.get("reason") == "too_far":
                        tr.status = "too_far"
                    elif not q.get("ok") and tr.embedding is None:
                        tr.status = q.get("reason", "low_quality")
                    elif tr.embedding is not None:
                        k, m = int(p.get("vote_k", 4)), int(p.get("vote_m", 6))
                        recent = tr.votes[-m:]
                        if len(recent) >= k:
                            counts = Counter(x[0] for x in recent)
                            label, n = counts.most_common(1)[0]
                            if n >= k:
                                tr.identity = label
                                tr.status = "confirmed" if label != "unknown" else "unknown"
                                sims = [x[1] for x in recent if x[0] == label]
                                tr.similarity = round(float(np.mean(sims)), 4) if sims else 0.0
                            else:
                                tr.identity, tr.status = None, "pending"
                        else:
                            tr.identity, tr.status = None, "pending"
                row = {"track_id": tr.id, "status": tr.status, "person_id": tr.identity,
                       "similarity": round(float(tr.similarity), 4), "margin": round(float(tr.margin), 4),
                       "bbox": [int(round(v)) for v in tr.bbox],
                       "face_width": int(q.get("face_width", 0)),
                       "quality": q.get("quality", 0.0), "liveness": live}
                results.append(row)
                if tr.status == "confirmed":
                    changed = self._attendance.observe(tr.identity, tr.similarity, now=time.time())
                    self._store.log_decision({"track_id": tr.id, "person_id": tr.identity,
                                              "decision": "confirmed", "similarity": row["similarity"],
                                              "margin": row["margin"], "face_width": row["face_width"]})
                    if changed:
                        self._emit({"type": "attendance", **changed})
                elif tr.status in ("unknown", "too_far", "unverified"):
                    self._emit({"type": "identity", "track_id": tr.id, "status": tr.status,
                                "face_width": row["face_width"]})
            self._emit({"type": "frame", "frame": self._frame_i, "tracks": results,
                        "active": self._indicator_active})
            return results

    def _refresh_votes(self, tr):
        label, sim, margin = self._match(tr.embedding)
        tr.margin = margin
        tr.similarity = sim
        tr.votes.append((label, sim))
        if len(tr.votes) > 30:
            del tr.votes[:-30]

    def _keep_crop(self, tr, frame, q):
        x1, y1, x2, y2 = q["bbox"]
        crop = frame[y1:y2, x1:x2].copy()
        lm = tr.landmarks - [x1, y1]
        k = int(self.cfg["pipeline"].get("best_crops", 3))
        tr.best_crops.append({"crop": crop, "landmarks": lm, "quality": q["quality"], "q": q})
        tr.best_crops.sort(key=lambda c: c["quality"], reverse=True)
        del tr.best_crops[k:]

    # -- enrollment ------------------------------------------------------------
    def enroll(self, person_id: str, images: list, consent: bool = False,
               consent_by: str = "", consent_at: str | None = None) -> dict:
        """Enroll one person from 5-10 images (paths, bytes or BGR arrays). No photos are kept."""
        self._ensure_started()
        import cv2
        import numpy as np
        from datetime import datetime, timezone
        person_id = str(person_id or "").strip()
        if not person_id:
            return {"status": "failed", "reason": "person_id is required"}
        ecfg = self.cfg["enrollment"]
        if ecfg.get("consent_required", True) and not consent:
            return {"status": "failed", "reason": "Recorded consent is required before enrollment."}
        if not consent_by.strip():
            return {"status": "failed", "reason": "consent_by (who gave consent) is required."}
        images = list(images or [])
        if not (int(ecfg["min_images"]) <= len(images) <= int(ecfg["max_images"])):
            return {"status": "failed",
                    "reason": f"Need {ecfg['min_images']}-{ecfg['max_images']} images; got {len(images)}."}
        decoded, rejected = [], []
        for i, item in enumerate(images):
            frame = self._read_image(item)
            if frame is None:
                rejected.append({"index": i, "reason": "unreadable"})
                continue
            dets = self.detect(frame, tiles=False)
            if not dets:
                rejected.append({"index": i, "reason": "no_face"})
                continue
            det = max(dets, key=lambda d: (d.bbox[2] - d.bbox[0]) * (d.bbox[3] - d.bbox[1]))
            q = self._quality(frame, det)
            if not q["ok"]:
                rejected.append({"index": i, "reason": q["reason"], "face_width": q["face_width"]})
                continue
            x1, y1, x2, y2 = q["bbox"]
            crop = frame[y1:y2, x1:x2]
            aligned = align_face(crop, det.landmarks - [x1, y1], 112)
            if self._liveness is not None:
                if not self._liveness.available or self._liveness.score(crop) < float(
                        self.cfg["pipeline"].get("liveness_threshold", 0.5)):
                    rejected.append({"index": i, "reason": "liveness_unverified"})
                    continue
            decoded.append((aligned, q))
        min_needed = max(int(ecfg["min_images"]), int(np.ceil(len(images) * 0.6)))
        if len(decoded) < min_needed:
            return {"status": "failed", "reason": "Not enough good images.",
                    "accepted": len(decoded), "rejected": rejected, "needed": min_needed}
        embs = self._recognizer.embed_batch([d[0] for d in decoded])
        centroid = embs.mean(axis=0)
        centroid /= max(float(np.linalg.norm(centroid)), 1e-12)
        templates = [Store.new_template(emb, {"face_width": q["face_width"], "blur": q["blur"],
                                              "pose": q["pose"], "score": q["score"]})
                     for emb, (_aligned, q) in zip(embs, decoded)]
        with self._lock:
            # Reject an enrollment that looks like somebody already enrolled.
            if person_id not in self._store.people():
                for pid, mat in self._gallery_cache.items():
                    sim = float((mat @ centroid).max())
                    if sim >= float(ecfg.get("duplicate_threshold", 0.50)):
                        return {"status": "failed", "reason": f"Face matches existing person '{pid}'.",
                                "similarity": round(sim, 4), "rejected": rejected}
            consent_rec = {"given": True, "by": consent_by.strip(),
                           "at": consent_at or datetime.now(timezone.utc).isoformat(timespec="seconds")}
            self._store.save_person(person_id, templates, consent_rec)
            self._reload_gallery()
        self._emit({"type": "enrolled", "person_id": person_id, "templates": len(templates)})
        return {"status": "done", "person_id": person_id, "templates": len(templates),
                "rejected": rejected, "consent": consent_rec}

    @staticmethod
    def _read_image(item):
        import cv2
        import numpy as np
        if isinstance(item, np.ndarray):
            return item
        if isinstance(item, (bytes, bytearray)):
            arr = np.frombuffer(item, dtype=np.uint8)
            return cv2.imdecode(arr, cv2.IMREAD_COLOR)
        return cv2.imread(str(item), cv2.IMREAD_COLOR)

    def delete_person(self, person_id: str) -> dict:
        self._ensure_started()
        with self._lock:
            existed = self._store.delete_person(person_id)
            self._reload_gallery()
        self._emit({"type": "deleted", "person_id": person_id, "existed": existed})
        return {"status": "done" if existed else "failed", "person_id": person_id}

    def wipe_all(self) -> dict:
        self._ensure_started()
        with self._lock:
            n = self._store.wipe_people()
            self._reload_gallery()
        self._emit({"type": "wiped", "people": n})
        return {"status": "done", "people_removed": n}

    # -- sessions --------------------------------------------------------------
    def start_session(self, roster: list[str] | None = None, session_id: str | None = None) -> dict:
        self._ensure_started()
        if roster is None:
            roster = list(self._store.people().keys())
        if not roster:
            return {"status": "failed", "reason": "Roster is empty and nobody is enrolled."}
        session = self._attendance.start([str(p) for p in roster], session_id)
        if self._capture is None and self._want_camera:
            try:
                self._start_capture()
            except Exception as exc:
                print(f"[Attendance] Camera did not start: {exc}")
        self._emit({"type": "session_started", "session_id": session.id, "roster": session.roster})
        return {"status": "started", "session_id": session.id, "roster": session.roster,
                "camera": self._capture is not None}

    def stop_session(self) -> dict | None:
        if not self._started:
            return None
        data = self._attendance.stop()
        if data:
            self._emit({"type": "session_stopped", "session_id": data["id"]})
        return data

    def who_is_present(self) -> dict:
        self._ensure_started()
        status = self._attendance.status()
        return {"active": status["active"], "session_id": (status.get("session") or {}).get("id"),
                "present": self._attendance.who_is_present(),
                "records": (status.get("session") or {}).get("records", [])}

    def export(self, fmt: str = "csv", path: str | None = None) -> dict:
        self._ensure_started()
        try:
            out = self._attendance.export(fmt, path)
        except Exception as exc:
            return {"status": "failed", "reason": str(exc)}
        return {"status": "done", "path": out, "format": fmt}

    def status(self) -> dict:
        self._ensure_started()
        return {"started": self._started, "camera": self._capture is not None,
                "recognition_active": self._indicator_active,
                "detector": getattr(self._detector, "name", ""),
                "recognizer": getattr(self._recognizer, "name", ""),
                "providers": getattr(self._recognizer, "providers", []),
                "people": len(self._gallery_cache),
                "session": self._attendance.status(),
                "frames": self._frame_i}


class _Liveness:
    """Optional passive liveness (MiniFASNet-style ONNX). No model is bundled."""

    def __init__(self, cfg: dict):
        import onnxruntime as ort
        from classroom_attendance.config import resolve_path
        self.available = False
        self._session = None
        model = str(cfg["pipeline"].get("liveness_model") or "").strip()
        if not model:
            return
        path = resolve_path(cfg, model)
        if not path.is_file():
            return
        try:
            self._session = ort.InferenceSession(str(path), providers=cfg["models"].get("providers") or ["CPUExecutionProvider"])
            self._input = self._session.get_inputs()[0].name
            self._output = self._session.get_outputs()[0].name
            self.available = True
        except Exception as exc:
            print(f"[Attendance] Liveness model failed to load: {exc}")

    def score(self, face_bgr) -> float:
        """Return a 0..1 real-face score. Higher means more likely real."""
        import cv2
        import numpy as np
        h, w = face_bgr.shape[:2]
        cx, cy = w / 2.0, h / 2.0
        side = max(w, h) * 1.5
        x1, y1 = int(max(0, cx - side)), int(max(0, cy - side))
        x2, y2 = int(min(w, cx + side)), int(min(h, cy + side))
        crop = cv2.resize(face_bgr[y1:y2, x1:x2], (80, 80))
        blob = ((crop[:, :, ::-1].astype("float32") - 127.5) / 128.0).transpose(2, 0, 1)[None]
        out = np.asarray(self._session.run([self._output], {self._input: blob})[0]).reshape(-1)
        if out.size == 2:
            e = np.exp(out - out.max())
            return float((e / e.sum())[1])
        e = np.exp(out - out.max())
        probs = e / e.sum()
        return float(probs[1]) if probs.size >= 3 else float(probs[-1])

    def close(self):
        self._session = None
