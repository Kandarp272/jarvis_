"""TEJAS-in-Python behaviour monitor (Phase 3).

Per-frame geometry is ported 1:1 from TEJAS ``src/utils/behavior.ts`` (same
thresholds, priority and temporal holds). Landmarks come from InsightFace's
``landmark_3d_68`` model, which is referenced to the canonical 300W 68-point
mean shape (``meanshape_68.pkl``) — i.e. the same 68 ordering behavior.ts was
written against (eyes 36-41/42-47, nose tip 30, mouth outer 48-59/inner 60-67).
Only x/y are used; the model's z column is ignored.

Far faces carry too few pixels for eyes/mouth, so (like TEJAS) the badge
freezes and nothing is logged until the face is close enough to assess.
"""
from __future__ import annotations

import time
from pathlib import Path

import numpy as np

from actions import tejas_store as store

# ── ported thresholds (behavior.ts) ─────────────────────────────────────────
YAW_LIMIT = 0.22
PITCH_MIN = 0.30
PITCH_MAX = 0.75
YAWN_MAR = 0.55
TALK_MAR = 0.28
EYE_CLOSED_EAR = 0.22

SLEEP_HOLD_MS = 2000
AWAY_HOLD_MS = 3000
TALK_HOLD_MS = 2000
YAWN_HOLD_MS = 1000
RECOVER_MS = 800

# Drowsiness escalation (Tejas.tsx): 3+ yawns in 5 min = DROWSY warning.
YAWN_WINDOW_MS = 5 * 60 * 1000
YAWNS_FOR_DROWSY = 3
DROWSY_COOLDOWN_MS = 2 * 60 * 1000

# Box width / frame width below this = too far to assess (TEJAS froze the
# badge instead of mislabeling a distant facing student INATTENTIVE).
BEHAVIOR_FAR_REL = 0.08

VALID_REASONS = ("ok", "away", "yawn", "talk", "sleep")


# ── instant per-frame analysis ──────────────────────────────────────────────

def _dist(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.hypot(a[0] - b[0], a[1] - b[1]))


def _ear_of_eye(pts: np.ndarray) -> float:
    """pts: 6 eye points, outer corner clockwise (behavior.ts earOfEye)."""
    w = max(_dist(pts[0], pts[3]), 1.0)
    return (_dist(pts[1], pts[5]) + _dist(pts[2], pts[4])) / (2.0 * w)


def analyze(lm: np.ndarray) -> dict:
    """One frame → {status, reason, mar, ear, eyes_closed, yaw, pitch, facing}.

    ``lm``: (68, 2+) landmark array in 300W order. Raises ValueError on a bad
    shape so callers fail loudly instead of mislabeling a student.
    """
    pos = np.asarray(lm, dtype=np.float64)
    if pos.shape[0] < 68 or pos.shape[1] < 2:
        raise ValueError(f"Need 68+ 2D landmarks, got shape {pos.shape}.")
    left_eye_c = pos[36:42].mean(axis=0)
    right_eye_c = pos[42:48].mean(axis=0)
    eye_dist = max(_dist(left_eye_c, right_eye_c), 1.0)
    eye_mid = (left_eye_c + right_eye_c) / 2.0
    nose_tip = pos[30]
    mouth_l, mouth_r = pos[48], pos[54]
    mouth_c = (mouth_l + mouth_r) / 2.0

    yaw = (nose_tip[0] - eye_mid[0]) / eye_dist
    eye_mouth = max(_dist(eye_mid, mouth_c), 1.0)
    pitch = (nose_tip[1] - eye_mid[1]) / eye_mouth
    facing = abs(yaw) <= YAW_LIMIT and PITCH_MIN <= pitch <= PITCH_MAX

    mouth_w = max(_dist(mouth_l, mouth_r), 1.0)
    mar = (_dist(pos[51], pos[57]) + _dist(pos[62], pos[66])) / (2.0 * mouth_w)

    ear = (_ear_of_eye(pos[36:42]) + _ear_of_eye(pos[42:48])) / 2.0
    eyes_closed = ear < EYE_CLOSED_EAR

    # Priority matches behavior.ts: sleeping beats everything (a drowsy
    # student may also mouth-breathe or tilt, but closed eyes is the signal).
    if eyes_closed:
        status, reason = "SLEEPING", "sleep"
    elif mar >= YAWN_MAR:
        status, reason = "BORED", "yawn"
    elif mar >= TALK_MAR:
        status, reason = "INATTENTIVE", "talk"
    elif not facing:
        status, reason = "INATTENTIVE", "away"
    else:
        status, reason = "ATTENTIVE", "ok"
    return {
        "status": status, "reason": reason,
        "mar": round(float(mar), 3), "ear": round(float(ear), 3),
        "eyesClosed": bool(eyes_closed),
        "yaw": round(float(yaw), 3), "pitch": round(float(pitch), 3),
        "facing": bool(facing),
    }


# ── temporal stabilization (port of updateTracker) ──────────────────────────

