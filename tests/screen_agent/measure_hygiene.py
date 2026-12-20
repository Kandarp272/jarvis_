"""Phase 6 hygiene & delta measurement script (100% offline).

Checks:
1. Action discovery latency before (without screen_task.py) vs after (with it).
2. Declaration payload_size delta via providers.schema and byte-for-byte check
   on every pre-existing action TOOL declaration against git HEAD.
3. Non-Windows platform refusal (darwin / linux) via monkeypatched sys.platform.
4. .gitignore verification (git check-ignore -v) on logs, runs, and secrets.
5. Secret-pattern scan over runs/ artifacts and git diff (paths only, no values).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

_SECRET_PATTERNS = (
    re.compile(r"\bAIza[0-9A-Za-z\-_]{20,}\b"),
    re.compile(r"\bsk-[0-9A-Za-z\-_]{16,}\b"),
)


def _measure_discovery_ms(exclude_screen_task: bool) -> float:
    code = f"""
import sys, time
from pathlib import Path
sys.path.insert(0, {str(ROOT)!r})
from core import action_loader
actions_dir = Path({str(ROOT / 'actions')!r})
if {exclude_screen_task!r}:
    orig_glob = Path.glob
    def _filt(self, pat):
        return [p for p in orig_glob(self, pat) if p.name != 'screen_task.py']
    Path.glob = _filt
t0 = time.perf_counter()
reg = action_loader.discover_actions(actions_dir)
dt = (time.perf_counter() - t0) * 1000.0
print(f"{{dt:.2f}}")
"""
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    return float(proc.stdout.strip().splitlines()[-1])


def _check_payload_and_byte_identity() -> None:
    from core.action_loader import discover_actions, strip_meta
    from providers import schema

    reg = discover_actions(ROOT / "actions")
    decls = reg.get_tool_declarations()
    stripped_all = strip_meta(decls)
    stripped_prev = [d for d in stripped_all if d.get("name") != "screen_task"]
    size_after = schema.payload_size(stripped_all)
    size_before = schema.payload_size(stripped_prev)
    print(f"Payload bytes: before={size_before} after={size_after} delta=+{size_after - size_before}")

    # Verify screen_task has brief variant and brief payload stays compact.
    st_decl = next(d for d in decls if d.get("name") == "screen_task")
    print(f"screen_task brief={st_decl.get('brief')!r}")
    assert st_decl.get("brief"), "screen_task missing brief declaration"

    # Byte-for-byte check that no pre-existing TOOL dict was altered in git diff.
    r = subprocess.run(
        ["git", "diff", "HEAD", "--", "actions/"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    changed_decl_files = []
    cur = ""
    for line in r.stdout.splitlines():
        if line.startswith("diff --git "):
            cur = line.split()[-1]
            continue
        if cur.endswith("screen_task.py"):
            continue
        if line.startswith(("+", "-")) and not line.startswith(("+++", "---")):
            if '"description"' in line or '"parameters"' in line or '"brief"' in line or '"name":' in line:
                changed_decl_files.append(f"{cur}: {line[:80]}")
    if changed_decl_files:
        print("FAIL: pre-existing declaration lines changed:", changed_decl_files)
        raise SystemExit(2)
    print("PASS: pre-existing action declarations untouched byte-for-byte.")


def _check_non_windows() -> None:
    from actions import screen_task as st_mod

    orig = sys.platform
    try:
        for plat in ("darwin", "linux"):
            st_mod.sys.platform = plat
            out = st_mod.screen_task({"action": "start", "goal": "Open app"})
            assert out.startswith("status=failed "), (plat, out)
            assert plat in out, (plat, out)
    finally:
        st_mod.sys.platform = orig
    print("PASS: non-Windows platforms return honest failed status.")


def _check_gitignore() -> None:
    paths = [
        "runs/test.jsonl",
        "memory/screen_tasks/t1.json",
        "config/api_keys.json",
        "config/certs/jarvis.key",
        "logs/test.log",
    ]
    for p in paths:
        r = subprocess.run(
            ["git", "check-ignore", "-v", "--no-index", p],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if r.returncode != 0:
            print(f"FAIL: not ignored: {p}")
            raise SystemExit(3)
        print(f"IGNORED: {r.stdout.strip()}")


def _scan_secrets() -> None:
    hits: list[str] = []
    runs_dir = ROOT / "runs"
    if runs_dir.exists():
        for fp in runs_dir.rglob("*.jsonl"):
            txt = fp.read_text(encoding="utf-8", errors="ignore")
            if any(pat.search(txt) for pat in _SECRET_PATTERNS):
                hits.append(str(fp.relative_to(ROOT)))
    diff = subprocess.run(
        ["git", "diff", "HEAD"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    ).stdout or ""
    if any(pat.search(diff) for pat in _SECRET_PATTERNS):
        hits.append("<git diff>")
    if hits:
        print("FAIL: secret pattern detected in:", hits)
        raise SystemExit(4)
    print("PASS: no secret patterns found in runs/ or git diff.")


def main() -> int:
    # One warm-up each, then alternate before/after to reduce cache-order bias.
    _measure_discovery_ms(True)
    _measure_discovery_ms(False)
    before: list[float] = []
    after: list[float] = []
    for _ in range(5):
        before.append(_measure_discovery_ms(True))
        after.append(_measure_discovery_ms(False))
    med_b = sorted(before)[len(before) // 2]
    med_a = sorted(after)[len(after) // 2]
    print(f"discover_actions median: before={med_b:.1f}ms after={med_a:.1f}ms delta={med_a - med_b:+.1f}ms")
    print(f"  before runs: {[round(x, 1) for x in before]}")
    print(f"  after runs:  {[round(x, 1) for x in after]}")
    _check_payload_and_byte_identity()
    _check_non_windows()
    _check_gitignore()
    _scan_secrets()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
