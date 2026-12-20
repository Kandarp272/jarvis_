"""TEJAS-in-Python face engine (Phase 1).

InsightFace (SCRFD detector + buffalo 512-d embeddings, ONNX, CPU) replaces
face-api.js's TinyFaceDetector + 128-d descriptors. Everything is lazy: the
``insightface`` import and the model load happen inside :func:`get_app`, so
importing this module — and Veridic 1.0 startup — never breaks when the dependency
or the model files are missing. Callers get a clear error only when they
actually try to detect.

Threshold semantics (cosine DISTANCE = 1 - similarity, NOT face-api's
euclidean distance — the numbers were re-based, see :func:`calibrate`):

* ``MATCH_DIST``    0.50 — strict gate, same role as TEJAS 0.45
* ``FAR_DIST``      0.60 — relaxed gate for tiny/far faces, always with extra
  consecutive-frame confirmation (Phase 2 scan loop enforces it)
* ``INSTANT_DIST``  0.35 — confident instant mark, no 2nd frame needed
"""
from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

import numpy as np

from actions import tejas_store as store

# Starting points for InsightFace cosine-distance space. Final values come out
# of calibrate() on real enrollments (Phase 1 acceptance gate).
MATCH_DIST = 0.55
FAR_DIST = 0.62
INSTANT_DIST = 0.45

MIN_DET_SCORE = 0.50   # SCRFD confidence floor
MIN_FACE_PX = 90       # face-box width at 640px capture, below = too far
MIN_BLUR = 60.0        # Laplacian variance floor (rejects motion blur)

PACK_NAME = "buffalo_l"

# Inference diet (CPU 100% fix): only the models TEJAS actually uses.
# genderage + landmark_2d_106 ran on every face of every frame and their
# outputs went nowhere — dropping them roughly halves per-frame inference.
_APP_MODULES = ["detection", "recognition"]

# Detection runs on every Nth loop iteration; the loop itself is cheap
# (sleep + JPEG), inference is not. Identity confirmation counts in
# *detection ticks*, not loop iterations — see run_scan.
DETECT_EVERY = 2

_app = None
_app_lock = threading.Lock()


def engine_available() -> tuple[bool, str]:
    """(ok, detail): is InsightFace importable + model usable? Never raises."""
    try:
        import insightface  # noqa: F401
    except ImportError:
        return False, "pip install insightface onnxruntime"
    try:
        get_app(download=False)
        return True, "ready"
    except Exception as e:
        return False, str(e)[:160]


def _model_ready() -> tuple[bool, str]:
    """True when the buffalo_l onnx files are already on disk.

    InsightFace 2.x auto-downloads on prepare() with no opt-out flag, so the
    only network-safe probe is checking the files ourselves first.
    """
    root = Path(os.path.expanduser("~")) / ".insightface" / "models" / PACK_NAME
    if not root.is_dir():
        return False, f"model folder missing: {root}"
    onnx_files = {p.name.lower() for p in root.glob("*.onnx")}
    det = next((f for f in onnx_files if "det" in f), None)
    rec = next((f for f in onnx_files
                if any(k in f for k in ("w600k", "arcface", "r50", "r100", "glint", "rec"))), None)
    if det and rec:
        return True, f"{det} + {rec}"
    return False, f"incomplete pack in {root} ({len(onnx_files)} onnx files)"


def get_app(download: bool = True):
    """Cached FaceAnalysis (buffalo_l, CPU, 640px).

    With ``download=False`` raises instead of touching the network (checks
    the model files first). With ``download=True`` (default) missing files
    are fetched once (~280MB) and cached under ``~/.insightface``.
    """
    global _app
    with _app_lock:
        if _app is not None:
            return _app
        try:
            from insightface.app import FaceAnalysis
        except ImportError as e:
            raise RuntimeError("InsightFace is not installed (pip install insightface onnxruntime).") from e
        ready, detail = _model_ready()
        if not ready and not download:
            raise RuntimeError(f"InsightFace model not downloaded ({detail}).")
        try:
            app = FaceAnalysis(name=PACK_NAME, providers=["CPUExecutionProvider"],
                               allowed_modules=_APP_MODULES)
            # 320px keeps webcam matching fast on CPU. The recognition model
            # still gets the full aligned face crop, so accuracy stays good.
            app.prepare(ctx_id=-1, det_size=(320, 320))
        except Exception as e:
            raise RuntimeError(f"Could not load InsightFace '{PACK_NAME}': {e}") from e
        _app = app
        return _app


