"""Tests for Veridic 1.0 Tier 1 features:
1. Speech-locked laser choreography (SpeechLaserMatcher + speech_locked queue)
2. Backstage Glass private teacher companion (routes, auth, HTML)
3. Live interactive Parabola & Concave Mirror simulations + Pin to Page
4. Ambient Visual Stage Partner (chatter filter + AST/polynomial error hold)
5. Optional Day-1 startup intro config toggle & syntax/hex hygiene
"""
from __future__ import annotations

import asyncio
import os
import py_compile
import re
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from actions import live_teacher
from core import action_loader, ambient_stage, board_simulations as bsim, live_teacher as lt_core
from gui.blackboard import SmartBlackboard
from memory import config_manager

_app = QApplication.instance() or QApplication([])
_REPO = Path(__file__).resolve().parents[1]


def test_speech_locked_laser_matcher_and_chunk_boundaries():
    m = lt_core.SpeechLaserMatcher()
    plan = lt_core.plan_lesson("Quadratic Equations", grade="Grade 10")
    sec1 = plan["sections"][0]
    m.arm(sec1["laser_cues"])

    # Spoken phrasing split across streaming chunks must trigger exact cue once
    assert m.feed_chunk("Now look at the") is None
    c1 = m.feed_chunk("a x squared")
    assert c1 is not None and c1["target"] == "ax^2"
    # Never double-fire the same cue
    assert m.feed_chunk("a x squared again") is None

    c2 = m.feed_chunk("and the constant c term")
    assert c2 is not None and "c is the constant" in c2["target"]

    # Discriminant phrasing on Page 3
    m.arm(plan["sections"][2]["laser_cues"])
    cd = m.feed_chunk("this part is the discriminant")
    assert cd is not None and "D = b^2 - 4ac" in cd["target"]
    c_zero = m.feed_chunk("when d equals zero")
    assert c_zero is not None and c_zero["target"] == "D = 0"
    m.disarm()
    assert m.feed_chunk("standard form") is None


def test_speech_locked_board_queue_holds_on_anchor_instead_of_cycling():
    board = SmartBlackboard()
    board.resize(1280, 720)
    board.show()
    _app.processEvents()
    cues = lt_core.plan_lesson("Quadratic Equations", grade="Grade 10")["sections"][0]["laser_cues"]
    board.add_ai_note(lt_core.plan_lesson("Quadratic Equations", grade="Grade 10")["sections"][0]["notes"], animate=True)
    n = board.canvas.run_laser_cues(cues, wait_for_writing=True, speech_locked=True)
    assert n == len(cues)
    board.canvas.finish_handwriting()
    _app.processEvents()
    assert board.canvas._ai_laser_active is True
    # Only the anchor cue runs — remaining cues are NOT blindly timer-queued!
    assert len(board.canvas._ai_laser_queue) == 0
    board.close()
    board.deleteLater()


def test_ambient_stage_filters_chatter_and_holds_deliberate_mistakes():
    amb = ambient_stage.AmbientStageEngine()
    # Off by default -> ignores everything
    assert amb.process_utterance("Write this down: V = I * R")["decision"] == "ignore"

    amb.set_enabled(True)
    # 1) Discipline / classroom chatter ignored
    for chatter in (
        "Ramesh, put your phone away right now.",
        "Sit down everyone, keep quiet please.",
        "Who is talking in the back row?",
    ):
        assert amb.process_utterance(chatter)["decision"] == "ignore"

    # 2) Deliberate arithmetic mistake strictly held back (never auto-spoiled!)
    h1 = amb.process_utterance("2 + 2 = 5")
    assert h1["decision"] == "hold"
    assert "2 + 2 = 5" in h1["item"]["reason"]

    # 3) Deliberate wrong quadratic factorisation held back!
    h2 = amb.process_utterance("x^2 + 5x + 6 = (x+2)(x+4)")
    assert h2["decision"] == "hold"
    assert "mistake" in h2["item"]["reason"].lower()

    # 4) Explicit trap phrasing held back!
    h3 = amb.process_utterance("Suppose I write x^2 + 5x + 6 = (x+2)(x+3), does this look right?")
    assert h3["decision"] == "hold"

    # 5) Verified explicit dictation auto-commits cleanly!
    a1 = amb.process_utterance("Write this down: ax^2 + bx + c = 0")
    assert a1["decision"] == "auto_write"
    assert a1["text"] == "ax^2 + bx + c = 0"

    # 6) Valid factorisation is NOT falsely flagged as a mistake
    ok_claim, _ = ambient_stage.check_math_claim("x^2 + 5x + 6 = (x+2)(x+3)")
    assert ok_claim is False

    # 7) Pending queue approve / dismiss
    pending = amb.list_pending()
    assert len(pending) == 3
    got = amb.approve(pending[0]["id"])
    assert got is not None and got["text"] == "2 + 2 = 5"
    assert amb.dismiss(pending[1]["id"]) is True
    assert len(amb.list_pending()) == 1


