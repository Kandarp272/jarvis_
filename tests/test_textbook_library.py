"""Tests for the Markdown-first Syllabus & Textbook Library (PDF/MD/TXT -> .md -> SQLite sync)."""
from __future__ import annotations

import base64
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))


@pytest.fixture
def isolated_lib(tmp_path):
    from core import school_hub, textbook_library
    school_hub.set_db_path(tmp_path / "school_hub.db")
    textbook_library.set_library_root(tmp_path / "library")
    yield textbook_library, school_hub
    textbook_library.set_library_root(None)
    school_hub.set_db_path(None)


def _make_sample_pdf_bytes(blank_last_page: bool = False) -> bytes:
    import pymupdf
    doc = pymupdf.open()
    for pno in range(1, 4):
        page = doc.new_page()
        page.insert_text((72, 36), "NCERT Class 10 Mathematics", fontsize=9)
        if pno == 1:
            page.insert_text((72, 90), "Chapter 4: Quadratic Equations", fontsize=20)
            page.insert_text((72, 130), "4.1 Standard Form", fontsize=14)
            page.insert_text((72, 155), "A quadratic equation has the form ax^2 + bx + c = 0 where a != 0.", fontsize=11)
        elif pno == 2:
            page.insert_text((72, 90), "4.2 Discriminant & Quadratic Formula", fontsize=14)
            page.insert_text((72, 118), "Discriminant D = b^2 - 4ac determines the nature of roots.", fontsize=11)
            page.insert_text((72, 140), "Formula: x = (-b +/- sqrt(b^2 - 4ac)) / (2a).", fontsize=11)
        else:
            if not blank_last_page:
                page.insert_text((72, 90), "4.3 Nature of Roots", fontsize=14)
                page.insert_text((72, 118), "If D > 0 two distinct real roots; if D = 0 equal roots; if D < 0 no real roots.", fontsize=11)
    data = doc.tobytes()
    doc.close()
    return data


def test_pdf_extraction_detects_headings_strips_header_and_warns(isolated_lib):
    lib, _ = isolated_lib
    pdf = _make_sample_pdf_bytes(blank_last_page=False)
    res = lib.extract_document_to_markdown(
        "ch04_quadratic_equations.pdf", pdf,
        board="NCERT", grade="Grade 10", subject="Maths",
    )
    assert res["ok"] is True
    assert res["page_count"] == 3
    md = res["markdown"]
    assert "# Chapter 4: Quadratic Equations" in md
    assert "## 4.1 Standard Form" in md
    assert "## 4.2 Discriminant & Quadratic Formula" in md
    assert "## 4.3 Nature of Roots" in md
    # Running header repeated across all 3 pages should be stripped
    assert "NCERT Class 10 Mathematics" not in md
    assert any("verify math" in w.lower() for w in res["warnings"])
    assert len(res["topics"]) == 3


def test_save_sync_syllabus_search_and_context_grounding(isolated_lib):
    lib, hub = isolated_lib
    pdf = _make_sample_pdf_bytes(blank_last_page=False)
    draft = lib.extract_document_to_markdown(
        "ch04_quadratic_equations.pdf", pdf,
        board="NCERT", grade="Grade 10", subject="Maths",
    )
    saved = lib.save_markdown_doc(
        draft["markdown"],
        board="NCERT", grade="Grade 10", subject="Maths",
        chapter=draft["chapter"], chapter_no=4, source_file="ch04_quadratic_equations.pdf",
        sync_syllabus=True,
    )
    assert saved["synced_topics"] == 3
    assert saved["rel_path"].endswith(".md")

    # School Hub auto-advances directly from synced Markdown headings!
    nxt = hub.suggest_next_topic("10-A", "Maths", current_topic="4.1 Standard Form", status="done")
    assert nxt == "4.2 Discriminant & Quadratic Formula"

    # Focused section context returns only discriminant snippet
    ctx = lib.get_teaching_context("discriminant", grade="Grade 10", subject="Maths", max_chars=700)
    assert "b^2 - 4ac" in ctx
    assert len(ctx) <= 700

    # Path traversal blocked
    with pytest.raises(ValueError):
        lib.read_chapter("../../config/api_keys.json")


def test_syllabus_md_overrides_chapter_headings_on_sync(isolated_lib):
    lib, hub = isolated_lib
    lib.save_markdown_doc(
        "# Ch 4\n## Raw Heading A\nBody A\n## Raw Heading B\nBody B",
        board="NCERT", grade="Grade 10", subject="Maths", chapter_no=4, sync_syllabus=True,
    )
    lib.save_markdown_doc(
        "# Grade 10 Maths Official Syllabus\n## Standard Form\n- Coefficients a, b, c\n## Nature of Roots\n- D > 0, D = 0, D < 0",
        board="NCERT", grade="Grade 10", subject="Maths", doc_type="syllabus", sync_syllabus=True,
    )
    topics = hub.list_syllabus(grade="Grade 10", subject="Maths")
    titles = [t["topic_title"] for t in topics]
    assert titles[:2] == ["Standard Form", "Nature of Roots"]


def test_fastapi_library_endpoints_and_multipart_pdf(isolated_lib):
    from fastapi.testclient import TestClient
    from dashboard.server import DashboardServer

    srv = DashboardServer()
    srv._tokens["tok-lib"] = time.time()
    client = TestClient(srv.app)
    hdr = {"Authorization": "Bearer tok-lib"}

    assert client.get("/api/library/list").status_code == 401

    pdf = _make_sample_pdf_bytes()
    r_ext = client.post(
        "/api/library/extract",
        headers=hdr,
        json={
            "filename": "ch04_quadratics.pdf",
            "content_b64": base64.b64encode(pdf).decode("ascii"),
            "board": "NCERT", "grade": "Grade 10", "subject": "Maths",
        },
    )
    assert r_ext.status_code == 200 and r_ext.json()["ok"] is True

    r_save = client.post(
        "/api/library/save",
        headers=hdr,
        json={
            "markdown": r_ext.json()["markdown"],
            "board": "NCERT", "grade": "Grade 10", "subject": "Maths",
            "chapter": r_ext.json()["chapter"], "chapter_no": 4,
            "sync_syllabus": True,
        },
    )
    assert r_save.status_code == 200 and r_save.json()["doc"]["synced_topics"] == 3
    rel = r_save.json()["doc"]["rel_path"]

    r_search = client.get("/api/library/search?q=discriminant&grade=Grade%2010&subject=Maths", headers=hdr)
    assert r_search.status_code == 200 and len(r_search.json()["hits"]) >= 1

    r_bad = client.get("/api/library/chapter?path=../secret.md", headers=hdr)
    assert r_bad.status_code == 400

    r_del = client.delete(f"/api/library/chapter?path={rel}", headers=hdr)
    assert r_del.status_code == 200 and r_del.json()["ok"] is True