# ── detection / embeddings ──────────────────────────────────────────────────

def _l2(x: np.ndarray) -> np.ndarray:
    n = float(np.linalg.norm(x))
    return x / n if n > 0 else x


def detect_faces(image_bgr: np.ndarray) -> list[dict]:
    """All faces in a BGR frame, largest first.

    Each item: ``{bbox(x,y,w,h), kps(5x2), embedding(512, L2-normed),
    det_score}``. Returns [] when no model / no faces — never raises for
    callers that treat empty as 'no face seen'.
    """
    try:
        app = get_app()
        faces = app.get(image_bgr)
    except Exception as e:
        print(f"[tejas_engine] detect failed: {e}")
        return []
    out = []
    for f in faces or []:
        try:
            emb = np.asarray(f.normed_embedding, dtype=np.float32)
            x, y, x2, y2 = (float(v) for v in f.bbox)
            out.append({
                "bbox": (x, y, x2 - x, y2 - y),
                "kps": np.asarray(f.kps, dtype=np.float32),
                "embedding": _l2(emb),
                "det_score": float(getattr(f, "det_score", 1.0)),
            })
        except Exception:
            continue
    out.sort(key=lambda d: d["bbox"][2] * d["bbox"][3], reverse=True)
    return out


def quality_ok(det: dict) -> tuple[bool, str]:
    """Capture quality gate: confidence, size, (blur checked on the crop by
    the caller via :func:`blur_ok`). Returns (ok, reason)."""
    if det["det_score"] < MIN_DET_SCORE:
        return False, f"low confidence ({det['det_score']:.2f})"
    if det["bbox"][2] < MIN_FACE_PX:
        return False, "face too far/small — come closer"
    return True, "ok"


def blur_ok(face_crop_bgr: np.ndarray) -> tuple[bool, str]:
    try:
        import cv2
        gray = cv2.cvtColor(face_crop_bgr, cv2.COLOR_BGR2GRAY)
        var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
        if var < MIN_BLUR:
            return False, "too blurry — hold still"
        return True, "ok"
    except Exception:
        return True, "ok"  # blur check is advisory, never blocking


def cos_dist(a: np.ndarray, b: np.ndarray) -> float:
    """Cosine distance between L2-normalized embeddings (0 = same person)."""
    return float(1.0 - np.dot(a, b))


# ── matching (pure numpy — unit-testable without the model) ────────────────

def _student_vectors(student: dict) -> list[np.ndarray]:
    vecs = []
    for d in student.get("descriptors") or []:
        try:
            v = np.asarray(d, dtype=np.float32)
            if v.size == 512:
                vecs.append(_l2(v))
        except (TypeError, ValueError):
            continue
    if not vecs and student.get("descriptor"):
        try:
            v = np.asarray(student["descriptor"], dtype=np.float32)
            if v.size == 512:
                vecs.append(_l2(v))
        except (TypeError, ValueError):
            pass
    return vecs


def find_best_match(query: np.ndarray, students: list[dict],
                    threshold: float = MATCH_DIST) -> tuple[dict | None, float]:
    """Best identity for ``query`` (min distance over all stored angles, same
    best-of rule as TEJAS ``findBestMatch``). Returns (student|None, dist)."""
    q = _l2(np.asarray(query, dtype=np.float32))
    best, best_d = None, float("inf")
    for s in students:
        for v in _student_vectors(s):
            d = cos_dist(q, v)
            if d < best_d:
                best, best_d = s, d
    if best is not None and best_d <= threshold:
        return best, best_d
    return None, best_d


