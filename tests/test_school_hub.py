"""Comprehensive tests for the local-first, school-ready School Hub."""
from __future__ import annotations

import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))


@pytest.fixture
def hub_db(tmp_path):
    from core import school_hub
    db = tmp_path / "school_hub.db"
    school_hub.set_db_path(db)
    yield school_hub
    school_hub.set_db_path(None)


def test_csv_import_syllabus_advance_and_pacing(hub_db):
    tt_csv = (
        "days,start_time,end_time,section,subject,teacher,teacher_chat_id,room,minutes_before\n"
        '"Mon,Wed,Fri",09:00,09:45,10-A,Maths,Mr. Sharma,11111,201,5\n'
        '"Mon,Wed,Fri",10:00,10:45,10-B,Maths,Mr. Sharma,11111,204,5\n'
    )
    tt_res = hub_db.import_timetable_csv(tt_csv)
    assert tt_res["added"] == 6
    assert tt_res["skipped"] == 0
    assert tt_res["teachers_created"] == 1
    assert tt_res["sections_created"] == 2

    syl_csv = (
        "grade,subject,seq,chapter,topic_title\n"
        "Grade 10,Maths,1,Quadratic Equations,Standard Form\n"
        "Grade 10,Maths,2,Quadratic Equations,Factorization Method\n"
        "Grade 10,Maths,3,Quadratic Equations,Discriminant & Formula\n"
        "Grade 10,Maths,4,Quadratic Equations,Nature of Roots\n"
    )
    syl_res = hub_db.import_syllabus_csv(syl_csv)
    assert syl_res["added"] == 4

    # 10-A finishes topic 3 -> auto-advances to topic 4 ("Nature of Roots")
    l1 = hub_db.record_lecture_progress("10-A", "Maths", "Discriminant & Formula", status="done", hw_summary="Q1-Q3")
    assert l1["next_topic"] == "Nature of Roots"

    # 10-B is halfway on topic 1 -> continues same topic
    l2 = hub_db.record_lecture_progress("10-B", "Maths", "Standard Form", status="partial")
    assert l2["next_topic"] == "Continue: Standard Form"

    # Pacing drift: 10-B (seq 1) is 2 topics behind 10-A (seq 3)
    pacing = hub_db.get_pacing_overview(grade="Grade 10", subject="Maths")
    assert len(pacing) == 1
    by_sec = {s["section_name"]: s for s in pacing[0]["sections"]}
    assert by_sec["10-A"]["periods_behind"] == 0
    assert by_sec["10-B"]["periods_behind"] == 2


def test_pre_post_alerts_dedup_and_proxy_routing(hub_db):
    hub_db.upsert_teacher("Mr. Sharma", telegram_chat_id="10001", subjects=["Maths"])
    hub_db.upsert_teacher("Ms. Patel", telegram_chat_id="20002", subjects=["Maths"])
    hub_db.import_syllabus_csv(
        "grade,subject,seq,chapter,topic_title\n"
        "Grade 10,Maths,1,Quadratics,Standard Form\n"
        "Grade 10,Maths,2,Quadratics,Factorization\n"
    )
    now = datetime(2026, 12, 28, 8, 56)  # Monday 08:56
    sl = hub_db.add_slot(
        day=now.weekday(), start_time="09:00", end_time="09:45",
        section="10-B", subject="Maths", teacher="Mr. Sharma", room="204", minutes_before=5,
    )
    hub_db.record_lecture_progress("10-B", "Maths", "Standard Form", status="done", hw_summary="Ex 4.1 Q1")

    alerts = hub_db.due_pre_lecture_alerts(now)
    assert len(alerts) == 1
    b = alerts[0]
    assert b["teacher_chat_id"] == "10001"
    assert b["next_topic"] == "Factorization"
    assert "Ex 4.1 Q1" in b["text"]
    hub_db.mark_alert_sent(b["alert_key"], "pre_lecture")
    assert hub_db.due_pre_lecture_alerts(now) == []

    # Assign proxy before class -> substitute gets their OWN brief (distinct alert_key & DM chat ID)
    px = hub_db.assign_proxy(sl["slot_id"], "Ms. Patel", proxy_date=now.date(), reason="Medical leave")
    assert px["substitute_chat_id"] == "20002"
    proxy_alerts = hub_db.due_pre_lecture_alerts(now)
    assert len(proxy_alerts) == 1
    assert proxy_alerts[0]["is_proxy"] is True
    assert proxy_alerts[0]["teacher_chat_id"] == "20002"
    assert "Proxy Lecture Brief" in proxy_alerts[0]["text"]

    # Post-lecture check-in fires 2 min after end_time (09:47) if unlogged today
    chk_time = datetime(2026, 12, 28, 9, 48)
    chks = hub_db.due_post_lecture_checkins(chk_time)
    assert len(chks) == 1
    assert chks[0]["teacher_chat_id"] == "20002"
    assert "hub:log:" in str(chks[0]["reply_markup"])

    # Once logged on that date (e.g. from Smart Blackboard save), check-in stops!
    hub_db.record_lecture_progress("10-B", "Maths", "Factorization", taught_date=now.date(), source="smart_board_save")
    assert hub_db.due_post_lecture_checkins(chk_time) == []


