# Phase 1 Safety Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix the `.gitignore` secrets leak and land an approval-tier contract (`read`/`reversible`/`irreversible`) that loaders validate, the API payload never sees, and Phase 2/5 can enforce per-action.

**Architecture:** New pure-Python `core/approval.py` (no Qt, no I/O) owns tier names, per-tool defaults, and a `Decision` evaluator. Both loaders accept an optional `approval` declaration key (distinct from budget `tier` = `core`/`extra`), store it on their records, expose `approval(name)`, and include it in declarations only as metadata that `strip_meta` removes before any vendor API. `main._execute_tool` shadow-evaluates every call in Phase 1 (logs would-be `confirm` decisions, changes no behavior); existing per-action `core.confirm` gates stay authoritative.

**Tech Stack:** Python 3.11–3.13 target (verified here on 3.14.6), stdlib only (`unittest`, `subprocess`, `tempfile`), no new dependencies, no Qt imports outside `gui/`.

**Spec:** `docs/AUDIT.md` §5 (secrets), §7 (input lock), §10 Phase 1, §10 cross-cutting rules.

## Global Constraints

- Worker threads (`actions/`, `plugins/`) never import or touch PyQt widgets; show UI only via `JarvisUI` thread-safe methods.
- Plugins return short strings, never raise, finish within a few seconds; model calls only through `core.gemini`.
- New dependencies lazy-imported/on-demand; nothing heavy added to `requirements.txt`.
- Secrets only in existing config/secret store; never write `config/api_keys.json` directly.
- No telemetry or unrequested outbound network calls.
- Every new machine-acting tool declares approval tier (`read` / `reversible` / `irreversible`); web/file/MCP/call audio content is untrusted and cannot trigger irreversible actions without the confirm gate.
- One focused commit per logical change on branch `improve/<phase-name>`; no mass reformatting/renaming/moving.
- Report after each phase: Summary; files changed; test commands; bench before/after; manual verification; known limitations; what was NOT verified.

## Review Focus

- A secret/runtime path that looks ignored but is not (inline `#` comments, missing entries) — expected: `git check-ignore` confirms every listed path.
- Declaration carrying `approval` reaching a vendor API unstripped — expected: `strip_meta` output has no `approval` key for any tool.
- Invalid/odd-cased declared tier (`"IRREVERSIBLE "`, `"banana"`, `None`) — expected: normalized or treated as undeclared, never a crash, never silently `read`.
- Irreversible tier arriving from an untrusted origin (web/file/mcp/phone/plugin) — expected: decision is `confirm`, never `allow`, and no origin self-approves.
- Mixed tools (`computer_settings`, `file_controller`) classified at tool level — expected: tool default is `reversible`; per-action gates already in handlers remain the enforcement for their irreversible sub-actions.

---

### Task 1: Fix `.gitignore` secrets leak

**Files:**
- Modify: `.gitignore:7-20,46-50`
- Create: `tests/__init__.py`, `tests/test_gitignore.py`

**Interfaces:**
- Consumes: nothing.
- Produces: every path in the test's `EXPECTED_IGNORED` list is ignored by git; `.superpowers/` ignored (executor ledger scratch).

- [ ] **Step 1: Write the failing test**

`tests/test_gitignore.py` (unittest): for each path in `EXPECTED_IGNORED` (`config/api_keys.json`, `config/api_keys.json.tmp`, `config/certs/jarvis.key`, `config/whatsapp_web/session.json`, `memory/token_abc.json`, `memory/token.json`, `google/client_secret_1.json`, `credentials.json`, `.env`, `memory/long_term.json`, `memory/routines.json`, `memory/tasks/t1.json`, `reports/r.md`, `uploads/x.txt`, `providers/voices/v.onnx`, `.superpowers/sdd/x/progress.md`), run `git check-ignore -q --no-index <path>` from repo root and assert return code 0. Skip (not fail) only if `git` is unavailable.

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_gitignore -v`
Expected: FAIL listing the currently un-ignored paths (audit §5).

- [ ] **Step 3: Implement the `.gitignore` fix**

Move every inline `#` comment to its own line; keep existing correct patterns; add `config/api_keys.json.tmp`, `memory/routines.json`, `memory/tasks/`, `reports/`, `uploads/`, `providers/voices/` (generated voice models), `.superpowers/`. No other sections change.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests.test_gitignore -v`
Expected: PASS (all paths ignored).

- [ ] **Step 5: Commit**

```bash
git add .gitignore tests/__init__.py tests/test_gitignore.py
git commit -m "fix: make .gitignore actually ignore secrets and runtime output"
```

### Task 2: Approval-tier module

**Files:**
- Create: `core/approval.py`, `tests/test_approval.py`

**Interfaces:**
- Consumes: nothing.
- Produces:
  - `TIERS = ("read", "reversible", "irreversible")`, constants `READ`, `REVERSIBLE`, `IRREVERSIBLE`, `DEFAULT_TIER = "reversible"`, `TOOL_DEFAULTS: dict[str, str]`.
  - `normalize_tier(value) -> Optional[str]` — strip/lower, valid tier or `None`.
  - `tier_for(name, declared=None) -> str` — normalized declared, else `TOOL_DEFAULTS.get(name, DEFAULT_TIER)`.
  - `requires_confirmation(tier) -> bool` — true iff normalized tier is `irreversible`.
  - `evaluate(name, declared=None, origin="user_voice") -> Decision` — frozen dataclass with `tool`, `tier`, `action` (`"allow"`/`"confirm"`), `origin`, `reason`; `irreversible` always yields `"confirm"` regardless of origin.

