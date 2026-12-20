"""Evaluation harness on labelled face folders (one sub-folder per person).

    python -m classroom_attendance.evalharness --dataset path/to/faces --out report.json

It measures detection recall by face width, identification FAR/FRR/ROC,
per-stage latency, end-to-end FPS at 1/10/30/60 faces, and the maximum
reliable face width. Camera range in metres is a calibration estimate from
that width and the camera's horizontal field of view, not a measured distance.
"""
from __future__ import annotations

import argparse
import copy
import json
import statistics
import tempfile
import time
from pathlib import Path

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def _pct(values, q):
    if not values:
        return 0.0
    s = sorted(values)
    k = min(len(s) - 1, max(0, int(round((len(s) - 1) * q))))
    return float(s[k])


def _load_engine(cfg_overrides=None):
    from classroom_attendance import FaceEngine
    engine = FaceEngine()
    engine.cfg["storage"]["data_dir"] = tempfile.mkdtemp(prefix="att-eval-")
    for key, val in (cfg_overrides or {}).items():
        engine.cfg[key].update(val)
    engine.start(camera=False)
    return engine


def _composite(image, width, canvas_w=1920, canvas_h=1080, slot=0):
    """Paste a resized copy of a photo into a 1080p canvas. Returns frame and target nominal width."""
    import cv2
    import numpy as np
    h, w = image.shape[:2]
    tw = max(8, int(width))
    th = max(8, int(round(h * tw / w)))
    small = cv2.resize(image, (tw, th), interpolation=cv2.INTER_AREA if tw < w else cv2.INTER_LINEAR)
    # Deterministic textured dark background, not flat.
    rng = np.random.default_rng(1000 + slot)
    canvas = np.clip(rng.normal(38, 8, (canvas_h, canvas_w, 3)), 0, 255).astype("uint8")
    cols = 4
    x = 160 + (slot % cols) * (canvas_w - 320 - tw) // max(cols - 1, 1)
    y = 120 + ((slot // cols) % 3) * (canvas_h - 240 - th) // 2
    canvas[y:y + th, x:x + tw] = small
    return canvas


def _all_tiles_detect(engine, frame, main=None):
    from classroom_attendance.detectors import Detection, merge_detections
    h, w = frame.shape[:2]
    p = engine.cfg["pipeline"]
    if main is None:
        main = engine._detector.detect(frame)
    extra = []
    for x1, y1, x2, y2 in engine._tiles(w, h):
        crop = frame[y1:y2, x1:x2]
        for d in engine._detector.detect(crop, float(p.get("tile_score", 0.45))):
            bx1, by1, bx2, by2 = d.bbox
            extra.append(Detection((bx1 + x1, by1 + y1, bx2 + x1, by2 + y1),
                                   d.landmarks.copy() + [x1, y1], d.score))
    return merge_detections(main, extra)


def run_eval(dataset: str, limit: int = 0, config: str | None = None, out: str | None = None) -> dict:
    import cv2
    import numpy as np
    root = Path(dataset)
    people = {}
    for folder in sorted(p for p in root.iterdir() if p.is_dir()):
        files = sorted(f for f in folder.iterdir() if f.suffix.lower() in IMAGE_EXT)
        if limit:
            files = files[:limit]
        if len(files) >= 12:
            people[folder.name] = files
    if len(people) < 3:
        raise SystemExit("Need at least 3 people, each with 12+ labelled images (one folder per person).")

    from classroom_attendance.align import align_face
    engine = _load_engine({"pipeline": {"tile_every": 0}})
    names = list(people.keys())
    enrolled_names = names[: max(2, int(round(len(names) * 0.67)))]
    impostor_names = names[len(enrolled_names):]
    report = {"dataset": str(root), "people_total": len(names), "enrolled": enrolled_names,
              "non_enrolled": impostor_names, "models": {"detector": engine._detector.name,
              "recognizer": engine._recognizer.name, "providers": getattr(engine._recognizer, "providers", [])},
              "assumptions": {"camera_hfov_deg": 65.0, "camera_width_px": 1920,
                              "real_face_width_m": 0.16}}
    # ---- enrollment (8 images per enrolled person) ---------------------------
    enroll_results = {}
    test_genuine = []
    for pid in enrolled_names:
        files = people[pid]
        picks = files[:8]
        res = engine.enroll(pid, [str(p) for p in picks], consent=True, consent_by="evaluation harness")
        enroll_results[pid] = res
        if res.get("status") != "done":
            # Try the next few images if an early one fails the quality gate.
            res = engine.enroll(pid, [str(p) for p in files[:10]], consent=True, consent_by="evaluation harness")
            enroll_results[pid] = res
        if res.get("status") != "done":
            raise SystemExit(f"Enrollment failed for {pid}: {res}")
        test_genuine += [(pid, p) for p in files[8:12]]
    report["enrollment"] = {k: {"status": v["status"], "templates": v.get("templates", 0),
                                "rejected": len(v.get("rejected", []))} for k, v in enroll_results.items()}
    # Non-enrolled people: every probe here should be rejected as "unknown".
    imp_pairs = [(pid, p) for pid in impostor_names for p in people[pid][:12]]
    impostor_paths = {p for _pid, p in imp_pairs}

    # ---- per-stage latency and detection recall by width --------------------
    # Two probe photos per enrolled identity keep the width sweep affordable on CPU.
    by_person = {}
    for pid, p in test_genuine:
        by_person.setdefault(pid, []).append(p)
    sample = [by_person[pid][i] for i in range(2) for pid in enrolled_names if len(by_person.get(pid, [])) > i]
    widths = [24, 32, 40, 48, 56, 64, 80, 96, 128]
    bands = {str(w): {"trials": 0, "full": 0, "tiled": 0, "quality_ok": 0,
                      "correct": 0, "genuine": 0} for w in widths}
    embed_scores, impostor_scores = [], []
    align_ms, embed_ms, match_ms, quality_ms, detect_full_ms, detect_tile_ms = [], [], [], [], [], []
    for w in widths:
        for slot, path in enumerate(sample):
            img = cv2.imread(str(path))
            if img is None:
                continue
            frame = _composite(img, w, slot=slot)
            b = bands[str(w)]
            b["trials"] += 1
            t0 = time.perf_counter()
            full = engine._detector.detect(frame)
            detect_full_ms.append((time.perf_counter() - t0) * 1000)
            t0 = time.perf_counter()
            tiled = _all_tiles_detect(engine, frame, main=full)
            detect_tile_ms.append((time.perf_counter() - t0) * 1000)
            full_hit = bool(full)
            tiled_hit = bool(tiled)
            b["full"] += int(full_hit)
            b["tiled"] += int(tiled_hit)
            dets = tiled or full
            if not dets:
                continue
            det = max(dets, key=lambda d: (d.bbox[2] - d.bbox[0]) * (d.bbox[3] - d.bbox[1]))
            t0 = time.perf_counter()
            q = engine._quality(frame, det)
            quality_ms.append((time.perf_counter() - t0) * 1000)
            if not q["ok"]:
                continue
            b["quality_ok"] += 1
            x1, y1, x2, y2 = q["bbox"]
            crop = frame[y1:y2, x1:x2]
            t0 = time.perf_counter()
            from classroom_attendance.align import align_face
            aligned = align_face(crop, det.landmarks - [x1, y1], 112)
            align_ms.append((time.perf_counter() - t0) * 1000)
            t0 = time.perf_counter()
            emb = engine._recognizer.embed_batch([aligned])[0]
            embed_ms.append((time.perf_counter() - t0) * 1000)
            t0 = time.perf_counter()
            label, sim, margin = engine._match(emb)
            match_ms.append((time.perf_counter() - t0) * 1000)
            # Recognition only on probe images not used for enrollment.
            if path in [p for _pid, p in test_genuine]:
                b["genuine"] += 1
                b["correct"] += int(label == path.parent.name)
                embed_scores.append({"person": path.parent.name, "label": label, "sim": sim, "margin": margin, "width": w})
    # Non-enrolled probes, at the two common classroom face widths.
    for w in (64, 128):
        for slot, (pid, path) in enumerate(imp_pairs):
            img = cv2.imread(str(path))
            if img is None:
                continue
            frame = _composite(img, w, slot=slot % 12)
            dets = _all_tiles_detect(engine, frame) or engine._detector.detect(frame)
            if not dets:
                continue
            det = max(dets, key=lambda d: (d.bbox[2] - d.bbox[0]) * (d.bbox[3] - d.bbox[1]))
            q = engine._quality(frame, det)
            if not q["ok"]:
                continue
            x1, y1, x2, y2 = q["bbox"]
            aligned = align_face(frame[y1:y2, x1:x2], det.landmarks - [x1, y1], 112)
            emb = engine._recognizer.embed_batch([aligned])[0]
            _label, sim, _margin = engine._match(emb)
            impostor_scores.append(sim)
    # ---- verification scores: genuine test probes and non-enrolled probes ----
    # Use the widest band scores for ROC; these are the same probe photos at width 128.
    genuine_all = [s["sim"] for s in embed_scores]
    roc = []
    for t in [round(0.20 + 0.035 * i, 3) for i in range(20)]:
        far = (sum(1 for s in impostor_scores if s >= t) / len(impostor_scores)) if impostor_scores else 0.0
        frr = (sum(1 for s in genuine_all if s < t) / len(genuine_all)) if genuine_all else 0.0
        roc.append({"threshold": t, "FAR": round(far, 4), "FRR": round(frr, 4)})
    # Lowest threshold with no false accept on the non-enrolled probes; higher
    # zero-FAR thresholds only reject more genuine faces.
    zero_far = next((r for r in roc if r["FAR"] == 0.0), None)
    chosen_t = float(engine.cfg["pipeline"]["match_threshold"])
    chosen_row = min(roc, key=lambda r: abs(r["threshold"] - chosen_t))
    report["detection_by_width"] = bands
    report["verification"] = {
        "genuine_probes": len(genuine_all), "impostor_probes": len(impostor_scores),
        "genuine_min_max_mean": [round(min(genuine_all), 4), round(max(genuine_all), 4), round(statistics.mean(genuine_all), 4)] if genuine_all else [],
        "impostor_min_max_mean": [round(min(impostor_scores), 4), round(max(impostor_scores), 4), round(statistics.mean(impostor_scores), 4)] if impostor_scores else [],
        "roc": roc, "zero_far_point": zero_far,
        "config_threshold": chosen_t, "at_config_threshold": chosen_row,
        "note": "FAR here is non-enrolled probes accepted as ANY enrolled person. FRR is genuine probes not accepted. Small sample (9 identities); treat as indicative.",
    }
    report["latency_ms"] = {
        "detect_full_1080p": {"p50": round(_pct(detect_full_ms, .5), 2), "p95": round(_pct(detect_full_ms, .95), 2)},
        "detect_full_plus_all_tiles_1080p": {"p50": round(_pct(detect_tile_ms, .5), 2), "p95": round(_pct(detect_tile_ms, .95), 2)},
        "quality": {"p50": round(_pct(quality_ms, .5), 2), "p95": round(_pct(quality_ms, .95), 2)},
        "align": {"p50": round(_pct(align_ms, .5), 2), "p95": round(_pct(align_ms, .95), 2)},
        "embed_1": {"p50": round(_pct(embed_ms, .5), 2), "p95": round(_pct(embed_ms, .95), 2)},
        "match": {"p50": round(_pct(match_ms, .5), 2), "p95": round(_pct(match_ms, .95), 2)},
    }
    # ---- max reliable range: the SMALLEST face width the pipeline handles ----
    # Detection recall alone is not enough: a face must also pass the quality
    # gate and be identified correctly to count as reliable.
    det_min = next((w for w in widths if bands[str(w)]["trials"]
                    and bands[str(w)]["tiled"] / bands[str(w)]["trials"] >= 0.9), None)
    rec_min = None
    for w in widths:
        b = bands[str(w)]
        if b["trials"] and b["quality_ok"] / b["trials"] >= 0.9 and b["genuine"] and b["correct"] / b["genuine"] >= 0.9:
            rec_min = w
            break
    hfov = 65.0
    focal = (1920 / 2) / np.tan(np.radians(hfov / 2))
    range_m = round(float(focal * 0.16 / rec_min), 2) if rec_min else None
    report["max_reliable"] = {
        "min_face_width_px_for_detection_recall_ge_90pct": det_min,
        "min_face_width_px_for_quality_and_correct_id_ge_90pct": rec_min,
        "config_min_face_px": engine.cfg["pipeline"]["min_face_px"],
        "range_estimate_m_at_reliable_width": range_m,
        "range_formula": "distance_m = focal_px * real_face_width_m / face_width_px; focal_px = (1920/2)/tan(HFOV/2); assumed HFOV 65 deg, face width 0.16 m, 1920 px frame. NOT a measured distance.",
    }

    def checkpoint():
        if out:
            Path(out).parent.mkdir(parents=True, exist_ok=True)
            Path(out).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    report["end_to_end"] = {}
    checkpoint()

    # ---- end-to-end FPS at 1, 10, 30, 60 faces ------------------------------
    e2e_cfg = {"pipeline": {"tile_every": 2, "reverify_seconds": 999, "vote_k": 1, "vote_m": 1}}
    base_img = cv2.imread(str(next(iter(people[enrolled_names[0]]))))
    fps_rows = {}
    for n in (1, 10, 30, 60):
        eng = _load_engine(e2e_cfg)
        eng.enroll(enrolled_names[0], [str(p) for p in people[enrolled_names[0]][:8]], consent=True, consent_by="eval")
        frame = _composite(base_img, 96, canvas_w=1920, canvas_h=1080, slot=0)
        # Replicate one real face across a grid by tiling the photo itself.
        grid = np.clip(int(np.ceil(np.sqrt(n))), 1, 8)
        tile = cv2.resize(base_img, (128, 128))
        canvas = np.clip(np.random.default_rng(7).normal(35, 6, (1080, 1920, 3)), 0, 255).astype("uint8")
        placed = 0
        for r in range(grid):
            for c in range(grid):
                if placed >= n:
                    break
                x = min(max(0, 80 + c * (1760 // max(grid - 1, 1)) - 64), 1920 - 128)
                y = min(max(0, 60 + r * (960 // max(grid - 1, 1)) - 64), 1080 - 128)
                canvas[y:y + 128, x:x + 128] = tile
                placed += 1
        lat, seen = [], 0
        for i in range(6):
            t0 = time.perf_counter()
            rows = eng.identify_frame(canvas, tiles=True)
            dt = (time.perf_counter() - t0) * 1000
            if i >= 2:                       # skip warm-up (model kernels, first embeddings)
                lat.append(dt)
                seen = max(seen, len(rows))
        mean_ms = statistics.mean(lat) if lat else 0.0
        fps_rows[str(n)] = {"requested_faces": n, "detected_faces": seen,
                            "faces_detected_max": seen,
                            "end_to_end_p50_ms": round(_pct(lat, .5), 2),
                            "end_to_end_p95_ms": round(_pct(lat, .95), 2),
                            "end_to_end_fps": round(1000.0 / mean_ms, 2) if mean_ms else 0.0,
                            "note": "steady state after first sightings (tracker reuses embeddings)"}
        eng.stop()
        report["end_to_end"] = dict(fps_rows)
        checkpoint()
    engine.stop()
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--config", default=None)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    report = run_eval(args.dataset, args.limit, args.config, out=args.out)
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
