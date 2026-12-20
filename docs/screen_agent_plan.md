# Native Windows Screen Agent (`screen_task`) — Phase 0 Recon & Plan

Branch: `feature/screen-agent` (created from `87ae1c6`).

## Goal

Add a native, Windows-first screen agent tool (`actions/screen_task.py`, backed by `core/screen_agent/`) inside Mark-LVIII (JARVIS), keeping Gemini Live / Mark's existing voice pipeline as the sole voice stack.

The loop runs **observe -> plan (1 step) -> gate -> confirm -> act -> verify -> log** using:
- Windows UI Automation (`#N` elements) first, plus target-window-only masked screenshots (`mss` + `PIL`) when the UIA tree is insufficient.
- Closed English command grammar parsed and validated in pure Python (no `exec`/`eval`/`compile`, no shell).
- Pure fail-closed safety gate wired to Mark's interface-issued `core/confirm.py` HUD `ConfirmBanner`.
- UIA-pattern background mode first (pointer does not move); opt-in `SendInput` drive mode with physical user-touch pause and `Esc` twice kill switch.
- Honest `core/outcome.py` statuses (`done`, `unverified`, `failed`, `ask`, `started`), `core/undo.py` undo registration where reversible, untrusted-content wrapping, password masking/redaction, `core/inputlock.py` (Face Lock) refusal, own-window/process-tree exclusion, local JSONL timing logs under `runs/`, and TASKS panel + HUD sensor indicator with `STOP`.

## License (`LICENSE`) Implications for Publishing Derived Code

This repository is licensed under **Creative Commons Attribution-NonCommercial 4.0 International (CC BY-NC 4.0)**, Copyright (c) 2026 Kandarp Trivedi (`https://creativecommons.org/licenses/by-nc/4.0/legalcode`):

1. **NonCommercial only (Sec. 1(i), 2(a)(1))**: Derived code ("Adapted Material") may only be reproduced, modified, and published for non-commercial purposes. Commercial use or paid distribution requires separate permission from Kandarp Trivedi.
2. **Attribution & modification notices (Sec. 3(a)(1))**: Published derivatives must retain the original copyright notice (`Copyright (c) 2026 Kandarp Trivedi`), attribution, warranty disclaimer, CC BY-NC 4.0 license text/URI, and indicate modifications made.
3. **No downstream restrictions (Sec. 2(a)(5)(b), 3(a)(4))**: Any adapter's license applied to new contributions cannot restrict downstream recipients from complying with CC BY-NC 4.0.
4. **Clean-room separation from Freefall (MIT)**: Only design ideas from Freefall's `README.md` are referenced; zero Freefall code is copied, vendored, installed, or run.

## Repo Facts That Contradict or Constrain the Brief

1. **`core/screenview.py` and `core/screenact.py` already exist** (while `screen_task` / `screen_agent` do not).
   - `core/screenview.py` provides Windows UIA scanning (`_scan_windows`, `Element`, `View`), `CurrentIsPassword` checking, `is_own_pid()`, `outranks_us()`, `ensure_per_monitor_dpi()`, `taskbar_windows()`, `front_windows()`, and `View.to_model_block()`, but lacks target-window-only Private-mode masked capture and UIA pattern inventory.
   - `core/screenact.py` provides DPI-aware `SendInput` Unicode typing, scan-code chords, `click`, `scroll`, `focus_app`, and self-window guards, but is pointer-moving drive-mode-first (no general UIA `Invoke`/`Toggle`/`SelectionItem`/`Value`/`Scroll` background execution), lacks element-proximity validation for raw coordinates, and lacks `Esc`×2 / user-touch pause.
   - Resolution: compose and reuse `core/screenview.py`, `core/screenact.py`, and `core/appidentity.py` without breaking existing callers.