def test_parabola_and_concave_mirror_simulations_math_accuracy():
    # Two distinct real roots: x^2 - 5x + 6 -> roots 2, 3; vertex (2.5, -0.25); D = 1
    p1 = bsim.parabola_state(a=1.0, b=-5.0, c=6.0)
    assert p1["discriminant"] == 1.0
    assert p1["roots"] == [2.0, 3.0]
    assert p1["vertex"] == [2.5, -0.25]
    assert "2 distinct" in p1["nature"]

    # Equal roots: x^2 - 4x + 4 -> D = 0, root 2
    p2 = bsim.parabola_state(a=1.0, b=-4.0, c=4.0)
    assert p2["discriminant"] == 0.0
    assert p2["roots"] == [2.0]

    # No real roots: x^2 + 1 -> D = -4
    p3 = bsim.parabola_state(a=1.0, b=0.0, c=1.0)
    assert p3["discriminant"] == -4.0
    assert p3["roots"] == []

    # Linear edge case: a = 0
    p4 = bsim.parabola_state(a=0.0, b=2.0, c=-4.0)
    assert p4["discriminant"] is None
    assert p4["roots"] == [2.0]

    # Concave mirror: beyond C (u=40, f=15) -> real, inverted, diminished (-24 cm)
    m1 = bsim.concave_mirror_state(u_cm=40.0, f_cm=15.0)
    assert m1["v_cm"] == -24.0
    assert "Real" in m1["nature"] and "Diminished" in m1["nature"]

    # At C (u=30, f=15) -> v=-30, same size
    m2 = bsim.concave_mirror_state(u_cm=30.0, f_cm=15.0)
    assert m2["v_cm"] == -30.0 and "Same size" in m2["nature"]

    # At F (u=15, f=15) -> image at infinity
    m3 = bsim.concave_mirror_state(u_cm=15.0, f_cm=15.0)
    assert m3["v_cm"] is None and "infinity" in m3["nature"].lower()

    # Inside F (u=10, f=15) -> virtual, erect, magnified (+30 cm)
    m4 = bsim.concave_mirror_state(u_cm=10.0, f_cm=15.0)
    assert m4["v_cm"] == 30.0 and "Virtual" in m4["nature"] and "Erect" in m4["nature"]


def test_interactive_lab_ui_sliders_and_pin_to_page():
    board = SmartBlackboard()
    board.resize(1280, 720)
    board.show()
    _app.processEvents()

    assert board.open_lab("parabola", {"a": 1.0, "b": -4.0, "c": 4.0}) is True
    assert board._sim_bar.isVisible() is True
    assert board.canvas._sim_spec is not None
    assert "D = 0" in board._sim_readout_lbl.text()

    # Updating slider morphs simulation live
    assert board.set_lab_params({"a": -1.0, "b": 0.0, "c": 4.0}) is True
    assert "D = 16" in board._sim_readout_lbl.text()
    board.repaint()
    _app.processEvents()

    # Pin to page commits permanent geometry & hides lab bar
    assert board.pin_active_lab() is True
    assert board._sim_bar.isVisible() is False
    assert board.canvas._sim_spec is None
    assert len(board.canvas.page["shapes"]) > 5
    assert len(board.canvas.page["strokes"]) >= 1

    # Concave Mirror Lab works cleanly too
    assert board.open_lab("concave_mirror", {"u": 10.0, "f": 15.0}) is True
    assert "Virtual" in board._sim_readout_lbl.text()
    board.close_lab()
    assert board._sim_bar.isVisible() is False
    board.close()
    board.deleteLater()


