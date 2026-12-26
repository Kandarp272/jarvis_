"""Tests for canonical `.xlsx`/`.xls` timetable template & drop-in folder auto-sync."""
from __future__ import annotations

import base64
import sys
import time
from datetime import time as dt_time
from pathlib import Path

import openpyxl
import pytest

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))


@pytest.fixture
def isolated_excel(tmp_path):
    from core import school_hub, timetable_excel
    school_hub.set_db_path(tmp_path / "school_hub.db")
    timetable_excel.set_import_folder(tmp_path / "imports")
    yield timetable_excel, school_hub
    timetable_excel.set_import_folder(None)
    school_hub.set_db_path(None)


def test_real_folder_and_template_assets_exist():
    folder = REPO / "memory" / "timetable_imports"
    tpl = folder / "Veridic_Timetable_Template.xlsx"
    readme = folder / "README.md"
    assert folder.is_dir()
    assert tpl.is_file() and tpl.stat().st_size > 2000
    assert readme.is_file()
    wb = openpyxl.load_workbook(str(tpl), read_only=True)
    assert wb.sheetnames == ["Timetable", "Teachers", "Sections", "Instructions"]
    wb.close()


def test_template_roundtrip_excel_times_and_folder_dedup(isolated_excel):
    xl, hub = isolated_excel
    assets = xl.ensure_import_folder_assets()
    tpl = Path(assets["template"])
    assert tpl.is_file()

    # Auto-sync skips untouched template file & Excel ~$ lock files
    (tpl.parent / "~$temp.xlsx").write_bytes(b"lock")
    s0 = xl.sync_timetable_folder()
    assert s0["files_synced"] == []
    assert xl.TEMPLATE_FILENAME in s0["skipped"]

    # Create a real workbook with native Excel time + float time fraction (0.375 == 09:00)
    wb = openpyxl.load_workbook(str(tpl))
    ws = wb["Timetable"]
    ws.append(["Mon,Wed", dt_time(14, 5), 0.6180555556, "11-A", "Grade 11", "Chemistry", "Dr. Nair", "Lab 2", 10, "Yes"])
    wb["Teachers"].append(["Dr. Nair", "77777", "Chemistry", "Yes"])
    wb["Sections"].append(["11-A", "Grade 11", "-100999", "Yes"])
    user_file = tpl.parent / "school_timetable.xlsx"
    wb.save(str(user_file))
    wb.close()

    # First sync imports everything cleanly
    s1 = xl.sync_timetable_folder()
    assert len(s1["files_synced"]) == 1
    assert s1["errors"] == []
    assert s1["files_synced"][0]["slots_added"] > 0

    t_nair = hub.get_teacher("Dr. Nair")
    assert t_nair is not None and t_nair["telegram_chat_id"] == "77777"
    sec_11 = hub.get_section("11-A")
    assert sec_11 is not None and sec_11["class_group_chat_id"] == "-100999"

    # Verify native time object & fractional float time parsed cleanly
    wed_slots = [sl for sl in hub.list_slots(day=2) if sl["section_name"] == "11-A"]
    assert len(wed_slots) == 1
    assert wed_slots[0]["start_time"] == "14:05"
    assert wed_slots[0]["end_time"] == "14:50"

    # Second scan with unchanged file does NOT re-import (SHA-256 dedup)
    s2 = xl.sync_timetable_folder()
    assert s2["files_synced"] == []


def test_xls_honest_message_without_xlrd(isolated_excel):
    xl, _ = isolated_excel
    try:
        import xlrd  # noqa: F401
        pytest.skip("xlrd is installed in this environment")
    except ImportError:
        with pytest.raises(RuntimeError, match="xlrd"):
            xl.import_timetable_bytes(b"fake-xls", "legacy.xls")


def test_fastapi_excel_routes(isolated_excel):
    from fastapi.testclient import TestClient
    from dashboard.server import DashboardServer

    xl, hub = isolated_excel
    assets = xl.ensure_import_folder_assets()
    raw = Path(assets["template"]).read_bytes()

    srv = DashboardServer()
    srv._tokens["tok-xl"] = time.time()
    client = TestClient(srv.app)
    hdr = {"Authorization": "Bearer tok-xl"}

    assert client.get("/api/school/timetable/files").status_code == 401
    dl = client.get("/api/school/timetable/template")
    assert dl.status_code == 200 and len(dl.content) > 2000

    up = client.post(
        "/api/school/timetable/import-excel",
        headers=hdr,
        json={"filename": "pilot_tt.xlsx", "content_b64": base64.b64encode(raw).decode("ascii")},
    )
    assert up.status_code == 200 and up.json()["ok"] is True
    assert up.json()["stats"]["slots_added"] > 0
    assert up.json()["stats"]["teachers_synced"] == 4
    assert up.json()["stats"]["sections_synced"] == 3
    assert len(hub.list_teachers()) == 4

    fl = client.get("/api/school/timetable/files", headers=hdr)
    assert fl.status_code == 200
    assert any(f["filename"] == "pilot_tt.xlsx" for f in fl.json()["files"])