def hold_for(reason: str) -> int:
    return {"sleep": SLEEP_HOLD_MS, "away": AWAY_HOLD_MS,
            "talk": TALK_HOLD_MS, "yawn": YAWN_HOLD_MS}.get(reason, 0)


def status_for(reason: str) -> str:
    if reason == "sleep":
        return "SLEEPING"
    if reason == "yawn":
        return "BORED"
    if reason in ("talk", "away"):
        return "INATTENTIVE"
    return "ATTENTIVE"


def init_tracker(now_ms: int) -> dict:
    return {"status": "ATTENTIVE", "reason": "ok", "lastInstant": "ok",
            "candidateSince": now_ms, "okSince": now_ms}


def update_tracker(prev: dict | None, instant: str, now_ms: int) -> dict:
    """Feed one frame's instant reason → stabilized badge. Pure function of
    (prev, instant, now); `now_ms` is injected so tests use a fake clock."""
    if instant not in VALID_REASONS:
        instant = "ok" if instant != "far" else prev.get("reason", "ok") if prev else "ok"
    if not prev:
        s = init_tracker(now_ms)
        if instant != "ok":
            s["lastInstant"] = instant
            s["candidateSince"] = now_ms
        return s
    candidate_since, ok_since = prev["candidateSince"], prev["okSince"]
    if instant != prev["lastInstant"]:
        nxt_ok = now_ms if instant == "ok" else ok_since
        if instant == "ok" and prev["status"] == "ATTENTIVE":
            return {"status": "ATTENTIVE", "reason": "ok", "lastInstant": instant,
                    "candidateSince": now_ms, "okSince": nxt_ok}
        return {"status": prev["status"], "reason": prev["reason"],
                "lastInstant": instant, "candidateSince": now_ms, "okSince": nxt_ok}
    if instant == "ok":
        if prev["status"] != "ATTENTIVE" and now_ms - ok_since < RECOVER_MS:
            return {**prev, "lastInstant": instant}
        return {"status": "ATTENTIVE", "reason": "ok", "lastInstant": instant,
                "candidateSince": candidate_since, "okSince": ok_since}
    if now_ms - candidate_since >= hold_for(instant):
        return {"status": status_for(instant), "reason": instant,
                "lastInstant": instant, "candidateSince": candidate_since, "okSince": ok_since}
    return {**prev, "lastInstant": instant}


# ── drowsiness escalation (pure, testable) ───────────────────────────────────

def prune_yawns(log: list[int], now_ms: int) -> tuple[list[int], bool]:
    """Drop yawns older than the window → (fresh_log, drowsy_now)."""
    fresh = [t for t in log if now_ms - t < YAWN_WINDOW_MS]
    return fresh, len(fresh) >= YAWNS_FOR_DROWSY


def drowsy_due(yawn_log: list[int], last_warned_ms: int | None, now_ms: int) -> bool:
    """A DROWSY warning is due when the count trips AND the cooldown expired."""
    _, drowsy = prune_yawns(yawn_log, now_ms)
    return bool(drowsy and (last_warned_ms is None or now_ms - last_warned_ms > DROWSY_COOLDOWN_MS))


# ── bounded monitor session ─────────────────────────────────────────────────

