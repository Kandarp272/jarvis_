"""Offline tests for .gitignore: secrets and runtime output must be ignored.

Run:  python -m unittest tests.test_gitignore -v
Requires git on PATH (skips, does not fail, when git is unavailable).
"""
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

EXPECTED_IGNORED = [
    "config/api_keys.json",
    "config/api_keys.json.tmp",
    "config/api_keys.json.broken-123456",
    "config/certs/jarvis.key",
    "config/whatsapp_web/session.json",
    "memory/token_abc.json",
    "memory/token.json",
    "google/client_secret_1.json",
    "credentials.json",
    ".env",
    "memory/long_term.json",
    "memory/routines.json",
    "memory/routines.json.tmp",
    "memory/tasks/t0101.json",
    "reports/report.md",
    "uploads/x.txt",
    "providers/voices/voice.onnx",
    ".superpowers/sdd/plan/progress.md",
    "memory/attendance/gallery.enc",
    "memory/attendance/sessions.json",
    "memory/attendance/decisions.jsonl",
]


@unittest.skipUnless(shutil.which("git"), "git not on PATH")
class TestGitignore(unittest.TestCase):
    def test_secret_and_runtime_paths_are_ignored(self):
        not_ignored = []
        for path in EXPECTED_IGNORED:
            r = subprocess.run(
                ["git", "check-ignore", "-q", "--no-index", path],
                cwd=str(ROOT), capture_output=True, text=True,
            )
            if r.returncode != 0:
                not_ignored.append(path)
        self.assertEqual(
            not_ignored, [],
            "paths that must be git-ignored but are not: " + ", ".join(not_ignored),
        )

    def test_no_inline_comments_on_pattern_lines(self):
        # Git has no inline comments: "pattern  # comment" is part of the
        # pattern and matches nothing. Comments must be on their own lines.
        bad = []
        for lineno, line in enumerate(
            (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines(), 1
        ):
            stripped = line.strip()
            if stripped and not stripped.startswith("#") and "#" in line:
                bad.append(f"{lineno}: {line}")
        self.assertEqual(bad, [], "inline comments on pattern lines: " + "; ".join(bad))


if __name__ == "__main__":
    unittest.main()
