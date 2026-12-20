"""Command line: probe, enroll, run, eval, delete, export."""
from __future__ import annotations

import argparse
import glob
import json
import sys
import time
from pathlib import Path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="classroom_attendance")
    ap.add_argument("--config", default=None)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_probe = sub.add_parser("probe")
    p_probe.add_argument("--cameras", action="store_true")
    p_probe.add_argument("--camera-index", type=int, default=0)

    p_enroll = sub.add_parser("enroll")
    p_enroll.add_argument("--person", required=True)
    p_enroll.add_argument("--images", nargs="+", required=True, help="paths or glob patterns")
    p_enroll.add_argument("--consent", action="store_true")
    p_enroll.add_argument("--consent-by", required=True)

    p_run = sub.add_parser("run")
    p_run.add_argument("--roster", nargs="*", default=None)
    p_run.add_argument("--seconds", type=float, default=0, help="stop after N seconds; 0 = until Ctrl+C")
    p_run.add_argument("--no-camera", action="store_true")

    p_eval = sub.add_parser("eval")
    p_eval.add_argument("--dataset", required=True)
    p_eval.add_argument("--limit", type=int, default=0)
    p_eval.add_argument("--out", default=None)

    p_del = sub.add_parser("delete")
    p_del.add_argument("--person", required=True)

    p_export = sub.add_parser("export")
    p_export.add_argument("--format", choices=["csv", "sqlite"], default="csv")
    p_export.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    if args.cmd == "probe":
        from classroom_attendance.probe import collect
        print(json.dumps(collect(args.cameras, args.camera_index), indent=2, ensure_ascii=False))
        return 0
    if args.cmd == "eval":
        from classroom_attendance import evalharness
        return evalharness.main(["--dataset", args.dataset, "--limit", str(args.limit)]
                                + (["--out", args.out] if args.out else []))

    from classroom_attendance import FaceEngine
    engine = FaceEngine(args.config)
    try:
        if args.cmd == "enroll":
            engine.start(camera=False)
            paths = []
            for pattern in args.images:
                hits = sorted(glob.glob(pattern)) or ([pattern] if Path(pattern).is_file() else [])
                paths.extend(hits)
            print(json.dumps(engine.enroll(args.person, paths, consent=args.consent,
                                           consent_by=args.consent_by), indent=2))
            return 0
        if args.cmd == "delete":
            engine.start(camera=False)
            print(json.dumps(engine.delete_person(args.person), indent=2))
            return 0
        if args.cmd == "export":
            engine.start(camera=False)
            print(json.dumps(engine.export(args.format, args.out), indent=2))
            return 0
        if args.cmd == "run":
            engine.start(camera=not args.no_camera)
            started = engine.start_session(args.roster)
            print(json.dumps(started, indent=2), flush=True)
            if started.get("status") != "started":
                return 1
            t0 = time.time()
            try:
                while not args.seconds or time.time() - t0 < args.seconds:
                    time.sleep(1.0)
                    st = engine.who_is_present()
                    names = [r["person_id"] for r in st["present"]]
                    print(f"[{time.strftime('%H:%M:%S')}] present={names} records={len(st['records'])}", flush=True)
            except KeyboardInterrupt:
                pass
            finally:
                engine.stop_session()
                print(json.dumps(engine.export("csv"), indent=2))
            return 0
    finally:
        engine.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