2. **Existing tool declarations mention `screen_agent`, not `screen_task`** (`actions/open_app.py`, `actions/browser_control.py`). Because Hard Rule 11 mandates keeping existing declarations byte-for-byte identical, routing is documented in `actions/screen_task.py` and a short rule in `core/prompt.txt`.
3. **Password typing vs reading tension**: `core/screenact.py` blocks typing into `el.protected` fields unconditionally, while the gate spec classifies *entering credentials* as `confirm` and *reading password fields* as `refuse`. Resolution: `observe.py` never reads `CurrentIsPassword` values, `gate.py` refuses reads of protected fields and requires HUD `confirm` to type credentials, and `execute.py` types via `SendInput` only after human confirmation while redacting credentials from logs and omitting them from `undo`.
4. **`.gitignore` bug on HEAD (`87ae1c6`)**: Inline `# ...` comments on lines 8–13 caused `git check-ignore -v config/api_keys.json` to exit `1`, and `runs/` was not listed. Fixed in Phase 0 alongside `memory/screen_tasks/`.
5. **`core/tasks/engine.py` auto-resumes `"running"` tasks and forbids acting tools; `core/sensors.py` has no HUD subscriber; `TaskRow` has no STOP button**. Resolution: build `core/screen_agent/` as a separate non-auto-resuming engine, expose active/recent jobs in `MainWindow._refresh_tasks()` with inline `STOP`, and subscribe `MainWindow` to `core/sensors.py` for the HUD acting indicator.
6. **`appidentity.own_pids()` treats sibling `python.exe` processes as self**. Resolution: launch `tests/screen_agent/fixture_app.py` detached via `pythonw.exe` (matching `tools/test_window_control.py`) so own-window exclusion is exercised realistically during tests.
7. **`main.py` enforces `_STALL_LIMIT = 30.0`**. Resolution: `screen_task` runs on a daemon worker thread, returns `outcome.started(...)` promptly, and announces updates/results via `player.request_say(...)` and `player.write_log(...)`, with a synchronous `run_sync()` helper for offline tests and benchmarks.

## Hard Rules Mapping

| Hard Rule | Repo Mechanism / Symbol | Enforcement |
|---|---|---|
| 1. Branch & no trial/expiry/uninstall edits | `feature/screen-agent` from `87ae1c6`; `core/edition.py` (`is_product() -> False`) | Work only on `feature/screen-agent`; do not touch `core/edition.py` or `dashboard/` auth token expiry. |
| 2. `AGENTS.md` + `LICENSE` | `AGENTS.md`, `LICENSE`, `gui/window.py` signals, `ui.py`, `gui/theme.py` (`C`), `gui/style.py`, `memory/config_manager.py`, `core/gemini.py` | No Qt widgets off Qt thread; palette/fonts via theme helpers; config via `memory/config_manager.py`; LLM calls via `core/gemini.py`. |
| 3. Closed grammar, no `exec`/`eval`/`compile`/shell | `core.screenact.normalise_key` | `core/screen_agent/grammar.py` parses single-line closed commands only; coords accepted only near observed elements; subprocess argv lists only. |
| 4. Interface-issued confirmation; no answer = no | `core.confirm.request()`, `withdraw()`, `pending_title()`, `TIMEOUT_SECONDS`, `gui/overlays.py:ConfirmBanner` | `gate.py` returns `confirm`; worker waits on `threading.Event`; timeout/cancel/headless/stop calls `withdraw()` and aborts. |
| 5. Untrusted screen text; password protection | `core.outcome.untrusted("screen", ...)`, `CurrentIsPassword` (`protected=True`) | Wrap screen/window/readback text as untrusted data; force `value=""` for protected fields; redact credential inputs from logs and undo. |
| 6. Own-window / process-tree exclusion | `core.appidentity.own_pids()`, `self_exes()`, `core.screenview.is_own_pid()`, `own_window_rects()` | Excluded in `observe.py`, refused in `gate.py`, re-checked in `execute.py` right before acting. |
| 7. Refuse while Face Lock held | `core.inputlock.held()` | Checked on tool entry, inside `gate.py`, and before every loop step. |
| 8. No telemetry, only configured provider, no keys in logs | `core.gemini`, `.gitignore`, `memory/config_manager.py` | Zero network traffic outside `core.gemini`; secret scrubbing in logs/errors; `git check-ignore -v` verified on `runs/`, `memory/screen_tasks/`, `config/api_keys.json`. |
| 9. Honest statuses | `core.outcome.{done,unverified,failed,ask,started}` | `done` only with post-action readback proof; otherwise `unverified`/`failed`/`ask`/`started`. |
| 10. No second voice stack | `player.request_say`, `player.write_log` | Zero mic/TTS/wake-word/`Ctrl+Space` bindings. |
| 11. Performance hygiene & byte-identical existing decls | `core.lazyimport`, `core.action_loader.discover_actions`, `providers.schema.payload_size` | Lazy imports in `core/screen_agent/`; `brief` variant on `screen_task`; existing declarations untouched; deltas measured in Phase 6. |
| 12. Dependencies & platform markers | `requirements.txt` (`sys_platform == "win32"`), `setup.py` | Zero new dependencies. |
| 13. Multilingual goals & UIs | `core.appidentity.fold()`, `core/prompt.txt` `[LANGUAGE]` | Shape-based planner prompt with zero hardcoded English UI button labels; internal grammar stays English. |
| 14. macOS/Linux honest `failed` | `sys.platform != "win32"`, `core.outcome.failed` | Immediately returns `failed` stating what the platform does not permit. |