def test_telegram_callbacks_and_teacher_dm_override(hub_db):
    hub_db.upsert_teacher("Ms. Patel", telegram_chat_id="20002", subjects=["Maths"])
    hub_db.import_syllabus_csv(
        "grade,subject,seq,chapter,topic_title\n"
        "Grade 10,Maths,1,Quadratics,Factorization\n"
        "Grade 10,Maths,2,Quadratics,Quadratic Formula\n"
    )
    today = date.today()
    sl = hub_db.add_slot(
        day=today.weekday(), start_time="11:00", end_time="11:45",
        section="10-A", subject="Maths", teacher="Ms. Patel", room="102",
    )
    prepped = []
    handled, toast, reply = hub_db.handle_telegram_callback(
        f"hub:prep:{sl['slot_id']}:{today.isoformat()}",
        chat_id="20002",
        board_prep_cb=lambda brief: prepped.append(brief),
    )
    assert handled and toast == "Board ready" and len(prepped) == 1
    assert prepped[0]["section_name"] == "10-A"

    # Teacher taps Halfway -> pending reply captures exact stopping point
    handled, toast, reply = hub_db.handle_telegram_callback(
        f"hub:log:{sl['slot_id']}:{today.isoformat()}:partial",
        chat_id="20002",
    )
    assert handled and "Halfway" in toast
    dm_ok, dm_reply = hub_db.handle_teacher_dm("stopped at splitting middle term example 3", "20002")
    assert dm_ok and "splitting middle term example 3" in dm_reply
    latest = hub_db.get_latest_progress("10-A", "Maths")
    assert latest["status"] == "partial"

    # Explicit natural update with HW
    dm_ok2, dm_reply2 = hub_db.handle_teacher_dm("10-B Maths stopped at Word Problems HW Q4-Q6", "20002")
    assert dm_ok2 and "10-B" in dm_reply2
    l_b = hub_db.get_latest_progress("10-B", "Maths")
    assert l_b["hw_summary"] == "Q4-Q6"

    # Unknown stranger chat ignored
    assert hub_db.handle_teacher_dm("10-A Maths stopped at hack", "99999") == (False, "")


