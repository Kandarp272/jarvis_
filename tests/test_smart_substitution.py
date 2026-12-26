"""Tests for Smart Substitution Finder (free-period matching, fairness & zero double-booking)."""
from __future__ import annotations

import sys
import time
from datetime import date
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))


@pytest.fixture
def sub_hub(tmp_path):
    from core import school_hub
    school_hub.set_db_path(tmp_path / "school_hub.db")
    yield school_hub
    school_hub.set_db_path(None)


def _seed_school(hub):
    d = date(2026, 12, 28)  # Monday
    hub.upsert_teacher("Mr. Sharma", telegram_chat_id="101", subjects=["Mathematics"])
    hub.upsert_teacher("Ms. Patel", telegram_chat_id="102", subjects=["Physics", "Mathematics"])
    hub.upsert_teacher("Dr. Rao", telegram_chat_id="103", subjects=["Chemistry"])
    hub.upsert_teacher("Mrs. Verma", telegram_chat_id="104", subjects=["English"])
    hub.upsert_teacher("Mr. Joshi", telegram_chat_id="105", subjects=["Mathematics"])

    # Absent teacher Mr. Sharma teaches 10-B Maths 09:00-09:45 and 10-A Maths 10:00-10:45
    sl_10b = hub.add_slot(day=0, start_time="09:00", end_time="09:45", section="10-B", subject="Mathematics", teacher="Mr. Sharma")
    sl_10a = hub.add_slot(day=0, start_time="10:00", end_time="10:45", section="10-A", subject="Mathematics", teacher="Mr. Sharma")
    # Dr. Rao has a STAGGERED overlapping class 09:20-10:05 -> BUSY for 10-B!
    hub.add_slot(day=0, start_time="09:20", end_time="10:05", section="9-A", subject="Chemistry", teacher="Dr. Rao")
    # Mr. Joshi already teaches Maths at 09:00-09:45 -> BUSY for 10-B, FREE for 10-A!
    hub.add_slot(day=0, start_time="09:00", end_time="09:45", section="9-B", subject="Mathematics", teacher="Mr. Joshi")
    # Ms. Patel knows 10-B (teaches Physics later at 11:00) and matches Mathematics!
    hub.add_slot(day=0, start_time="11:00", end_time="11:45", section="10-B", subject="Physics", teacher="Ms. Patel")
    # Mrs. Verma is free all morning (non-subject backup)
    return d, sl_10b, sl_10a


def test_staggered_overlap_ranking_and_existing_proxy_conflict(sub_hub):
    d, sl_10b, _sl_10a = _seed_school(sub_hub)

    res = sub_hub.find_available_substitutes(sl_10b["slot_id"], target_date=d)
    avail_names = [c["name"] for c in res["available"]]
    busy_names = [c["name"] for c in res["busy"]]

    # Both Dr. Rao (staggered 09:20-10:05) and Mr. Joshi (09:00-09:45) are BUSY!
    assert "Dr. Rao" in busy_names and "Mr. Joshi" in busy_names
    assert "Mr. Sharma" not in avail_names and "Mr. Sharma" not in busy_names

    # Ms. Patel MUST rank #1 (matches Mathematics + knows 10-B + free buffer!)
    assert avail_names[0] == "Ms. Patel"
    assert res["available"][0]["subject_match"] is True
    assert res["available"][0]["knows_section"] is True
    assert "Mrs. Verma" in avail_names

    # If Ms. Patel gets assigned an overlapping proxy on another class, she becomes BUSY!
    other_sl = sub_hub.add_slot(day=0, start_time="09:10", end_time="09:40", section="8-A", subject="Science", teacher="Mr. Khan")
    sub_hub.assign_proxy(other_sl["slot_id"], "Ms. Patel", proxy_date=d)
    res2 = sub_hub.find_available_substitutes(sl_10b["slot_id"], target_date=d)
    assert any(b["name"] == "Ms. Patel" and "Proxy" in b["reason"] for b in res2["busy"])
    avail2 = [c["name"] for c in res2["available"]]
    assert "Ms. Patel" not in avail2
    # Both Mrs. Verma and relieved Mr. Khan are free now (tied score -> alphabetical)
    assert "Mrs. Verma" in avail2 and "Mr. Khan" in avail2


def test_absence_cover_plan_and_auto_assign_and_voice(sub_hub):
    from actions.school_hub import school_hub_tool

    d, sl_10b, sl_10a = _seed_school(sub_hub)
    plan = sub_hub.build_absence_cover_plan("Mr. Sharma", target_date=d)
    assert len(plan["periods"]) == 2
    assert plan["periods"][0]["recommended"]["name"] == "Ms. Patel"
    # Second period (10:00-10:45): both Ms. Patel and Mr. Joshi match Maths, Mr. Joshi is free (higher or equal load balance)
    assert plan["periods"][1]["recommended"]["subject_match"] is True

    # Auto-assign picks Ms. Patel for 10-B
    px = sub_hub.auto_assign_proxy(sl_10b["slot_id"], proxy_date=d, reason="Sick leave")
    assert px["substitute_teacher_name"] == "Ms. Patel"

    # Voice actions return crisp readable output
    out_find = school_hub_tool({"action": "find_substitutes", "slot_id": sl_10a["slot_id"], "date": d.isoformat()})
    assert "Free substitutes" in out_find
    out_plan = school_hub_tool({"action": "absence_plan", "teacher": "Mr. Sharma", "date": d.isoformat()})
    assert "Cover plan for Mr. Sharma" in out_plan


def test_fastapi_proxy_suggest_and_auto_assign(sub_hub):
    from fastapi.testclient import TestClient
    from dashboard.server import DashboardServer

    d, sl_10b, _ = _seed_school(sub_hub)
    srv = DashboardServer()
    srv._tokens["tok-px"] = time.time()
    client = TestClient(srv.app)
    hdr = {"Authorization": "Bearer tok-px"}

    assert client.get(f"/api/school/proxy/suggest?slot_id={sl_10b['slot_id']}").status_code == 401

    r_sug = client.get(f"/api/school/proxy/suggest?slot_id={sl_10b['slot_id']}&date={d.isoformat()}", headers=hdr)
    assert r_sug.status_code == 200
    assert r_sug.json()["available"][0]["name"] == "Ms. Patel"

    r_plan = client.get(f"/api/school/proxy/absence-plan?teacher=Mr.%20Sharma&date={d.isoformat()}", headers=hdr)
    assert r_plan.status_code == 200 and len(r_plan.json()["periods"]) == 2

    r_auto = client.post("/api/school/proxy/auto-assign", headers=hdr, json={
        "slot_id": sl_10b["slot_id"],
        "date": d.isoformat(),
        "reason": "Conference",
        "send_telegram": False,
    })
    assert r_auto.status_code == 200
    assert r_auto.json()["proxy"]["substitute_teacher_name"] == "Ms. Patel"