## File Layout

- `core/screen_agent/__init__.py` — lazy package init
- `core/screen_agent/grammar.py` — closed command parser, validator, coordinate bounds
- `core/screen_agent/gate.py` — pure fail-closed safety gate, `BudgetState`, `RepeatGuard`, status mapping
- `core/screen_agent/observe.py` — UIA snapshot, password masking, own-window exclusion, Private-mode masked capture, change gating
- `core/screen_agent/execute.py` — UIA-pattern background executor, opt-in `SendInput` drive fallback, verification & 1× retry, undo registration, `EscTwiceWatcher`, `UserInputWatcher`
- `core/screen_agent/planner.py` — single-step `core.gemini` planner + `OfflineFakePlanner`
- `core/screen_agent/runner.py` — observe-plan-gate-confirm-act-verify loop, JSONL timing logger (`runs/`), `ScreenTaskManager`
- `actions/screen_task.py` — thin `TOOL` declaration (`brief`, `tier: "core"`, `start`/`status`/`stop`)
- `memory/config_manager.py` — `get_screen_agent_settings()` / `save_screen_agent_settings()`
- `core/prompt.txt` — concise routing rule under `[EXECUTION]`
- `gui/widgets.py`, `gui/window.py`, `ui.py` — `TaskRow` inline `STOP` + `core/sensors.py` HUD indicator
- `tests/screen_agent/` — unit tests, `fixture_app.py`, `smoke_observe.py`, `test_integration.py`, `bench.py`
- `docs/screen_agent_plan.md`, `docs/screen_agent_bench.md`, `readme.md`

## Dependencies

**Zero new third-party dependencies.** Reuses packages already declared in `requirements.txt`: `pywinauto`, `comtypes`, `pywin32` (each marked `sys_platform == "win32"`), `mss`, `pillow`, `psutil`, `pyautogui`, `pyperclip`, `PyQt6`, `google-genai`, `httpx`, plus Python stdlib (`ctypes`).

## Risks & Mitigations

- **Sibling `python.exe` treated as self**: Launch `fixture_app.py` detached under `pythonw.exe`.
- **Cross-process UIA hangs**: Breadth-first wall-clock/node/depth budgets with cooperative yields and per-run slow-window blacklisting.
- **Stale `#N` IDs**: Re-validate `(role, name, rect)` immediately before acting; abort & re-observe if drifted.
- **Drive-mode stuck keys or fighting user**: `drive_mode=False` by default; `Esc`×2 releases held keys in `finally`; `UserInputWatcher` pauses on physical input.
- **Live session 30s stall (`_STALL_LIMIT`)**: Async worker returning `outcome.started` promptly; announcements via `player.request_say`.
- **Prompt injection**: All screen text wrapped in `outcome.untrusted("screen", ...)`; closed grammar; deterministic Python safety gate.
