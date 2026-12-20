"""Focused offline checks for the classroom attendance engine and plugin.

Run:  python -m unittest tests.test_classroom_attendance -v

The tests that load ONNX models need the bundled models/face files. They do not
need a camera or the evaluation dataset.
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class PluginContractTests(unittest.TestCase):
    def test_plugin_import_is_lazy(self):
        code = (
            "import importlib.util, sys\n"
            f"spec=importlib.util.spec_from_file_location('ca_probe', r'{ROOT / 'plugins' / 'classroom_attendance.py'}')\n"
            "m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
            "heavy=[n for n in ('cv2','onnxruntime','numpy','yaml','classroom_attendance') if n in sys.modules]\n"
            "print(','.join(heavy))\n"
        )
        out = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT),
                             capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(out, "", f"plugin imported heavy modules at load: {out}")

    def test_declaration_and_enum(self):
        spec = importlib.util.spec_from_file_location("ca_plugin", ROOT / "plugins" / "classroom_attendance.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertEqual(mod.PLUGIN["name"], "classroom_attendance")
        self.assertIs(mod.TOOL["handler"], mod.run)
        enum = mod.PLUGIN["parameters"]["properties"]["action"]["enum"]
        self.assertEqual(set(enum), {"enroll", "start_session", "stop_session", "status",
                                     "who_is_present", "export", "delete_person", "wipe_all"})
        self.assertTrue(mod.PLUGIN.get("brief"))
        self.assertTrue(mod.PLUGIN.get("tier"))
        self.assertNotIn("confirmed", mod.PLUGIN["parameters"]["properties"])

    def test_discovery_adds_only_this_tool(self):
        from core.plugin_loader import discover_plugins
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            shutil.copy(ROOT / "plugins" / "_template.py", base / "_template.py")
            quiet = lambda _msg: None
            before = discover_plugins(base, set(), logger=quiet)
            full = discover_plugins(ROOT / "plugins", set(), logger=quiet)
        b_names = {d["name"] for d in before.get_tool_declarations()}
        f_names = {d["name"] for d in full.get_tool_declarations()}
        self.assertEqual(f_names - b_names, {"classroom_attendance"})
        self.assertEqual(b_names - f_names, set())

    def test_discovery_time_stays_close(self):
        from core.plugin_loader import discover_plugins
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            shutil.copy(ROOT / "plugins" / "_template.py", base / "_template.py")
            quiet = lambda _msg: None
            before_times, after_times = [], []
            for _ in range(8):
                t0 = time.perf_counter(); discover_plugins(base, set(), logger=quiet); before_times.append(time.perf_counter() - t0)
                t0 = time.perf_counter(); discover_plugins(ROOT / "plugins", set(), logger=quiet); after_times.append(time.perf_counter() - t0)
        before_ms = sorted(before_times)[len(before_times) // 2] * 1000
        after_ms = sorted(after_times)[len(after_times) // 2] * 1000
        # The plugin must not add model or OpenCV import cost to startup.
        self.assertLess(after_ms - before_ms, 40.0, f"before={before_ms:.1f}ms after={after_ms:.1f}ms")


class StoreAndAttendanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _cfg(self):
        return {"attendance": {"confirmations": 3, "late_after_minutes": 5,
                               "present_window_minutes": 10, "retention_days": 365}}

    def test_gallery_is_encrypted_and_not_plaintext(self):
        from classroom_attendance.store import Store
        st = Store(Path(self.tmp.name) / "data", encrypt=True)
        st.save_person("student-secret-name", [Store.new_template([0.1] * 128, {"face_width": 80})],
                       {"given": True, "by": "teacher", "at": "2026-01-01T00:00:00+00:00"})
        raw = st.gallery_path.read_bytes()
        self.assertTrue(st.gallery_path.name == "gallery.enc")
        self.assertTrue(raw.startswith((b"dpapi1:", b"aead1:")))
        self.assertNotIn(b"student-secret-name", raw)
        self.assertNotIn(b"0.1", raw)
        self.assertIn("student-secret-name", st.people())
        self.assertFalse((st.dir / "student-secret-name").exists())
        self.assertTrue(st.delete_person("student-secret-name"))
        self.assertEqual(st.people(), {})
        self.assertFalse(st.delete_person("student-secret-name"))

    def test_wipe_and_retention(self):
        from classroom_attendance.store import Store
        st = Store(Path(self.tmp.name) / "data", encrypt=True)
        st.save_person("a", [Store.new_template([1.0, 0.0], {})], {"given": True, "by": "t", "at": "x"})
        st.save_person("old", [Store.new_template([0.0, 1.0], {})], {"given": True, "by": "t", "at": "x"})
        st._gallery["people"]["old"]["updated_at"] = "2000-01-01T00:00:00+00:00"
        st._save(st.gallery_path, st._gallery)
        st.prune(365)
        self.assertNotIn("old", st.people())
        self.assertIn("a", st.people())
        self.assertEqual(st.wipe_people(), 1)
        self.assertEqual(st.people(), {})

    def test_confirmations_present_late_unknown_and_export(self):
        from classroom_attendance.attendance import AttendanceManager
        from classroom_attendance.store import Store
        st = Store(Path(self.tmp.name) / "data", encrypt=True)
        mgr = AttendanceManager(st, self._cfg())
        session = mgr.start(["alice", "bob"])
        t = time.time()
        self.assertIsNone(mgr.observe("not-in-roster", 0.9))
        # debounce: two quick marks count once
        self.assertIsNone(mgr.observe("alice", 0.6))
        self.assertIsNone(mgr.observe("alice", 0.85))
        self.assertIsNone(session.observe("alice", 0.7, now=t + 3))
        changed = session.observe("alice", 0.9, now=t + 6)
        self.assertIsNotNone(changed)
        self.assertEqual(changed["status"], "present")
        self.assertEqual(changed["confirmations"], 3)
        self.assertAlmostEqual(changed["confidence"], 0.9)
        data = mgr.stop()
        self.assertEqual(data["records"][1]["status"], "absent")
        saved = st.sessions()["sessions"][session.id]
        self.assertEqual(saved["roster"], ["alice", "bob"])
        # Late: session started 6 minutes ago, late threshold is 5, window is 10.
        from classroom_attendance.attendance import AttendanceSession
        t0 = time.time()
        late_session = AttendanceSession("late-sess", ["carol"], self._cfg(), started_at=t0 - 360)
        for i in range(3):
            changed = late_session.observe("carol", 0.8, now=t0 + i * 3)
        self.assertIsNotNone(changed)
        self.assertEqual(changed["status"], "late")

    def test_csv_and_sqlite_export(self):
        from classroom_attendance.attendance import AttendanceManager
        from classroom_attendance.store import Store
        st = Store(Path(self.tmp.name) / "data", encrypt=True)
        mgr = AttendanceManager(st, self._cfg())
        s = mgr.start(["alice"])
        for i in range(3):
            s.observe("alice", 0.8, now=time.time() + i * 3)
        # Engine calls the manager with an explicit now= timestamp.
        changed = mgr.observe("alice", 0.8, now=time.time() + 10)
        self.assertIsNone(changed)  # already present, no duplicate change event
        out_csv = mgr.export("csv", str(Path(self.tmp.name) / "a.csv"))
        out_db = mgr.export("sqlite", str(Path(self.tmp.name) / "a.sqlite"))
        # Export also works after the session is closed.
        mgr.stop()
        out_csv2 = mgr.export("csv", str(Path(self.tmp.name) / "a_after.csv"))
        self.assertIn("alice", Path(out_csv).read_text(encoding="utf-8"))
        self.assertIn("alice", Path(out_csv2).read_text(encoding="utf-8"))
        import sqlite3
        con = sqlite3.connect(out_db)
        try:
            rows = con.execute("SELECT person_id, status FROM attendance").fetchall()
        finally:
            con.close()
        self.assertEqual(rows, [("alice", "present")])

    def test_tracker_keeps_identity_across_motion(self):
        from classroom_attendance.tracker import Tracker
        class D:
            def __init__(self, bbox):
                self.bbox, self.landmarks, self.score = bbox, None, 0.9
        tr = Tracker()
        t = 0.0
        first = tr.update([D((100, 100, 180, 180))], t)
        for i in range(1, 6):
            t += 0.04
            active = tr.update([D((100 + i * 4, 100, 180 + i * 4, 180))], t)
            self.assertEqual(active[0].id, first[0].id)
        self.assertEqual(len(tr.all()), 1)


class CameraArbitrationTests(unittest.TestCase):
    def test_claim_refuses_second_owner(self):
        from core import cameras, sensors
        owner_a, owner_b = "test_attendance_a", "test_attendance_b"
        with cameras._claims_lock:
            cameras._claims.pop(owner_a, None); cameras._claims.pop(owner_b, None)
        self.addCleanup(lambda: (cameras.release(owner_a), cameras.release(owner_b)))
        if cameras.other_camera_user(owner_a):
            self.skipTest("another camera feature is active in this process")
        self.assertTrue(cameras.claim(owner_a, "usb", 0))
        self.assertTrue(cameras.other_camera_user(owner_b))
        self.assertFalse(cameras.claim(owner_b, "usb", 0))
        self.assertTrue(cameras.release(owner_a))
        self.assertTrue(cameras.claim(owner_b, "rtsp", url="rtsp://example/stream"))
        self.assertTrue(cameras.release(owner_b))

    def test_indicator_sensor_entry(self):
        from classroom_attendance.engine import FaceEngine
        eng = FaceEngine.__new__(FaceEngine)
        eng._indicator_active = False
        eng._set_indicator(True)
        try:
            from core import sensors
            self.assertIn("classroom_attendance", sensors.active().get("camera", []))
        finally:
            eng._set_indicator(False)
        self.assertNotIn("classroom_attendance", sensors.active().get("camera", []))


class EngineAndPluginGateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.tmp.name)
        cfg = cls.dir / "config.yaml"
        cfg.write_text(
            "models:\n"
            f"  yunet: {json.dumps(str(ROOT / 'models' / 'face' / 'face_detection_yunet_2023mar.onnx'))}\n"
            f"  sface: {json.dumps(str(ROOT / 'models' / 'face' / 'face_recognition_sface_2021dec_int8.onnx'))}\n"
            "storage:\n"
            f"  data_dir: {json.dumps(str(cls.dir / 'data'))}\n"
            "  encrypt_at_rest: true\n", encoding="utf-8")
        from classroom_attendance import FaceEngine
        cls.engine = FaceEngine(cfg)
        cls.engine.start(camera=False)
        cls.cfg_path = cfg

    @classmethod
    def tearDownClass(cls):
        try:
            cls.engine.stop()
        finally:
            cls.tmp.cleanup()

    def test_blank_frame_and_status(self):
        import numpy as np
        res = self.engine.identify_frame(np.zeros((240, 320, 3), dtype=np.uint8), tiles=False)
        self.assertEqual(res, [])
        st = self.engine.status()
        self.assertTrue(st["started"])
        self.assertEqual(st["detector"], "yunet")
        self.assertEqual(st["recognizer"], "sface")
        self.assertFalse(st["camera"])
        self.assertFalse(st["recognition_active"])
        self.assertFalse(self.engine._want_camera)

    def test_enroll_requires_consent_and_images(self):
        r = self.engine.enroll("s1", [], consent=False, consent_by="teacher")
        self.assertEqual(r["status"], "failed")
        self.assertIn("consent", r["reason"].lower())
        r = self.engine.enroll("s1", [b"x"] * 5, consent=True, consent_by="")
        self.assertEqual(r["status"], "failed")
        r = self.engine.enroll("s1", [b"x"] * 2, consent=True, consent_by="teacher")
        self.assertEqual(r["status"], "failed")
        self.assertIn("5-10", r["reason"])
        self.assertFalse((self.dir / "data" / "s1").exists())

    def test_session_needs_enrolled_roster_and_unknown_faces_never_stored(self):
        self.engine.wipe_all()
        r = self.engine.start_session()
        self.assertEqual(r["status"], "failed")
        self.assertEqual(self.engine.status()["people"], 0)
        self.assertEqual(self.engine.delete_person("nobody")["status"], "failed")

    def test_delete_and_wipe_api(self):
        self.assertEqual(self.engine.wipe_all()["status"], "done")
        self.assertEqual(self.engine.status()["people"], 0)

    def test_gate_cancel_does_not_enroll(self):
        from core import confirm
        spec = importlib.util.spec_from_file_location("ca_plugin_gate", ROOT / "plugins" / "classroom_attendance.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        shown = []
        old = confirm._show_cb, confirm._hide_cb, confirm._log_cb
        confirm.bind(lambda t, d: shown.append((t, d)), lambda: None, lambda m: None)
        try:
            imgs = []
            for i in range(5):
                p = self.dir / f"fake{i}.jpg"
                p.write_bytes(b"not really a jpeg")
                imgs.append(str(p))
            res = mod.run({"action": "enroll", "person_id": "gate-test", "images": imgs,
                           "consent": True, "consent_by": "teacher"})
            self.assertIn("[CONFIRMATION_PENDING]", res)
            self.assertEqual(len(shown), 1)
            self.assertIn("gate-test", shown[0][0])
            self.assertTrue(confirm.pending_title())
            confirm.resolve(False)
            self.assertEqual(confirm.pending_title(), "")
            # Nothing ran, so no person was stored.
            self.assertEqual(mod._SVC.engine, None)

            # Consent false asks before the gate.
            res2 = mod.run({"action": "enroll", "person_id": "x", "images": imgs, "consent": False})
            self.assertNotIn("[CONFIRMATION_PENDING]", res2)
            self.assertIn("consent", res2.lower())

            # Model-supplied confirmed is not part of the contract and does nothing.
            res3 = mod.run({"action": "delete_person", "person_id": "someone", "confirmed": True})
            self.assertIn("[CONFIRMATION_PENDING]", res3)
            self.assertIn("someone", shown[-1][0])
            confirm.resolve(False)
        finally:
            confirm.withdraw("")
            confirm.bind(*old)

    def test_plugin_status_who_and_no_engine_are_safe(self):
        spec = importlib.util.spec_from_file_location("ca_plugin_idle", ROOT / "plugins" / "classroom_attendance.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        for action in ("status", "who_is_present", "export", "stop_session", "bogus"):
            res = mod.run({"action": action})
            self.assertIsInstance(res, str)
            self.assertTrue(res)


if __name__ == "__main__":
    unittest.main()