# ── camera ──────────────────────────────────────────────────────────────────

def open_camera(index: int = 0):
    """Webcam at 1280x720 MJPEG when the device allows it, else 640x480.

    Detection still runs cheap (frame-skipped in the loops); the extra pixels
    go to embedding quality and the HUD thumbnail, not to inference cost.
    Returns (cap, cv2) or (None, None).
    """
    try:
        import cv2
    except ImportError:
        return None, None
    try:
        backend = cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_ANY
    except AttributeError:
        backend = 0
    cap = cv2.VideoCapture(index, backend)
    if not cap.isOpened():
        cap = cv2.VideoCapture(0)
    if not cap.isOpened():
        return None, None
    try:
        try:
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        except Exception:
            pass
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        time.sleep(0.3)  # let the driver settle before reading back size
        actual_w = cap.get(cv2.CAP_PROP_FRAME_WIDTH)
        if actual_w and actual_w < 900:
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
    except Exception:
        pass
    return cap, cv2


# ── enrollment ─────────────────────────────────────────────────────────────

ANGLES = ("front", "left", "right")
ANGLE_HINT = {
    "front": "look straight at the camera",
    "left": "turn your head slightly LEFT",
    "right": "turn your head slightly RIGHT",
}


def capture_angle(angle: str, samples: int = 2, timeout_s: float = 25.0,
                  camera_index: int = 0, log=None) -> np.ndarray:
    """Capture one angle: average of ``samples`` good frames, L2-normalized.
    Raises RuntimeError with a spoken-friendly message on failure."""
    import cv2

    def _say(msg: str) -> None:
        try:
            print(f"[tejas_engine] {msg}")
        except UnicodeEncodeError:
            print(("[tejas_engine] " + msg).encode("ascii", "replace").decode("ascii"))
        if log is not None:
            try:
                log(msg)
            except Exception:
                pass

    cap, _ = open_camera(camera_index)
    if cap is None:
        raise RuntimeError("Camera unavailable — cannot capture.")
    get_app()  # fail fast before the user poses
    got: list[np.ndarray] = []
    t_end = time.time() + timeout_s
    try:
        while time.time() < t_end and len(got) < samples:
            ok, frame = cap.read()
            if not ok or frame is None:
                time.sleep(0.15)
                continue
            dets = detect_faces(frame)
            if not dets:
                time.sleep(0.2)
                continue
            det = dets[0]
            good, reason = quality_ok(det)
            if not good:
                time.sleep(0.2)
                continue
            x, y, w, h = (int(v) for v in det["bbox"])
            crop = frame[max(0, y):y + h, max(0, x):x + w]
            if crop.size == 0:
                continue
            bok, _ = blur_ok(crop)
            if not bok:
                time.sleep(0.2)
                continue
            got.append(det["embedding"])
            time.sleep(0.4)  # separate samples in time, not duplicate frames
    finally:
        try:
            cap.release()
        except Exception:
            pass
    if not got:
        raise RuntimeError(
            f"No clear face for {angle} — {ANGLE_HINT.get(angle, '')}, good light, retry.")
    mean = _l2(np.mean(np.stack(got), axis=0).astype(np.float32))
    _say(f"{angle} captured ({len(got)} samples).")
    return mean


