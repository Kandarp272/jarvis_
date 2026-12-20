"""Unit tests for BudgetState, RepeatGuard, and honest status mapping."""
from __future__ import annotations

from core.screen_agent.gate import (
    BudgetState,
    RepeatGuard,
    map_outcome,
)
from core.screen_agent.grammar import ClickCmd, TypeCmd


def test_budget_step_cap_and_time_cap():
    now = [100.0]
    b = BudgetState(max_steps=3, max_seconds=10.0, clock=lambda: now[0])
    assert not b.exhausted()
    assert b.remaining_steps() == 3

    b.record_step()
    b.record_step()
    assert not b.exhausted()
    assert b.remaining_steps() == 1

    b.record_step()
    assert b.exhausted()
    assert "step" in b.reason().lower()

    b2 = BudgetState(max_steps=10, max_seconds=5.0, clock=lambda: now[0])
    now[0] += 5.1
    assert b2.exhausted()
    assert "time" in b2.reason().lower()


def test_repeat_guard_blocks_loops_and_redacts_secrets():
    rg = RepeatGuard(max_repeats=2)
    cmd = ClickCmd(eid=2)
    assert rg.check_and_record(cmd, "digestA") is None
    assert rg.check_and_record(cmd, "digestA") is None
    blocked = rg.check_and_record(cmd, "digestA")
    assert blocked is not None
    assert "repeat" in blocked.lower()

    # Different digest resets streak
    assert rg.check_and_record(cmd, "digestB") is None

    # Secret text never appears in guard signature
    pw_cmd = TypeCmd(eid=5, text="TOP_SECRET_123")
    rg.check_and_record(pw_cmd, "d1", redact_text=True)
    assert "TOP_SECRET_123" not in repr(rg.history)


def test_map_outcome_enforces_honest_done():
    # done without verified=True MUST downgrade to unverified
    raw_downgraded = map_outcome("done", "screen_task", "Clicked Search", verified=False)
    assert raw_downgraded.startswith("status=unverified ")
    assert "verified=false" in raw_downgraded

    raw_done = map_outcome("done", "screen_task", "Readback matched", verified=True)
    assert raw_done.startswith("status=done ")
    assert "verified=true" in raw_done

    for st in ("failed", "ask", "started", "unverified"):
        raw = map_outcome(st, "screen_task", "note")
        assert raw.startswith(f"status={st} ")
