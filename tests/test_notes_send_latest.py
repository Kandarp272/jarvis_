"""Verify `notes_generator` sends the most recently made notes PDF without regenerating."""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))


def test_send_latest_notes_pdf_picks_newest_without_regenerating(tmp_path):
    from plugins import notes_generator as ng

    older = tmp_path / "quadratic_equations_notes.pdf"
    newer = tmp_path / "ohm_s_law_notes.pdf"
    older.write_bytes(b"%PDF-1.4 older")
    newer.write_bytes(b"%PDF-1.4 newer")
    now = time.time()
    os.utime(older, (now - 120, now - 120))
    os.utime(newer, (now, now))

    sent: list[tuple[Path, str, str]] = []

    def fake_send(pdf_path, caption, chat_id=""):
        sent.append((Path(pdf_path), caption, chat_id))
        return True, "ok"

    with patch.object(ng, "NOTES_DIR", tmp_path), \
         patch.object(ng, "_send_telegram_document", side_effect=fake_send), \
         patch.object(ng, "generate_notes_pdf", side_effect=AssertionError("Must not regenerate!")):
        out1 = ng.run({"action": "send_latest"})
        out2 = ng.run({"action": "share_telegram"})

    assert len(sent) == 2
    assert sent[0][0] == newer and sent[1][0] == newer
    assert "ohm_s_law_notes.pdf" in out1
    assert "ohm_s_law_notes.pdf" in out2


def test_manifest_and_empty_dir_and_failure_honesty(tmp_path):
    from plugins import notes_generator as ng

    # Empty dir fails honestly
    with patch.object(ng, "NOTES_DIR", tmp_path):
        ok, msg, p = ng.send_latest_notes_pdf()
        assert ok is False and p is None and "No notes PDF" in msg

    # Manifest title is preserved cleanly
    f = tmp_path / "trigo_notes.pdf"
    f.write_bytes(b"%PDF-1.4 trigo")
    ng._record_latest_notes(f, "Trigonometry Master Sheet", "Trigonometry", notes_dir=tmp_path)
    p, title = ng.find_latest_notes_pdf(tmp_path)
    assert p == f and title == "Trigonometry Master Sheet"

    # Failed Telegram send reported honestly
    with patch.object(ng, "NOTES_DIR", tmp_path), \
         patch.object(ng, "_send_telegram_document", return_value=(False, "chat not configured")):
        out = ng.run({"action": "send_latest"})
        assert "failed" in out.lower() and "chat not configured" in out


def test_workspace_latest_pdf_and_prompt_routing():
    from plugins import notes_generator as ng

    p, title = ng.find_latest_notes_pdf()
    assert p is not None and p.name == "ohm_s_law_proof_and_experiment_notes.pdf"
    assert "Ohm" in title

    prompt = (REPO / "core" / "prompt.txt").read_text(encoding="utf-8")
    assert 'action="send_latest"' in prompt
    assert "topic" not in ng.PLUGIN["parameters"].get("required", [])