def enroll_student(identity: dict, angles: tuple = ("front",),
                   samples_per_angle: int = 2, camera_index: int = 0,
                   log=None, root: Path | None = None) -> dict:
    """Full enrollment: duplicate-face check + per-angle capture + store.

    ``identity``: {name, rollNo?, grNumber?, className?, division?, mobile?}.
    Raises ValueError (duplicate person / bad identity) or RuntimeError
    (camera / no clear face) with user-speakable messages.
    """
    name = str(identity.get("name") or "").strip()
    if not name:
        raise ValueError("Give a name: enroll Aarav.")
    for a in angles:
        if a not in ANGLES:
            raise ValueError(f"Unknown angle '{a}' (front/left/right).")
    students = store.load_students(root)
    existing = next((s for s in students if str(s.get("name") or "").strip().lower() == name.lower()), None)
    # Front capture first so the duplicate-face check runs on real data.
    vectors: dict[str, list[float]] = {}
    front = capture_angle("front", samples_per_angle, camera_index=camera_index, log=log)
    match, dist = find_best_match(front, students)
    if match is not None and (existing is None or match["id"] != existing["id"]):
        raise ValueError(
            f"This face is already registered as {match['name']} "
            f"(distance {dist:.3f}) — wrong person?")
    vectors["front"] = [float(v) for v in front]
    for angle in [a for a in angles if a != "front"]:
        v = capture_angle(angle, samples_per_angle, camera_index=camera_index, log=log)
        vectors[angle] = [float(v) for v in v]
    ordered = [vectors[a] for a in ANGLES if a in vectors]
    if existing is not None:
        # Same name means re-enrollment: refresh the face instead of making
        # a duplicate student row. Attendance history stays with the id.
        store.update_student_face(existing["id"], ordered, root)
        existing["descriptor"] = ordered[0]
        existing["descriptors"] = ordered
        return existing
    student = store.add_student({
        **identity, "name": name,
        "descriptor": ordered[0], "descriptors": ordered,
    }, root)
    return student


# ── frame publishing (Phase 4: HUD camera view + dashboard feed) ───────────

_STATUS_BGR = {
    "ATTENTIVE": (34, 197, 94),
    "INATTENTIVE": (68, 68, 239),
    "BORED": (11, 165, 245),
    "SLEEPING": (217, 168, 85),
    "DROWSY": (11, 165, 234),
    "present": (34, 197, 94),
    "unknown": (160, 160, 160),
}


def draw_boxes(frame_bgr, boxes: list) -> None:
    """Overlay (x, y, w, h, label, status) boxes in place. Never raises.

    Labels must stay plain ASCII: OpenCV's Hershey font renders anything
    else as '?'.
    """
    try:
        import cv2
        for x, y, w, h, label, status in boxes:
            color = _STATUS_BGR.get(status, _STATUS_BGR["unknown"])
            x, y, w, h = int(x), int(y), int(w), int(h)
            cv2.rectangle(frame_bgr, (x, y), (x + w, y + h), color, 2)
            (tw, th), _ = cv2.getTextSize(str(label), cv2.FONT_HERSHEY_SIMPLEX, 0.55, 1)
            cv2.rectangle(frame_bgr, (x, max(0, y - th - 8)), (x + tw + 6, y), color, -1)
            cv2.putText(frame_bgr, str(label), (x + 3, y - 5),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 0), 1)
    except Exception:
        pass


def publish_frame(frame_bgr, dashboard=None, player=None, every_n: int = 3,
                  _ctr: list = [0]) -> None:
    """Thumbnail JPEG (640px wide, q72) to the remote dashboard AND the local
    HUD camera view. RAM only, never stored. Big enough to stay sharp on the
    HUD panel, small enough (~60-80KB) for the phone feed."""
    _ctr[0] += 1
    if _ctr[0] % every_n:
        return
    try:
        import cv2
        h, w = frame_bgr.shape[:2]
        small = cv2.resize(frame_bgr, (640, int(h * 640 / max(1, w))))
        ok, buf = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 72])
        if not ok:
            return
        jpg = buf.tobytes()
    except Exception:
        return
    if dashboard is not None:
        try:
            dashboard.set_camera_frame(jpg)
        except Exception:
            pass
    if player is not None:
        try:
            win = getattr(player, "_win", None)
            if win is not None:
                win._cam_frame_sig.emit(jpg)
        except Exception:
            pass


def hud_stream(player, on: bool) -> None:
    """Switch the HUD between avatar and camera view. No-op without a UI."""
    try:
        win = getattr(player, "_win", None)
        if win is not None and hasattr(win, "_cam_stream_sig"):
            win._cam_stream_sig.emit(bool(on))
    except Exception:
        pass


# ── group scan (Phase 2: bounded attendance session) ───────────────────────

