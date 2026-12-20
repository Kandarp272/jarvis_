"""Screen-agent loop runner, JSONL timing logger, confirm bridge, and task manager.

Runs observe -> plan (1 step) -> gate -> confirm -> act -> verify -> log on a
worker thread so live voice turns never block on main._STALL_LIMIT. Never
auto-resumes desktop actions across process restarts.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
import re
import sys
import threading
import time
import uuid
from typing import Callable, Optional

from core import outcome
from core.paths import data
from core.screen_agent.execute import (
    EscTwiceWatcher,
    ExecResult,
    UserInputWatcher,
    execute_command,
    release_held_keys,
)
from core.screen_agent.gate import (
    BudgetState,
    GateContext,
    GateDecision,
    RepeatGuard,
    classify,
    map_outcome,
)
from core.screen_agent.grammar import (
    AskCmd,
    DoneCmd,
    FailCmd,
    GrammarError,
    OpenCmd,
    TypeCmd,
    format_command,
    parse_command,
)
from core.screen_agent.observe import Observation, observe_target
from core.screen_agent.planner import GeminiPlanner, PlannerProtocol

RUNS_DIR_NAME = "runs"
CHECKPOINT_SUBDIR = ("memory", "screen_tasks")
MAX_REFUSALS = 2
MAX_PARSE_ERRORS = 2


@dataclass
class StepRecord:
    step: int
    observe_ms: float
    plan_ms: float
    gate_ms: float
    act_ms: float
    verify_ms: float
    step_ms: float
    command: str
    verdict: str
    category: str
    status: str
    strategy: str = ""
    detail: str = ""
    confirmed: Optional[bool] = None
    retried: bool = False
    undo_registered: bool = False
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        return {
            "step": self.step,
            "timestamp": round(self.timestamp, 3),
            "observe_ms": round(self.observe_ms, 2),
            "plan_ms": round(self.plan_ms, 2),
            "gate_ms": round(self.gate_ms, 2),
            "act_ms": round(self.act_ms, 2),
            "verify_ms": round(self.verify_ms, 2),
            "step_ms": round(self.step_ms, 2),
            "command": self.command,
            "verdict": self.verdict,
            "category": self.category,
            "status": self.status,
            "strategy": self.strategy,
            "detail": self.detail,
            "confirmed": self.confirmed,
            "retried": self.retried,
            "undo_registered": self.undo_registered,
        }


@dataclass
class TaskResult:
    task_id: str
    status: str  # "done" | "unverified" | "failed" | "ask" | "cancelled"
    summary: str
    verified: bool
    outcome_text: str
    steps_taken: int
    verified_actions: int
    gated_confirmed: int
    gated_denied: int
    refusals: int
    first_action_ms: Optional[float]
    log_path: str
    records: list[StepRecord] = field(default_factory=list)


def _collect_secret_values() -> list[str]:
    """Read configured secret strings lazily purely for log scrubbing."""
    secrets: list[str] = []
    try:
        from memory.config_manager import load_api_keys

        cfg = load_api_keys()
        if not isinstance(cfg, dict):
            return []

        def _walk(obj) -> None:
            if isinstance(obj, dict):
                for k, v in obj.items():
                    kl = str(k).lower()
                    if isinstance(v, str) and len(v) >= 8 and any(
                        tok in kl for tok in ("key", "token", "secret", "password", "auth")
                    ):
                        secrets.append(v)
                    else:
                        _walk(v)
            elif isinstance(obj, list):
                for item in obj:
                    _walk(item)

        _walk(cfg)
    except Exception:
        return []
    return secrets


def scrub_text(text: str, secrets: list[str]) -> str:
    if not text:
        return ""
    out = str(text)
    for sec in secrets:
        if sec and sec in out:
            out = out.replace(sec, "[REDACTED_KEY]")
    # Scrub common API key shapes if accidentally echoed in errors.
    out = re.sub(r"\bAIza[0-9A-Za-z\-_]{20,}\b", "[REDACTED_KEY]", out)
    out = re.sub(r"\bsk-[0-9A-Za-z\-_]{16,}\b", "[REDACTED_KEY]", out)
    return out


class ScreenTaskLogger:
    """Appends redacted per-step JSONL timing records under ``runs/``."""

    def __init__(self, task_id: str, log_dir: Optional[Path] = None) -> None:
        self.task_id = task_id
        base = Path(log_dir) if log_dir is not None else data(RUNS_DIR_NAME)
        self.dir = base
        self.path = base / f"{task_id}.jsonl"
        self._secrets = _collect_secret_values()

    def write(self, payload: dict) -> None:
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            safe_line = scrub_text(json.dumps(payload, ensure_ascii=False), self._secrets)
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(safe_line + "\n")
        except Exception:
            pass


def _write_checkpoint(task_dict: dict, checkpoint_dir: Optional[Path] = None) -> None:
    try:
        base = Path(checkpoint_dir) if checkpoint_dir is not None else data(*CHECKPOINT_SUBDIR)
        base.mkdir(parents=True, exist_ok=True)
        path = base / f"{task_dict['id']}.json"
        tmp = path.with_suffix(".json.tmp")
        secrets = _collect_secret_values()
        raw = scrub_text(json.dumps(task_dict, ensure_ascii=False, indent=2), secrets)
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(raw)
        tmp.replace(path)
    except Exception:
        pass


def request_human_confirm(
    decision: GateDecision,
    cmd_display: str,
    stop_event: threading.Event,
    *,
    player=None,
    timeout_s: Optional[float] = None,
) -> bool:
    """Request interface-issued confirmation via ``core.confirm``. No answer = False."""
    try:
        from core import confirm
    except Exception:
        return False

    wait_timeout = float(timeout_s if timeout_s is not None else confirm.TIMEOUT_SECONDS)
    done = threading.Event()
    result = {"accepted": False}

    def _on_accept() -> str:
        result["accepted"] = True
        done.set()
        return "Confirmed."

    def _on_cancel() -> None:
        result["accepted"] = False
        done.set()

    title = f"Screen step: {decision.category.replace('_', ' ')}"
    detail = f"{cmd_display}\n\n{decision.reason}"
    try:
        resp = confirm.request(
            key="screen_task",
            title=title,
            detail=detail,
            run=_on_accept,
            on_cancel=_on_cancel,
        )
    except Exception:
        return False

    if not str(resp).startswith("[CONFIRMATION_PENDING]"):
        return False

    if player is not None:
        say = getattr(player, "request_say", None)
        if callable(say):
            try:
                say(f"Please confirm on screen before I perform: {decision.category.replace('_', ' ')}.")
            except Exception:
                pass
        log = getattr(player, "write_log", None)
        if callable(log):
            try:
                log(f"SYS: Waiting for confirmation — {title}")
            except Exception:
                pass

    deadline = time.monotonic() + max(0.2, wait_timeout)
    while not done.is_set():
        if stop_event.is_set():
            try:
                confirm.withdraw("screen_task")
            except Exception:
                pass
            return False
        if time.monotonic() >= deadline:
            try:
                confirm.withdraw("screen_task")
            except Exception:
                pass
            return False
        done.wait(0.1)
    return bool(result["accepted"])


def _announce(player, status: str, message: str) -> None:
    if player is None:
        return
    try:
        log = getattr(player, "write_log", None)
        if callable(log):
            log(f"SYS: screen_task [{status}] — {message}")
    except Exception:
        pass
    try:
        say = getattr(player, "request_say", None)
        if callable(say):
            say(message)
    except Exception:
        pass


def _default_is_locked() -> bool:
    try:
        from core import inputlock

        return bool(inputlock.held())
    except Exception:
        return False


def _default_own_identity() -> tuple[frozenset[int], frozenset[str]]:
    try:
        from core import appidentity

        return frozenset(appidentity.own_pids()), frozenset(appidentity.self_exes())
    except Exception:
        return frozenset(), frozenset()


def _safe_settings() -> dict:
    try:
        from memory.config_manager import get_screen_agent_settings

        return get_screen_agent_settings()
    except Exception:
        return {
            "drive_mode": False,
            "whole_screen_capture": False,
            "max_steps": 20,
            "max_minutes": 3.0,
        }


class ScreenTaskManager:
    """Thread-safe registry for active and recent screen tasks."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._tasks: dict[str, dict] = {}
        self._stops: dict[str, threading.Event] = {}
        self._order: list[str] = []

    def _new_record(self, task_id: str, goal: str, max_steps: int, max_minutes: float) -> dict:
        return {
            "id": task_id,
            "kind": "screen_task",
            "title": (goal or "Screen task").strip()[:80],
            "goal": (goal or "").strip(),
            "status": "running",
            "stop_supported": True,
            "created_at": time.time(),
            "used": {"seconds": 0.0, "steps": 0},
            "budget": {"minutes": max(0.5, float(max_minutes)), "steps": int(max_steps)},
            "events": [{"kind": "state", "text": "Starting screen agent"}],
            "result": "",
            "error": "",
        }

    def _record_event(self, task_id: str, kind: str, text: str, *, elapsed_s: float = 0.0, steps: int = 0) -> None:
        with self._lock:
            rec = self._tasks.get(task_id)
            if rec is None:
                return
            rec["used"]["seconds"] = round(elapsed_s, 1)
            rec["used"]["steps"] = steps
            rec["events"].append({"kind": kind, "text": text[:200], "ts": time.time()})
            if len(rec["events"]) > 40:
                rec["events"] = rec["events"][-40:]

    def _finish_record(self, task_id: str, status: str, message: str, *, elapsed_s: float, steps: int) -> dict:
        with self._lock:
            rec = self._tasks.get(task_id)
            if rec is None:
                return {}
            rec["status"] = status if status in ("done", "failed", "cancelled") else ("failed" if status == "unverified" else status)
            # Preserve exact honest screen status separately for status queries/panel details.
            rec["screen_status"] = status
            rec["used"]["seconds"] = round(elapsed_s, 1)
            rec["used"]["steps"] = steps
            rec["result"] = message if status == "done" else ""
            rec["error"] = "" if status == "done" else message
            rec["events"].append({"kind": "state", "text": f"{status}: {message}"[:200], "ts": time.time()})
            snap = json.loads(json.dumps(rec))
            self._stops.pop(task_id, None)
        return snap

    def list(self, limit: int = 6) -> list[dict]:
        with self._lock:
            ids = list(reversed(self._order))[: max(1, limit)]
            return [json.loads(json.dumps(self._tasks[tid])) for tid in ids if tid in self._tasks]

    def get(self, task_id: Optional[str] = None) -> Optional[dict]:
        with self._lock:
            tid = task_id or (self._order[-1] if self._order else None)
            if not tid or tid not in self._tasks:
                return None
            return json.loads(json.dumps(self._tasks[tid]))

    def stop(self, task_id: Optional[str] = None) -> bool:
        with self._lock:
            tid = task_id
            if not tid:
                for cand in reversed(self._order):
                    if cand in self._stops:
                        tid = cand
                        break
            if not tid or tid not in self._stops:
                return False
            ev = self._stops[tid]
            ev.set()
        try:
            from core import confirm

            confirm.withdraw("screen_task")
        except Exception:
            pass
        release_held_keys()
        self._record_event(tid, "state", "Stop requested")
        return True

    def start(
        self,
        goal: str,
        *,
        app_hint: str = "",
        max_steps: Optional[int] = None,
        max_minutes: Optional[float] = None,
        player=None,
        planner: Optional[PlannerProtocol] = None,
        backend=None,
        observe_fn: Optional[Callable[..., Optional[Observation]]] = None,
        confirm_fn: Optional[Callable[[GateDecision, str, threading.Event], bool]] = None,
        lock_fn: Optional[Callable[[], bool]] = None,
        platform_name: Optional[str] = None,
        drive_mode: Optional[bool] = None,
        whole_screen: Optional[bool] = None,
        log_dir: Optional[Path] = None,
        checkpoint_dir: Optional[Path] = None,
    ) -> dict:
        settings = _safe_settings()
        steps = int(max_steps if max_steps is not None else settings["max_steps"])
        mins = float(max_minutes if max_minutes is not None else settings["max_minutes"])
        task_id = f"scr_{uuid.uuid4().hex[:8]}"
        stop_ev = threading.Event()
        rec = self._new_record(task_id, goal, steps, mins)
        with self._lock:
            self._tasks[task_id] = rec
            self._stops[task_id] = stop_ev
            self._order.append(task_id)

        def _worker() -> None:
            res = self._execute_loop(
                task_id,
                goal,
                stop_ev,
                app_hint=app_hint,
                max_steps=steps,
                max_seconds=mins * 60.0,
                player=player,
                planner=planner,
                backend=backend,
                observe_fn=observe_fn,
                confirm_fn=confirm_fn,
                lock_fn=lock_fn,
                platform_name=platform_name,
                drive_mode=settings["drive_mode"] if drive_mode is None else bool(drive_mode),
                whole_screen=settings["whole_screen_capture"] if whole_screen is None else bool(whole_screen),
                log_dir=log_dir,
                checkpoint_dir=checkpoint_dir,
            )
            _announce(player, res.status, res.summary)

        t = threading.Thread(target=_worker, name=f"screen-task-{task_id}", daemon=True)
        t.start()
        return self.get(task_id) or rec

    def run_sync(
        self,
        goal: str,
        *,
        app_hint: str = "",
        max_steps: int = 20,
        max_seconds: float = 180.0,
        player=None,
        planner: Optional[PlannerProtocol] = None,
        backend=None,
        observe_fn: Optional[Callable[..., Optional[Observation]]] = None,
        confirm_fn: Optional[Callable[[GateDecision, str, threading.Event], bool]] = None,
        lock_fn: Optional[Callable[[], bool]] = None,
        platform_name: Optional[str] = None,
        drive_mode: bool = False,
        whole_screen: bool = False,
        own_pids: Optional[frozenset[int]] = None,
        own_exes: Optional[frozenset[str]] = None,
        stop_event: Optional[threading.Event] = None,
        log_dir: Optional[Path] = None,
        checkpoint_dir: Optional[Path] = None,
        settle_s: float = 0.2,
    ) -> TaskResult:
        task_id = f"scr_{uuid.uuid4().hex[:8]}"
        stop_ev = stop_event or threading.Event()
        rec = self._new_record(task_id, goal, max_steps, max_seconds / 60.0)
        with self._lock:
            self._tasks[task_id] = rec
            self._stops[task_id] = stop_ev
            self._order.append(task_id)
        return self._execute_loop(
            task_id,
            goal,
            stop_ev,
            app_hint=app_hint,
            max_steps=max_steps,
            max_seconds=max_seconds,
            player=player,
            planner=planner,
            backend=backend,
            observe_fn=observe_fn,
            confirm_fn=confirm_fn,
            lock_fn=lock_fn,
            platform_name=platform_name,
            drive_mode=drive_mode,
            whole_screen=whole_screen,
            own_pids=own_pids,
            own_exes=own_exes,
            log_dir=log_dir,
            checkpoint_dir=checkpoint_dir,
            settle_s=settle_s,
        )

    def _execute_loop(
        self,
        task_id: str,
        goal: str,
        stop_ev: threading.Event,
        *,
        app_hint: str,
        max_steps: int,
        max_seconds: float,
        player,
        planner: Optional[PlannerProtocol],
        backend,
        observe_fn: Optional[Callable[..., Optional[Observation]]],
        confirm_fn: Optional[Callable[[GateDecision, str, threading.Event], bool]],
        lock_fn: Optional[Callable[[], bool]],
        platform_name: Optional[str],
        drive_mode: bool,
        whole_screen: bool,
        own_pids: Optional[frozenset[int]] = None,
        own_exes: Optional[frozenset[str]] = None,
        log_dir: Optional[Path] = None,
        checkpoint_dir: Optional[Path] = None,
        settle_s: float = 0.2,
    ) -> TaskResult:
        plat = platform_name if platform_name is not None else sys.platform
        is_locked = lock_fn or _default_is_locked
        logger = ScreenTaskLogger(task_id, log_dir=log_dir)
        active_planner = planner or GeminiPlanner()
        confirm_cb = confirm_fn or (
            lambda dec, disp, ev: request_human_confirm(dec, disp, ev, player=player)
        )
        budget = BudgetState(max_steps=max_steps, max_seconds=max_seconds)
        repeat_guard = RepeatGuard(max_repeats=2)
        records: list[StepRecord] = []
        history: list[str] = []
        started_at = time.monotonic()
        first_action_ms: Optional[float] = None
        verified_actions = 0
        gated_confirmed = 0
        gated_denied = 0
        refusals = 0
        parse_errors = 0
        last_error = ""
        last_obs: Optional[Observation] = None
        last_action_unverified = False
        paused_reason: list[str] = []

        def _finish(status: str, summary: str, *, verified: bool = False) -> TaskResult:
            elapsed_s = time.monotonic() - started_at
            snap = self._finish_record(task_id, status, summary, elapsed_s=elapsed_s, steps=budget.steps_used)
            if snap:
                _write_checkpoint(snap, checkpoint_dir=checkpoint_dir)
            logger.write(
                {
                    "event": "task_end",
                    "task_id": task_id,
                    "status": status,
                    "verified": verified,
                    "summary": summary,
                    "steps_taken": budget.steps_used,
                    "verified_actions": verified_actions,
                    "gated_confirmed": gated_confirmed,
                    "gated_denied": gated_denied,
                    "refusals": refusals,
                    "elapsed_ms": round(elapsed_s * 1000.0, 2),
                }
            )
            mapped = map_outcome(
                status if status != "cancelled" else outcome.FAILED,
                "screen_task",
                summary,
                verified=verified,
                task_id=task_id,
                steps=budget.steps_used,
            )
            return TaskResult(
                task_id=task_id,
                status=status,
                summary=summary,
                verified=verified,
                outcome_text=mapped,
                steps_taken=budget.steps_used,
                verified_actions=verified_actions,
                gated_confirmed=gated_confirmed,
                gated_denied=gated_denied,
                refusals=refusals,
                first_action_ms=first_action_ms,
                log_path=str(logger.path),
                records=records,
            )

        # Hard platform & Face Lock checks before doing anything.
        if plat != "win32":
            return _finish(
                outcome.FAILED,
                f"Screen agent cannot operate desktop apps on {plat}; Windows UI Automation is required.",
            )
        if is_locked():
            return _finish(outcome.FAILED, "Input lock (Face Lock) is active; refusing to start screen task.")

        if own_pids is None or own_exes is None:
            det_pids, det_exes = _default_own_identity()
            own_pids = det_pids if own_pids is None else own_pids
            own_exes = det_exes if own_exes is None else own_exes

        logger.write({"event": "task_start", "task_id": task_id, "goal": goal, "drive_mode": drive_mode})

        esc_watcher: Optional[EscTwiceWatcher] = None
        user_watcher: Optional[UserInputWatcher] = None
        sensor_started = False
        try:
            try:
                from core import sensors

                sensors.start("screen_task", "screen", stop=lambda: self.stop(task_id))
                sensor_started = True
            except Exception:
                pass

            if backend is None and sys.platform == "win32":
                esc_watcher = EscTwiceWatcher(on_trigger=lambda: stop_ev.set())
                esc_watcher.start()
            if drive_mode and backend is None and sys.platform == "win32":
                user_watcher = UserInputWatcher(
                    on_pause=lambda why: (paused_reason.append(why), stop_ev.set())
                )
                user_watcher.arm()

            prev_img_hash: Optional[str] = None
            target_hwnd = 0
            cur_hint = app_hint

            while not budget.exhausted():
                if stop_ev.is_set():
                    if paused_reason:
                        return _finish(outcome.UNVERIFIED, paused_reason[0])
                    return _finish("cancelled", "Stopped by user or Esc-twice kill switch.")
                if is_locked():
                    return _finish(outcome.FAILED, "Input lock (Face Lock) engaged; stopped immediately.")
                if user_watcher is not None and user_watcher.poll_once():
                    return _finish(outcome.UNVERIFIED, paused_reason[0] if paused_reason else "Paused on physical input.")

                step_t0 = time.monotonic()
                step_num = budget.steps_used + 1

                # 1. Observe
                obs_t0 = time.monotonic()
                if observe_fn is not None:
                    obs = observe_fn(cur_hint, target_hwnd, prev_img_hash)
                else:
                    obs = observe_target(
                        app_hint=cur_hint,
                        hwnd=target_hwnd,
                        prev_image_hash=prev_img_hash,
                        whole_screen=whole_screen,
                        own_pids=own_pids,
                        own_exes=own_exes,
                    )
                observe_ms = (time.monotonic() - obs_t0) * 1000.0
                if obs is not None:
                    last_obs = obs
                    target_hwnd = obs.snap.hwnd or target_hwnd
                    if obs.image_hash:
                        prev_img_hash = obs.image_hash

                # 2. Plan 1 step
                plan_t0 = time.monotonic()
                raw_line = active_planner.next_step(
                    goal,
                    obs,
                    history,
                    remaining_steps=budget.remaining_steps(),
                    remaining_seconds=budget.remaining_seconds(),
                    last_error=last_error,
                )
                plan_ms = (time.monotonic() - plan_t0) * 1000.0
                last_error = ""

                try:
                    cmd = parse_command(raw_line)
                    parse_errors = 0
                except GrammarError as exc:
                    parse_errors += 1
                    last_error = str(exc)
                    budget.record_step()
                    rec = StepRecord(
                        step=step_num,
                        observe_ms=observe_ms,
                        plan_ms=plan_ms,
                        gate_ms=0.0,
                        act_ms=0.0,
                        verify_ms=0.0,
                        step_ms=(time.monotonic() - step_t0) * 1000.0,
                        command="<invalid_grammar>",
                        verdict="refuse",
                        category="grammar_error",
                        status="failed",
                        detail=last_error,
                    )
                    records.append(rec)
                    logger.write(rec.to_dict())
                    history.append(f"rejected grammar: {last_error}")
                    if parse_errors >= MAX_PARSE_ERRORS:
                        return _finish(outcome.FAILED, f"Planner emitted invalid command syntax: {last_error}")
                    continue

                # 3. Terminal control commands emitted by planner
                if isinstance(cmd, AskCmd):
                    budget.record_step()
                    return _finish(outcome.ASK, cmd.question)
                if isinstance(cmd, FailCmd):
                    budget.record_step()
                    return _finish(outcome.FAILED, cmd.reason)
                if isinstance(cmd, DoneCmd):
                    budget.record_step()
                    if verified_actions > 0 and not last_action_unverified:
                        return _finish(outcome.DONE, cmd.summary, verified=True)
                    return _finish(
                        outcome.UNVERIFIED,
                        f"{cmd.summary} (no post-action verification confirmed completion)",
                        verified=False,
                    )

                # 4. Gate
                gate_t0 = time.monotonic()
                ctx = GateContext(
                    platform=plat,
                    input_locked=is_locked(),
                    own_pids=own_pids,
                    own_exes=own_exes,
                    drive_mode=drive_mode,
                    whole_screen=whole_screen,
                )
                decision = classify(cmd, obs.snap if obs is not None else None, ctx)
                gate_ms = (time.monotonic() - gate_t0) * 1000.0
                safe_cmd = format_command(cmd, redact_text=decision.redact_log)
                self._record_event(
                    task_id,
                    "progress",
                    f"#{step_num} {safe_cmd} [{decision.verdict}]",
                    elapsed_s=time.monotonic() - started_at,
                    steps=step_num,
                )

                if decision.verdict == "refuse":
                    refusals += 1
                    budget.record_step()
                    rec = StepRecord(
                        step=step_num,
                        observe_ms=observe_ms,
                        plan_ms=plan_ms,
                        gate_ms=gate_ms,
                        act_ms=0.0,
                        verify_ms=0.0,
                        step_ms=(time.monotonic() - step_t0) * 1000.0,
                        command=safe_cmd,
                        verdict="refuse",
                        category=decision.category,
                        status="failed",
                        detail=decision.reason,
                    )
                    records.append(rec)
                    logger.write(rec.to_dict())
                    history.append(f"refused {safe_cmd}: {decision.reason}")
                    if decision.category in ("locked", "own_window", "unsupported_platform", "elevated_target"):
                        return _finish(outcome.FAILED, decision.reason)
                    last_error = f"Refused ({decision.category}): {decision.reason}"
                    if refusals >= MAX_REFUSALS:
                        return _finish(outcome.FAILED, f"Stopped after {refusals} refused steps: {decision.reason}")
                    continue

                # 5. Human confirmation if gated
                confirmed_flag: Optional[bool] = None
                if decision.verdict == "confirm":
                    accepted = bool(confirm_cb(decision, safe_cmd, stop_ev))
                    confirmed_flag = accepted
                    if not accepted:
                        gated_denied += 1
                        budget.record_step()
                        rec = StepRecord(
                            step=step_num,
                            observe_ms=observe_ms,
                            plan_ms=plan_ms,
                            gate_ms=gate_ms,
                            act_ms=0.0,
                            verify_ms=0.0,
                            step_ms=(time.monotonic() - step_t0) * 1000.0,
                            command=safe_cmd,
                            verdict="confirm",
                            category=decision.category,
                            status="failed",
                            detail="confirmation_denied_or_timeout",
                            confirmed=False,
                        )
                        records.append(rec)
                        logger.write(rec.to_dict())
                        return _finish(
                            outcome.FAILED,
                            f"Action {decision.category} was not confirmed on screen; nothing was executed.",
                        )
                    gated_confirmed += 1

                # 6. Repeat guard
                obs_digest = obs.elements_digest if obs is not None else ""
                rep_reason = repeat_guard.check_and_record(cmd, obs_digest, redact_text=decision.redact_log)
                if rep_reason is not None:
                    budget.record_step()
                    return _finish(outcome.FAILED, rep_reason)

                # 7. Act + Verify
                if first_action_ms is None:
                    first_action_ms = (time.monotonic() - started_at) * 1000.0
                act_t0 = time.monotonic()
                if user_watcher is not None and user_watcher.poll_once():
                    return _finish(outcome.UNVERIFIED, paused_reason[0] if paused_reason else "Paused on physical input.")
                exec_res: ExecResult = execute_command(
                    cmd,
                    obs,
                    drive_mode=drive_mode,
                    confirmed_credentials=(decision.verdict == "confirm" and decision.category == "credentials"),
                    skip_undo=decision.skip_undo,
                    stop_event=stop_ev,
                    user_watcher=user_watcher,
                    backend=backend,
                    settle_s=settle_s,
                )
                total_exec_ms = (time.monotonic() - act_t0) * 1000.0
                if exec_res.act_ms or exec_res.verify_ms:
                    act_ms = exec_res.act_ms
                    verify_ms = exec_res.verify_ms
                else:
                    act_ms = total_exec_ms
                    verify_ms = 0.0
                budget.record_step()

                if exec_res.after_obs is not None:
                    last_obs = exec_res.after_obs
                    if isinstance(cmd, OpenCmd):
                        cur_hint = cmd.app
                        target_hwnd = exec_res.after_obs.snap.hwnd

                if exec_res.verified:
                    verified_actions += 1
                    last_action_unverified = False
                elif exec_res.status == outcome.UNVERIFIED:
                    last_action_unverified = True

                rec = StepRecord(
                    step=step_num,
                    observe_ms=observe_ms,
                    plan_ms=plan_ms,
                    gate_ms=gate_ms,
                    act_ms=act_ms,
                    verify_ms=verify_ms,
                    step_ms=(time.monotonic() - step_t0) * 1000.0,
                    command=safe_cmd,
                    verdict=decision.verdict,
                    category=decision.category,
                    status=exec_res.status,
                    strategy=exec_res.strategy,
                    detail=exec_res.detail or exec_res.error,
                    confirmed=confirmed_flag,
                    retried=exec_res.retried,
                    undo_registered=exec_res.undo_registered,
                )
                records.append(rec)
                logger.write(rec.to_dict())
                history.append(f"{safe_cmd} -> {exec_res.status} ({exec_res.detail or exec_res.error})")
                self._record_event(
                    task_id,
                    "tool",
                    f"{safe_cmd} -> {exec_res.status}",
                    elapsed_s=time.monotonic() - started_at,
                    steps=budget.steps_used,
                )

                if not exec_res.ok and stop_ev.is_set():
                    if paused_reason:
                        return _finish(outcome.UNVERIFIED, paused_reason[0])
                    return _finish("cancelled", "Stopped by user or Esc-twice kill switch.")
                if not exec_res.ok:
                    last_error = exec_res.error or exec_res.detail

            # Budget exhausted — final tool-free summary turn (never claim done).
            reason = budget.reason()
            summary = active_planner.summarize_budget_exhausted(goal, last_obs, history, reason)
            return _finish(outcome.UNVERIFIED, summary, verified=False)
        finally:
            if esc_watcher is not None:
                esc_watcher.stop()
            if sensor_started:
                try:
                    from core import sensors

                    sensors.stop("screen_task")
                except Exception:
                    pass


_MANAGER = ScreenTaskManager()


def manager() -> ScreenTaskManager:
    return _MANAGER