def test_action_discovery_and_board_hooks(hub_db):
    from core.action_loader import discover_actions
    from actions.school_hub import school_hub_tool
    from PyQt6.QtWidgets import QApplication
    from gui.blackboard import SmartBlackboard

    discovered = discover_actions(REPO / "actions")
    assert discovered.has("school_hub")

    calls = []
    fake_player = type("P", (), {
        "board_command": lambda self, act, payload: calls.append((act, payload)),
        "write_log": lambda self, m: None,
    })()

    hub_db.add_slot(day=date.today().weekday(), start_time="12:00", section="10-A", subject="Physics", teacher="Dr. Rao")
    out = school_hub_tool({"action": "log", "section": "10-A", "subject": "Physics", "topic": "Ohm's Law", "homework": "Ex 12.1"}, player=fake_player)
    assert "Ohm's Law" in out
    out_prep = school_hub_tool({"action": "prepare_board", "section": "10-A", "subject": "Physics"}, player=fake_player)
    assert "10-A" in out_prep
    assert calls and calls[0][0] == "prepare_lecture"

    app = QApplication.instance() or QApplication([])
    board = SmartBlackboard()
    board.prepare_lecture(calls[0][1])
    assert board.subject_in.text() == "Physics"
    assert board.grade_in.text() == "10-A"
    assert any("Ohm's Law" in it.get("text", "") for it in board.canvas.page["texts"])
    board.canvas.page["hw_tags"] = [{"rect": [10, 10, 100, 60], "label": "HW"}]
    hook_rec = hub_db.record_board_save_hook(
        title="Series Resistors", subject="Physics", grade="10-A",
        pdf_path="series.pdf", pages=board.canvas.pages,
    )
    assert hook_rec is not None
    assert hook_rec["last_topic"] == "Series Resistors"
    assert "1 homework" in hook_rec["hw_summary"]
    board.close()


def test_fastapi_school_hub_routes(hub_db):
    import time
    from fastapi.testclient import TestClient
    from dashboard.server import DashboardServer

    srv = DashboardServer()
    srv._tokens["test-tok"] = time.time()
    client = TestClient(srv.app)
    hdr = {"Authorization": "Bearer test-tok"}

    assert client.get("/api/school/snapshot").status_code == 401
    assert client.get("/school").status_code == 200

    r = client.post("/api/school/teachers", headers=hdr, json={
        "name": "Mr. Sharma", "telegram_chat_id": "12345", "subjects": ["Maths"],
    })
    assert r.status_code == 200 and r.json()["ok"] is True

    r2 = client.post("/api/school/slots", headers=hdr, json={
        "days": "daily", "start_time": "09:00", "section": "10-A", "subject": "Maths", "teacher": "Mr. Sharma", "room": "201",
    })
    assert r2.status_code == 200 and len(r2.json()["slots"]) == 7

    r3 = client.post("/api/school/syllabus/import-csv", headers=hdr, json={
        "csv": "grade,subject,seq,chapter,topic_title\nGrade 10,Maths,1,Ch 4,Standard Form\nGrade 10,Maths,2,Ch 4,Quadratic Formula\n",
    })
    assert r3.status_code == 200 and r3.json()["stats"]["added"] == 2

    r4 = client.post("/api/school/progress", headers=hdr, json={
        "section": "10-A", "subject": "Maths", "last_topic": "Standard Form", "status": "done",
    })
    assert r4.status_code == 200 and r4.json()["log"]["next_topic"] == "Quadratic Formula"

    snap = client.get("/api/school/snapshot", headers=hdr)
    assert snap.status_code == 200
    data = snap.json()
    assert len(data["today_schedule"]) == 1
    assert data["today_schedule"][0]["next_topic"] == "Quadratic Formula"

    px = client.post("/api/school/proxy", headers=hdr, json={
        "slot_id": data["today_schedule"][0]["slot_id"],
        "substitute_teacher": "Ms. Patel",
        "reason": "Workshop",
        "send_telegram": False,
    })
    assert px.status_code == 200 and px.json()["proxy"]["substitute_teacher_name"] == "Ms. Patel"


def test_school_hub_legacy_timetable_migration_is_idempotent(hub_db):
    from core import timetable as legacy_tt

    fake_rows = [
        {"id": "cls-legacy1", "subject": "Science", "time": "08:30", "days": [0, 2], "className": "9-A", "room": "Lab 1", "minutes_before": 5, "enabled": True},
    ]
    with patch.object(legacy_tt, "list_classes", return_value=fake_rows):
        n1 = hub_db.migrate_legacy_timetable(default_teacher_name="Dr. Iyer", default_chat_id="55555")
        n2 = hub_db.migrate_legacy_timetable(default_teacher_name="Dr. Iyer", default_chat_id="55555")
    assert n1 == 2
    assert n2 == 0
    assert "cls-legacy1" in hub_db.managed_legacy_ids()