# Box width / frame width below this = far face (too few pixels for a clean
# embedding) → relaxed threshold, but ALWAYS with extra consecutive-frame
# confirmation, mirroring TEJAS Attendance.tsx.
FAR_REL = 0.06
CONFIRM_STRICT = 2
CONFIRM_RELAXED = 3


def run_scan(duration_s: float = 60.0, camera_index: int = 0,
             log=None, frame_cb=None, root: Path | None = None) -> dict:
    """Bounded group attendance scan: whoever steps up gets marked present.

    Mirrors TEJAS continuous-scan rules in a tool-call-friendly bounded run:
    confident matches mark instantly, borderline need the same id in 2
    consecutive frames, far faces use the relaxed gate + 3 frames. Ends by
    closing the session (unseen students → absent, same as Stop & Close).
    ``frame_cb(frame, info)`` hook feeds the Phase-4 HUD/dashboard overlay.

    Returns {present:[names], absent:[names], frames, unknown_faces,
    seconds} or {error: msg} — errors are user-speakable, never tracebacks.
    """
    def _say(msg: str) -> None:
        try:
            print(f"[tejas_scan] {msg}")
        except UnicodeEncodeError:
            print(("[tejas_scan] " + msg).encode("ascii", "replace").decode("ascii"))
        if log is not None:
            try:
                log(msg)
            except Exception:
                pass

    students = store.load_students(root)
    if not students:
        return {"error": "No faces enrolled yet — enroll students first."}
    try:
        get_app()
    except RuntimeError as e:
        return {"error": str(e)}
    cap, _cv2 = open_camera(camera_index)
    if cap is None:
        return {"error": "Camera unavailable — cannot scan."}

    marked: dict[str, str] = {}   # student_id -> name (this session)
    pending: dict[str, dict] = {}  # student_id -> {count, last_tick}
    unknown_faces = 0
    frames = 0
    det_tick = 0
    last_dets: list = []
    last_boxes: list = []
    t_start = time.time()
    t_end = t_start + max(10.0, min(300.0, float(duration_s or 60.0)))
    _say(f"Scan started ({int(t_end - t_start)}s) — step up one by one.")
    try:
        while time.time() < t_end:
            ok, frame = cap.read()
            if not ok or frame is None:
                time.sleep(0.1)
                continue
            frames += 1
            frame_h, frame_w = frame.shape[:2]
            # Inference is the expensive part: detect every Nth iteration and
            # hold the boxes between. Matching + confirmation run ONLY on fresh
            # detection frames and count detection ticks, so a skipped frame
            # can neither confirm nor break a streak.
            fresh = False
            if det_tick == 0 or frames % DETECT_EVERY == 1:
                det_tick += 1
                fresh = True
                try:
                    last_dets = detect_faces(frame)
                except Exception:
                    last_dets = []
            dets = last_dets
            seen: set[str] = set()
            boxes: list = []
            if not fresh:
                # Hold last frame's boxes; no matching, no counting.
                boxes = last_boxes
                if boxes:
                    draw_boxes(frame, boxes)
                if frame_cb is not None:
                    try:
                        frame_cb(frame, {"frame": frames, "marked": len(marked), "boxes": boxes})
                    except Exception:
                        pass
                time.sleep(0.05)
                continue
            for det in dets:
                if det["det_score"] < MIN_DET_SCORE:
                    continue
                far = (det["bbox"][2] / max(1, frame_w)) < FAR_REL
                thr = FAR_DIST if far else MATCH_DIST
                match, dist = find_best_match(det["embedding"], students, thr)
                x, y, w, h = det["bbox"]
                if match is None:
                    unknown_faces += 1
                    boxes.append((x, y, w, h, "?", "unknown"))
                    continue
                sid = match["id"]
                if sid in marked:
                    boxes.append((x, y, w, h, f"{match['name']} [OK]", "present"))
                    continue
                if dist <= INSTANT_DIST and not far:
                    rec = store.mark_present(match, root)
                    marked[sid] = match["name"]
                    pending.pop(sid, None)
                    _say(f"Marked present: {match['name']}.")
                    boxes.append((x, y, w, h, f"{match['name']} [OK]", "present"))
                    continue
                need = CONFIRM_RELAXED if far else CONFIRM_STRICT
                prev = pending.get(sid)
                count = prev["count"] + 1 if prev and det_tick - prev["last"] <= 2 else 1
                pending[sid] = {"count": count, "last": det_tick}
                if count >= need:
                    rec = store.mark_present(match, root)
                    marked[sid] = match["name"]
                    pending.pop(sid, None)
                    _say(f"Marked present: {match['name']} (confirmed).")
                    boxes.append((x, y, w, h, f"{match['name']} [OK]", "present"))
                else:
                    seen.add(sid)
                    boxes.append((x, y, w, h, f"{match['name']} ...", "unknown"))
            for sid in list(pending):
                if det_tick - pending[sid]["last"] > 2 and sid not in seen:
                    del pending[sid]
            if boxes:
                draw_boxes(frame, boxes)
            last_boxes = boxes
            if frame_cb is not None:
                try:
                    frame_cb(frame, {"frame": frames, "marked": len(marked), "boxes": boxes})
                except Exception:
                    pass
            time.sleep(0.05)
    finally:
        try:
            cap.release()
        except Exception:
            pass
    store.mark_absents_for_date(root=root)
    all_students = store.load_students(root)
    present_names = [marked[k] for k in sorted(marked)]
    absent_names = [s["name"] for s in all_students if s["id"] not in marked]
    seconds = round(time.time() - t_start, 1)
    _say(f"Scan done: {len(present_names)} present, {len(absent_names)} absent.")
    return {
        "present": present_names,
        "absent": absent_names,
        "frames": frames,
        "unknown_faces": unknown_faces,
        "seconds": seconds,
    }


