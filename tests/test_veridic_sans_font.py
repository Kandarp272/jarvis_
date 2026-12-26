"""Verify Veridic Sans + Devanagari + Gujarati fonts are bundled and active everywhere except board handwriting."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtGui import QFontDatabase
from PyQt6.QtWidgets import QApplication

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_veridic_sans_assets_bundled():
    for name in (
        "VeridicSans-Regular.ttf", "VeridicSans-Medium.ttf", "VeridicSans-Bold.ttf",
        "VeridicSansDevanagari-Regular.ttf", "VeridicSansDevanagari-Medium.ttf", "VeridicSansDevanagari-Bold.ttf",
        "VeridicSansGujarati-Regular.ttf", "VeridicSansGujarati-Medium.ttf", "VeridicSansGujarati-Bold.ttf",
    ):
        p = REPO / "assets" / "fonts" / name
        assert p.is_file() and p.stat().st_size > 10_000, f"Missing {p}"
    for lic in ("OFL-Poppins.txt", "OFL-HindVadodara.txt"):
        assert (REPO / "assets" / "fonts" / lic).is_file()
    assert (REPO / "dashboard" / "static" / "veridic-sans.css").is_file()
    for name in (
        "VeridicSans-Regular.woff2", "VeridicSans-Medium.woff2", "VeridicSans-Bold.woff2",
        "VeridicSansDevanagari-Regular.ttf", "VeridicSansGujarati-Regular.ttf",
    ):
        p = REPO / "dashboard" / "static" / "fonts" / name
        assert p.is_file() and p.stat().st_size > 4_000, f"Missing {p}"


def test_veridic_sans_registered_and_default_in_qt(qapp):
    from gui.style import (
        DEVA_FONT, DISPLAY_CSS, DISPLAY_FAMILIES, GUJ_FONT, PRIMARY_FONT,
        ensure_app_fonts, px_font,
    )

    loaded = ensure_app_fonts(qapp)
    all_fams = set(loaded) | set(QFontDatabase.families())
    assert PRIMARY_FONT == "Veridic Sans"
    assert DEVA_FONT == "Veridic Sans Devanagari"
    assert GUJ_FONT == "Veridic Sans Gujarati"
    assert DISPLAY_FAMILIES[:3] == [PRIMARY_FONT, DEVA_FONT, GUJ_FONT]
    assert DISPLAY_CSS.startswith("'Veridic Sans', 'Veridic Sans Devanagari', 'Veridic Sans Gujarati'")
    for fam in (PRIMARY_FONT, DEVA_FONT, GUJ_FONT):
        assert fam in all_fams, f"{fam} not registered in Qt"
    assert qapp.font().families()[:3] == [PRIMARY_FONT, DEVA_FONT, GUJ_FONT]
    assert px_font(14).families()[:3] == [PRIMARY_FONT, DEVA_FONT, GUJ_FONT]


def test_indic_fonts_have_shaping_tables_and_no_latin_steal():
    from fontTools.ttLib import TTFont

    for fname, must_have_cp in (
        ("VeridicSansDevanagari-Regular.ttf", 0x0915),  # क
        ("VeridicSansDevanagari-Bold.ttf", 0x0915),
        ("VeridicSansGujarati-Regular.ttf", 0x0A95),    # ક
        ("VeridicSansGujarati-Bold.ttf", 0x0A95),
    ):
        f = TTFont(str(REPO / "assets" / "fonts" / fname))
        assert f["head"].unitsPerEm == 2080
        assert "GSUB" in f and "GPOS" in f, f"{fname} missing Indic shaping tables"
        cmap = f.getBestCmap()
        assert must_have_cp in cmap
        assert ord("A") not in cmap, f"{fname} should not override Veridic Sans Latin glyphs"


def test_blackboard_keeps_handwriting_on_canvas_and_veridic_sans_on_chrome(qapp):
    from gui.blackboard import SmartBlackboard, pick_handwriting_font
    from gui.style import ensure_app_fonts

    ensure_app_fonts(qapp)
    hw = pick_handwriting_font()
    assert hw and hw not in ("Veridic Sans", "Veridic Sans Devanagari", "Veridic Sans Gujarati")

    board = SmartBlackboard()
    assert board.canvas.hw_font not in ("Veridic Sans", "Veridic Sans Devanagari", "Veridic Sans Gujarati")
    assert board.title_in.font().families()[0] == "Veridic Sans"
    assert board._page_lbl.font().families()[0] == "Veridic Sans"
    assert board._zoom_btn.font().families()[0] == "Veridic Sans"
    assert board._timer_lbl.font().families()[0] == "Veridic Sans"
    assert board._input_sheet._title_lbl.font().families()[0] == "Veridic Sans"
    board.close()


def test_dashboard_html_and_spec_reference_veridic_sans():
    spec = (REPO / "Veridic.spec").read_text(encoding="utf-8")
    assert "assets" in spec and "fonts" in spec
    for name in ("app.html", "login.html", "backstage.html"):
        html = (REPO / "dashboard" / "static" / name).read_text(encoding="utf-8")
        assert "/veridic-sans.css" in html, f"{name} missing /veridic-sans.css link"
        assert "Veridic Sans Devanagari" in html, f"{name} missing Devanagari family"
        assert "Veridic Sans Gujarati" in html, f"{name} missing Gujarati family"


def test_dashboard_server_serves_fonts_and_rejects_traversal():
    from fastapi.testclient import TestClient
    from dashboard.server import DashboardServer

    srv = DashboardServer()
    client = TestClient(srv.app)
    r_css = client.get("/veridic-sans.css")
    assert r_css.status_code == 200
    assert "Veridic Sans Devanagari" in r_css.text
    assert "Veridic Sans Gujarati" in r_css.text
    for path, mime in (
        ("/fonts/VeridicSans-Regular.woff2", "font/woff2"),
        ("/fonts/VeridicSansDevanagari-Regular.ttf", "font/ttf"),
        ("/fonts/VeridicSansGujarati-Bold.ttf", "font/ttf"),
    ):
        r = client.get(path)
        assert r.status_code == 200, path
        assert mime in r.headers.get("content-type", "")
        assert len(r.content) > 4_000
    assert client.get("/fonts/evil.woff2").status_code == 404
    assert client.get("/fonts/..%2Fapp.html").status_code == 404