def run_monitor(duration_s: float = 60.0, camera_index: int = 0,
                log=None, frame_cb=None, root: Path | None = None) -> dict:
    """Watch enrolled faces for `duration_s`: identify + track behaviour,
    logging transitions only. Returns a speakable summary dict or {error}.

    Far faces freeze their badge (kept, never logged) exactly like TEJAS.
    """
    from actions import tejas_engine as engine  # late import: engine is heavy

    def _say(msg: str) -> None:
        try:
            print(f"[tejas_monitor] {msg}")
        except UnicodeEncodeError:
            print(("[tejas_monitor] " + msg).encode("ascii", "replace").decode("ascii"))
        if log is not None:
            try:
                log(msg)
            except Exception:
                pass

    students = store.load_students(root)
    if not students:
        return {"error": "No faces enrolled yet — enroll students first."}
    ok, detail = engine.engine_available()
    if not ok:
        return {"error": f"Face engine unavailable ({detail})."}
    cap, _cv2 = engine.open_camera(camera_index)
    if cap is None:
        return {"error": "Camera unavailable — cannot monitor."}

    session_id = f"tejas-{int(time.time() * 1000)}"
    trackers: dict[str, dict] = {}
    last_logged: dict[str, str] = {}
    yawn_logs: dict[str, list[int]] = {}
    drowsy_warned: dict[str, int] = {}
    live: dict[str, dict] = {}  # sid -> {name, status, reason, last_seen}
    unknown_faces = 0
    frames = 0
    det_tick = 0
    last_faces: list = []
    last_boxes: list = []
    t_start = time.time()
    t_end = t_start + max(10.0, min(300.0, float(duration_s or 60.0)))
    _say(f"Behaviour monitor started ({int(t_end - t_start)}s).")
    try:
        while time.time() < t_end:
            ok, frame = cap.read()
            if not ok or frame is None:
                time.sleep(0.1)
                continue
            frames += 1
            now_ms = int(time.time() * 1000)
            frame_h, frame_w = frame.shape[:2]
            # Same inference diet as the scan: full pipeline every Nth frame,
            # trackers + logging only on fresh frames; skipped frames redraw.
            fresh = False
            if det_tick == 0 or frames % engine.DETECT_EVERY == 1:
                det_tick += 1
                fresh = True
                try:
                    app = engine.get_app()
                    last_faces = app.get(frame) or []
                except Exception:
                    last_faces = []
            faces = last_faces
            boxes: list = []
            if not fresh:
                boxes = last_boxes
                if boxes:
                    engine.draw_boxes(frame, boxes)
                if frame_cb is not None:
                    try:
                        frame_cb(frame, {"frame": frames, "live": len(live), "boxes": boxes})
                    except Exception:
                        pass
                time.sleep(0.05)
                continue
            for f in faces or []:
                try:
                    lm = np.asarray(f.landmark_3d_68, dtype=np.float64)
                    emb = np.asarray(f.normed_embedding, dtype=np.float32)
                    bx = [float(v) for v in f.bbox]
                except Exception:
                    unknown_faces += 1
                    continue
                match, dist = engine.find_best_match(emb, students)
                bw, bh = bx[2] - bx[0], bx[3] - bx[1]
                if match is None:
                    unknown_faces += 1
                    boxes.append((bx[0], bx[1], bw, bh, "UNKNOWN", "unknown"))
                    continue
                sid = match["id"]
                far = ((bx[2] - bx[0]) / max(1, frame_w)) < BEHAVIOR_FAR_REL
                prev = trackers.get(sid)
                if far or lm.shape[0] < 68:
                    # Too far to assess: freeze badge, never log (TEJAS rule).
                    if prev is None:
                        trackers[sid] = init_tracker(now_ms)
                        key = "ATTENTIVE:far"
                        if last_logged.get(sid) != key:
                            last_logged[sid] = key
                            store.log_event(sid, match["name"], "ATTENTIVE", "far",
                                            session_id, root)
                        live[sid] = {"name": match["name"], "status": "ATTENTIVE",
                                     "reason": "far", "last_seen": now_ms}
                    elif sid in live:
                        live[sid]["last_seen"] = now_ms
                    badge = live.get(sid, {"status": "ATTENTIVE"})
                    boxes.append((bx[0], bx[1], bw, bh,
                                  f"{match['name']} [{badge['status']}] (far)",
                                  badge["status"]))
                    continue
                try:
                    instant = analyze(lm[:, :2])
                except ValueError:
                    continue
                reason = instant["reason"]
                tr = update_tracker(prev, reason, now_ms)
                trackers[sid] = tr
                key = f"{tr['status']}:{tr['reason']}"
                if last_logged.get(sid) != key:
                    last_logged[sid] = key
                    store.log_event(sid, match["name"], tr["status"], tr["reason"],
                                    session_id, root)
                # Yawn → drowsiness escalation (Tejas.tsx rule).
                if tr["status"] == "BORED" and tr["reason"] == "yawn" and (
                        prev is None or prev.get("status") != "BORED"):
                    ylog = yawn_logs.get(sid, []) + [now_ms]
                    ylog, _ = prune_yawns(ylog, now_ms)
                    yawn_logs[sid] = ylog
                    if drowsy_due(ylog, drowsy_warned.get(sid), now_ms):
                        drowsy_warned[sid] = now_ms
                        store.log_event(sid, match["name"], "DROWSY",
                                        f"drowsy-{len(ylog)}-yawns-5min", session_id, root)
                live[sid] = {"name": match["name"], "status": tr["status"],
                             "reason": tr["reason"], "last_seen": now_ms}
                boxes.append((bx[0], bx[1], bw, bh,
                              f"{match['name']} [{tr['status']}]", tr["status"]))
            for sid in list(live):
                if now_ms - live[sid]["last_seen"] > 4000:
                    del live[sid]
                    trackers.pop(sid, None)
                    last_logged.pop(sid, None)
            last_boxes = boxes
            if boxes:
                engine.draw_boxes(frame, boxes)
            if frame_cb is not None:
                try:
                    frame_cb(frame, {"frame": frames, "live": len(live), "boxes": boxes})
                except Exception:
                    pass
            time.sleep(0.05)
    finally:
        try:
            cap.release()
        except Exception:
            pass
    events = [e for e in store.load_events(root)
              if e.get("sessionId") == session_id]
    summary = store.summarize_behavior(events)
    _say(f"Monitor done: {len(live)} in frame, {len(events)} transitions logged.")
    return {
        "session_id": session_id,
        "seconds": round(time.time() - t_start, 1),
        "frames": frames,
        "unknown_faces": unknown_faces,
        "live": [{"name": v["name"], "status": v["status"], "reason": v["reason"]}
                 for v in live.values()],
        "summary": summary,
        "events": len(events),
    }