# ── calibration (Phase 1 acceptance gate) ───────────────────────────────────

def calibration_report(students: list[dict] | None = None,
                       root: Path | None = None) -> dict:
    """Self-consistency vs cross-identity distances over stored enrollments.

    Returns {"self_max", "cross_min", "margin", "ok", "detail"} where ok means
    every student's own angles agree more than any two strangers do — i.e.
    ``MATCH_DIST`` cleanly separates. Fails closed (ok=False) with <2
    enrolled students or single-sample enrollments.
    """
    students = students if students is not None else store.load_students(root)
    with_vecs = [(s, _student_vectors(s)) for s in students]
    with_vecs = [(s, v) for s, v in with_vecs if len(v) >= 1]
    if len(with_vecs) < 2:
        return {"self_max": None, "cross_min": None, "margin": None, "ok": False,
                "detail": "Need 2+ enrolled students to calibrate."}
    self_max, cross_min = 0.0, float("inf")
    multi = False
    for s, vecs in with_vecs:
        if len(vecs) >= 2:
            multi = True
            for i in range(len(vecs)):
                for j in range(i + 1, len(vecs)):
                    self_max = max(self_max, cos_dist(vecs[i], vecs[j]))
    for i in range(len(with_vecs)):
        for j in range(i + 1, len(with_vecs)):
            for a in with_vecs[i][1]:
                for b in with_vecs[j][1]:
                    cross_min = min(cross_min, cos_dist(a, b))
    if not multi:
        return {"self_max": None, "cross_min": cross_min, "margin": None, "ok": False,
                "detail": "Single-sample enrollments — re-enroll with 2+ angles for a real calibration."}
    margin = cross_min - self_max
    ok = self_max < MATCH_DIST < cross_min
    return {
        "self_max": round(self_max, 4),
        "cross_min": round(cross_min, 4),
        "margin": round(margin, 4),
        "ok": bool(ok),
        "detail": (
            f"self worst {self_max:.3f} < MATCH {MATCH_DIST} < stranger best {cross_min:.3f}"
            if ok else
            f"OVERLAP: self worst {self_max:.3f} vs stranger best {cross_min:.3f} — "
            f"adjust MATCH_DIST into the gap or re-enroll the confused pair."
        ),
    }