- [ ] **Step 1: Write the failing test**

`tests/test_approval.py` pins: normalization of `" IRREVERSIBLE "`/`"banana"`/`None`; `tier_for` precedence declared > default > `DEFAULT_TIER`; `TOOL_DEFAULTS` has `shutdown_jarvis` and `send_message` as `irreversible`, `recall_memory`/`system_status` as `read`, `file_controller` and `computer_settings` as `reversible`; `evaluate("send_message")` (defaults) and `evaluate("anything", declared="irreversible", origin="web")` both yield `action == "confirm"`; `evaluate("recall_memory")` yields `"allow"`.

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_approval -v`
Expected: FAIL with `ModuleNotFoundError: core.approval` (import error).

- [ ] **Step 3: Implement `core/approval.py`**

Pure stdlib module matching the Interfaces above; docstring states: untrusted content never self-approves, tool-level defaults are advisory classification, per-action handlers may raise the effective tier. No I/O, no Qt, no config reads.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests.test_approval -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add core/approval.py tests/test_approval.py
git commit -m "feat: add approval tier module (read/reversible/irreversible)"
```

### Task 3: Loader support for `approval` metadata

**Files:**
- Modify: `core/action_loader.py` (`META_KEYS`, `ActionRecord`, `ActionRegistry.get_tool_declarations`/`approval()`, `_validate`)
- Modify: `core/plugin_loader.py` (`PluginRecord`, `PluginRegistry.get_tool_declarations`/`approval()`, `_validate`)
- Test: `tests/test_approval.py` (extend)

**Interfaces:**
- Consumes: `core.approval.normalize_tier` from Task 2.
- Produces: records carry `approval: Optional[str]`; registries expose `approval(name) -> Optional[str]`; declarations include `approval` only pre-strip; `strip_meta` removes it; invalid declared values become `None` (same non-fatal philosophy as `_opt_tier`).

- [ ] **Step 1: Write the failing tests**

Extend `tests/test_approval.py`: (a) synthetic temp action module with `TOOL["approval"]="irreversible"` discovers with `registry.approval(name) == "irreversible"` and `strip_meta(registry.get_tool_declarations())` contains no `approval` key; (b) synthetic temp plugin with `PLUGIN["approval"]=" irreversible "` likewise (plugin enabled by default in a temp config-less context — assert via record/registry API actually available); (c) invalid `"banana"` approval yields `None` and still loads; (d) real `actions/` discovery still yields 20 tools and tool-declaration payload size is unchanged after `strip_meta` (28-tool baseline guard belongs to manual measure in the phase report, not this test).

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m unittest tests.test_approval -v`
Expected: FAIL (`approval` attribute/API missing, `approval` not stripped).

- [ ] **Step 3: Implement loader changes**

Add `"approval"` to `META_KEYS`; add record field + declaration emission + registry accessor in both loaders; validate via `core.approval.normalize_tier`. Keep diffs narrow; no behavior change for existing tools (none declare `approval` yet).

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m unittest tests.test_approval -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add core/action_loader.py core/plugin_loader.py tests/test_approval.py
git commit -m "feat: loaders carry approval metadata, stripped before APIs"
```

### Task 4: Shadow evaluation in `_execute_tool` + stale docstrings + confirm audit

**Files:**
- Modify: `main.py` (import near `confirm_gate`; `_execute_tool` head; small `_declared_approval` helper on `JarvisLive`)
- Modify: `dashboard/server.py:1-10` docstring only; `core/inputlock.py:18-25` docstring only

**Interfaces:**
- Consumes: `core.approval.evaluate` (Task 2), registry `approval(name)` accessors (Task 3).
- Produces: every tool call is shadow-evaluated before dispatch; `irreversible` decisions are logged (`[Approval] ... would require confirmation ...`) and dispatch proceeds unchanged in Phase 1. Confirm-audit findings recorded in the phase report, no handler changes (existing gates verified: `computer_settings` `_IRREVERSIBLE` via `confirm.request`, `window_control` close-others via `confirm.request`, `file_controller` delete = trash + undo ⇒ `reversible`).

- [ ] **Step 1: Write the failing test**

The evaluator is already pinned by Task 2 tests; for this task the RED check is textual/behavioral: add a test in `tests/test_approval.py` asserting `main.py` source contains the shadow-evaluation call site (`approval_gate.evaluate` or imported equivalent — choose the exact name in Step 3 and pin it). This is a wiring-presence test only; no live session needed.

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_approval -v`
Expected: FAIL (call site absent).

- [ ] **Step 3: Implement**

In `main.py`: import approval module alongside `confirm_gate`; add `_declared_approval(name)` helper (checks action then plugin registry, `None` otherwise); at the head of `_execute_tool`, evaluate and log-only on `confirm`, wrapped so approval failures can never break dispatch. Fix the two stale docstrings exactly as scoped. No other behavior change.

- [ ] **Step 4: Run tests + existing suite**

Run: `python -m unittest tests.test_approval tests.test_gitignore -v`, `python -m providers._tests`, `python tools/test_window_control.py`, `python -m py_compile main.py core/approval.py core/action_loader.py core/plugin_loader.py dashboard/server.py core/inputlock.py`
Expected: all PASS (providers timing subtest may flake on this host — see audit §9; rerun once before concluding).

- [ ] **Step 5: Commit**

```bash
git add main.py dashboard/server.py core/inputlock.py tests/test_approval.py
git commit -m "feat: shadow-evaluate approval tiers in tool dispatch; fix stale docstrings"
```