def test_backstage_glass_html_and_server_routes():
    html_path = _REPO / "dashboard" / "static" / "backstage.html"
    assert html_path.is_file()
    html = html_path.read_text(encoding="utf-8")
    assert "Backstage Glass" in html
    assert "jarvis_token" in html
    # Zero external CDN links so it works completely offline on classroom LAN
    assert "https://" not in html and "http://" not in html

    from dashboard.server import DashboardServer
    srv = DashboardServer()
    srv.set_backstage_callbacks(
        state_cb=lambda: {"lesson": {"state": "explaining", "topic": "Quadratic Equations"}, "ambient": {"enabled": True, "pending": []}, "cues": []},
        action_cb=lambda body: f"ok:{body.get('action')}",
    )
    route_paths = {getattr(r, "path", "") for r in srv.app.routes}
    assert "/backstage" in route_paths
    assert "/api/backstage/state" in route_paths
    assert "/api/backstage/action" in route_paths

    # Exercise auth + state + action directly via ASGI without extra testclient deps
    async def _call_asgi(method: str, path: str, headers: list, body: bytes = b""):
        status = 0
        chunks = []
        sent = False

        async def receive():
            nonlocal sent
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}

        async def send(msg):
            nonlocal status
            if msg["type"] == "http.response.start":
                status = msg["status"]
            elif msg["type"] == "http.response.body":
                chunks.append(msg.get("body", b""))

        scope = {
            "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
            "method": method, "path": path, "raw_path": path.encode(), "query_string": b"",
            "headers": headers, "client": ("127.0.0.1", 12345), "server": ("127.0.0.1", 8000),
            "scheme": "http",
        }
        await srv.app(scope, receive, send)
        return status, b"".join(chunks).decode("utf-8")

    # 1) HTML page served cleanly
    st, txt = asyncio.run(_call_asgi("GET", "/backstage", []))
    assert st == 200 and "Backstage Glass" in txt

    # 2) Unauthorized API calls rejected
    st, _ = asyncio.run(_call_asgi("GET", "/api/backstage/state", []))
    assert st == 401

    # 3) Valid token gets state & runs action
    tok = "test-teacher-tok"
    srv._tokens[tok] = __import__("time").time()
    auth_hdr = [(b"authorization", f"Bearer {tok}".encode())]
    st, body = asyncio.run(_call_asgi("GET", "/api/backstage/state", auth_hdr))
    assert st == 200 and "Quadratic Equations" in body

    st, body = asyncio.run(_call_asgi(
        "POST", "/api/backstage/action",
        auth_hdr + [(b"content-type", b"application/json")],
        b'{"action":"pause"}',
    ))
    assert st == 200 and "ok:pause" in body


def test_startup_intro_config_and_hygiene():
    with patch.object(config_manager, "load_api_keys", return_value={}):
        assert config_manager.get_classroom_intro_on_start() is False
    with patch.object(config_manager, "load_api_keys", return_value={"classroom_intro_on_start": True}):
        assert config_manager.get_classroom_intro_on_start() is True

    reg = action_loader.discover_actions(_REPO / "actions")
    names = {d["name"] for d in reg.get_tool_declarations()}
    assert "live_teacher" in names and "board_lessons" in names
    props = live_teacher.TOOL["parameters"]["properties"]["action"]["enum"]
    for act in ("open_lab", "close_lab", "ambient_on", "ambient_off", "approve_pending", "dismiss_pending"):
        assert act in props

    # Syntax compile main.py & server.py
    py_compile.compile(str(_REPO / "main.py"), doraise=True)
    py_compile.compile(str(_REPO / "dashboard" / "server.py"), doraise=True)

    # Zero hex literals across all pure/Qt board & teaching modules
    for rel in (
        "gui/blackboard.py",
        "core/board_simulations.py",
        "core/ambient_stage.py",
        "core/live_teacher.py",
    ):
        txt = (_REPO / rel).read_text(encoding="utf-8")
        assert not re.findall(r"#[0-9a-fA-F]{6}\b", txt), rel
