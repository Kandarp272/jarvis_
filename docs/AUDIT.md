# Phase 0 Audit — Mark-LVIII

Date: 2026-12-17
Branch: `improve/phase-0-audit`
Scope: read-only audit of the current fork at `main` (`87ae1c6 Update LICENSE`). No application code changed; this file is the only addition.

Environment used for all measurements:
- Windows 11 host, Python 3.14.6 at `C:\Python314\python.exe` (README claims 3.11–3.13; this host is outside that range but has the project deps installed).
- Tests were run from `C:\Users\admin\Desktop\Mark-LVIII`.
- No `config/api_keys.json` exists in this workspace.

---

## 1. Architecture map

| Area | Location | Role |
|---|---|---|
| Entry point | `main.py` (`main()` ~line 3076) | Creates `JarvisUI("face.png")` on the Qt main thread, starts a background runner thread (`ui.wait_for_api_key()` → `JarvisLive(ui)` → `asyncio.run(jarvis.run())`), then `ui.root.mainloop()`; on exit calls `jarvis.finish()` and `_exit_process(0)`. |
| Session orchestrator | `main.py` `JarvisLive` (class starts ~line 588) | Owns the asyncio voice session, tool registries, Live engine, audio loops, reconnect ladder, routines/tasks/input-lock attachment, dashboard wiring. |
| UI | `ui.py` (`JarvisUI`) + `gui/` package | Qt-only widgets: `gui/window.py` (MainWindow), `gui/widgets.py`, `gui/overlays.py`, `gui/providers_panel.py`, `gui/hud.py`, `gui/lock_screen.py`, `gui/theme.py`, `gui/style.py`. Tools/plugins run on worker threads and may only call `JarvisUI` thread-safe methods (they emit Qt signals). Never create Qt widgets outside the Qt thread. |
| Built-in inline tools | `main.py` `TOOL_DECLARATIONS` (~line 376) | 8 hand-declared tools handled in `_execute_tool` (~line 1589). |
| Discovered actions | `actions/*.py`, loaded by `core/action_loader.py` | 24 `.py` files, 20 expose a module-level `TOOL` dict; discovered at startup; dispatched by signature introspection with `parameters` + any of `player` / `speak` / `response` / `session_memory`. |
| Plugins | `plugins/<name>.py`, loaded by `core/plugin_loader.py` | One file per plugin with `PLUGIN` dict + `run(parameters, player=None, session_memory=None) -> str`. `_template.py` and `__init__.py` only; **zero real plugins in this checkout**. Loader skips leading-underscore helpers. |
| Conversation engines | `providers/` | `providers/base.py` defines engine contract (`send_realtime_input`, `send_client_content`, `send_tool_response`, `receive`, `close`, plus `caps`) and provider declarations. Gemini Live is the default; local pipeline (`STT → LLM → TTS`, `providers/engine_pipeline.py`) is opt-in and providers are lazily imported only when pipeline mode is selected. |
| Model helper | `core/gemini.py` | All non-Live model calls go through `core.gemini` (`text`, `as_json`, `call`) with deadlines and fallback ladder. |
| Memory | `memory/memory_manager.py`, `memory/long_term.json` (git-ignored) | Identity, recent facts, index keys; `MAX_VALUE_LENGTH = 380`; local `recall_memory`. |
| Config & secrets | `memory/config_manager.py`, `core/secretstore.py`, `config/api_keys.json` | Settings/API keys JSON with `RLock` + atomic temp-file/`os.replace`; corrupt file renamed `api_keys.json.broken-<ts>`. `core/secretstore.py` (DPAPI on Windows, AES-256-GCM + OS key elsewhere) exists but has no callers in `config_manager` today (only referenced in `core/oskey.py` comments), so config values are stored in plain text. |
| Confirm gate | `core/confirm.py` | UI-issued confirmation: `request(key, title, detail, run, report=None, on_cancel=None, always=None, on_behalf=False)` parks callable and returns `[CONFIRMATION_PENDING]`; `resolve(accepted)` runs it on a worker thread; 90 s timeout; refuses if no UI bound. Bound once in `main.run`. |
| Outcome contract | `core/outcome.py` | Statuses `done` / `unverified` / `failed` / `ask` / `started`, `status=... action=... key=value` format; `untrusted()` wrapper for web/file/task content. |
| Undo | `core/undo.py` | Shared undo stack (max depth 10) for actions that change state; actions opt in by pushing a zero-arg reversal callable. |
| Input lock / Face Lock | `core/inputlock.py`, `gui/lock_screen.py` | Holds lock state, PIN hashing (PBKDF2-HMAC-SHA256, 200,000 rounds, salted, stored as `lock_pin: {salt, hash}` in `config/api_keys.json`), screen callbacks, unlock throttle (5 free tries, then exponential up to 300 s). `unlock_with_licence` actually validates the PIN. |
| Routines | `core/routines/engine.py`, `core/routines/desktop.py` | Daemon thread tick scheduler; triggers `time` / `startup` / `idle`; delivery voice/panel/silent; quiet hours; persisted at `memory/routines.json` via `core/tasks/store.py` (atomic writes). Built-in routines disable-only. |
| Background tasks | `core/tasks/engine.py`, `core/tasks/store.py`, `core/tasks/desktop.py`, `agents/*.md` | Task engine with per-task JSON/checkpoint files under `memory/tasks/`, reports under `reports/`. |
| Screen awareness / actuation | `core/screenview.py`, `core/screenact.py` | Accessibility-tree + OCR screen reading with budgets; element-based clicking (`screenact` raw `Point` must declare a source). Used by window/open-app/taskbar actions. |
| Dashboard | `dashboard/server.py`, `dashboard/static/` | FastAPI + uvicorn LAN dashboard; pairing keys, session/device tokens, login throttle, command relay, uploads/downloads, phone-mic WebSocket. Disabled gracefully if deps missing. |
| Audio devices | `core/audio_devices.py` | Configure/prefetch on session start; `main.py` audio callbacks use it. |
| Other support | `core/`, `setup.py`, `tools/` | `core/qt` shim, i18n, hotkey/push-to-talk, wake word, code checks, smoke harness (`core/_smoke_harness.py`, invoked by `core/code_checks.py`, not standalone), `tools/test_window_control.py`. |

Total Python line count (rough, `Get-Content | Measure-Object -Line`): **53,015 lines**.

---

## 2. Tool inventory and declaration size

Measured from a clean import of `main.TOOL_DECLARATIONS` + `discover_actions` + `discover_plugins` + `strip_meta`, with `QT_QPA_PLATFORM=offscreen`.

### 2.1 Counts

| Source | Tools |
|---|---|
| Inline `TOOL_DECLARATIONS` in `main.py` | **8** |
| Discovered `actions/*.py` with `TOOL` | **20** |
| Plugins in `plugins/` | **0** |
| **Total declared tools** | **28** |

Inline (8): `system_status`, `screen_process`, `close_camera`, `manage_monitor`, `shutdown_jarvis`, `save_memory`, `recall_memory`, `undo`.

Discovered actions (20): `background_tasks`, `browser_control`, `code_helper`, `computer_control`, `computer_settings`, `desktop_control` (from `actions/desktop.py`), `dev_agent`, `file_controller`, `file_processor`, `flight_finder`, `game_updater`, `open_app`, `reminder`, `routines`, `send_message`, `video_player`, `weather_report`, `web_search`, `window_control`, `youtube_video`.

`actions/*.py` files without a `TOOL` dict (4, not exposed as model tools): `background_monitor.py`, `proactive.py`, `screen_processor.py`, `system_monitor.py`.

### 2.2 Declaration payload size

| Metric | Characters |
|---|---|
| `json.dumps(clean_decls)` default (ASCII-escaped) | **40,418** |
| `json.dumps(clean_decls, ensure_ascii=False)` | **40,278** |
| compact separators, ASCII-escaped | 39,280 |
| compact separators, UTF-8 (`ensure_ascii=False`) | 39,140 |
| `indent=2, ensure_ascii=False` | 49,088 |
| Sum of all `description` strings | 19,077 |
| Sum of all `parameters` JSON (UTF-8 compact) | 19,481 |

Largest declarations (compact UTF-8 chars / name / description chars / params chars):

| Size | Tool | Desc | Params |
|---:|---|---:|---:|
| 4,002 | `browser_control` | 2,500 | 1,519 |
| 3,193 | `video_player` | 1,933 | 1,257 |
| 2,977 | `file_processor` | 797 | 2,213 |
| 2,741 | `computer_settings` | 1,189 | 1,517 |
| 2,704 | `computer_control` | 965 | 1,770 |
| 2,210 | `routines` | 1,190 | 1,074 |
| 2,193 | `background_tasks` | 1,356 | 837 |
| 1,933 | `open_app` | 1,319 | 573 |
| 1,881 | `desktop_control` | 1,104 | 758 |
| 1,601 | `window_control` | 859 | 729 |

Optional metadata present in raw declarations before `strip_meta`: `tier` on 4 tools, `brief` on 9 tools, `behavior` on 0 (`behavior`/`scheduling` are stripped/metadata side-channels, not sent to the model). `strip_meta` removes `tier`/`brief` before `LiveConnectConfig.tools` is built (`main.py` ~1490–1496).

### 2.3 README mismatch

README claims **45 tools / 56,148 chars** in one place and **38 tools / 54,757 chars** in a table. Fresh checkout has **28 tools / 40,418 chars**. The difference is explained by the Academy / Face Lock / WhatsApp plugin set referenced by the README not shipping in this repository (see §8).

---

## 3. Startup and connect sequence

### 3.1 Process start (orchestration thread and Qt thread)

1. `main()` creates `JarvisUI("face.png")` on the Qt main thread (the only `QApplication`).
2. Starts a runner thread that calls `ui.wait_for_api_key()` (setup overlay if no key) and then constructs `JarvisLive(ui)`:
   - `discover_actions(...)` with reserved inline names → `ActionRegistry`.
   - `discover_plugins(...)` with core names = inline + actions → `PluginRegistry`.
   - Wires `ui.get_plugins` / `get_plugin_settings` / `request_say` / `tool_catalog` / `run_tool`.
   - `core.tasks.desktop.attach(...)`, `core.routines.desktop.attach(CallbackHost(...))`.
   - `inputlock.attach(ui, ...)` and `inputlock.on_release(self._after_unlock)`.
   - Wake state: `_awake = not wake_enabled`; push-to-talk pref applied.
3. Runner thread: `asyncio.run(jarvis.run())`.
4. `jarvis.finish()`, `_exit_process(0)` after Qt mainloop exits.

### 3.2 `JarvisLive.run()` connect loop

1. `confirm_gate.bind(show=ui.show_confirm, hide=ui.hide_confirm, log=ui.write_log)`.
2. `set_trim_notifier(...)`; `audio_devices.configure()` / `prefetch()`.
3. Starts `DashboardServer().serve()` and the dashboard command relay task `_process_dashboard_commands()`.
4. Reconnect loop:
   - `_ensure_executor()`.
   - `LIVE_MODEL = _gemini.live_model()`.
   - `_resolve_engine_caps()` **before** `_build_config()` (pipeline engine withholds unsupported tools: no vision → drop `screen_process` / `close_camera`; no tools → drop all tools).
   - No-engine check; `_build_config()` builds `LiveConnectConfig` with:
     - `system_instruction` = time/identity context + memory (`memory_manager.format_memory_for_prompt`) + `prompt.txt` rendered with assistant name, platform, capabilities, limits.
     - Audio modality, input/output transcription, tools (stripped metadata), `session_resumption(handle=self._resume_handle)`, sliding-window context compression, voice, optional proactivity, and `_tuning_config()` (turn tuning off by default, media resolution `medium`, thinking disabled by default).
   - `_open_session()` + `TaskGroup`; wraps `session.send_client_content` to arm the stall watchdog.
   - Resets transient vision state; first-connect wake state; platform notes; broadcasts dashboard `status: active`.
   - Spawns tasks: `_watch_reconnect`, `_watch_stall`, `_send_realtime`, `_listen_audio`, `_receive_audio`, `_play_audio`, `_run_system_monitor`, fallback `_run_background_monitor` / `_run_proactive_mode` when routines is `None`, `_run_sleep_watch`, `_relay_phone_audio`.
   - For pipeline mode: `engine.warmup()`.
   - `routines.session_started(awake)` or startup briefing.
5. Exception handling: `BaseExceptionGroup` → voluntary reconnect (`_ReconnectSignal` with `keep_context`), dead resumption handle reset, `_gemini.note_live_failure` quota ladder, `_tuned_live` / `_enhanced_live` fallback, invalid API key prompt.

### 3.3 Session resumption

`self._resume_handle` is passed into `SessionResumptionConfig(handle=...)` (`main.py` ~1502–1506) and updated in `_receive_audio` (~1996–2001) when `response.session_resumption_update.resumable` is true; cleared on dead handle/reconnect reset (~2941, ~2959). The comment at ~1991–1995 matches the implemented behavior; the older summary note about a contradictory comment was not reproduced — code and comment agree on this branch.

### 3.4 Tool dispatch (`_execute_tool`, ~1589)

- Inline handlers: `save_memory`, `recall_memory`, `undo` (`list` / `undo_last` via executor), `screen_process` (4 s cooldown, screen or camera capture, pending vision), `close_camera`, `system_status`, `manage_monitor`, `shutdown_jarvis` (goodbye + `_wrap_up` + exit).
- Action dispatch via executor with ctx `{"player": ui, "speak": self.speak, "response": None, "session_memory": None}`; overrides: `dev_agent` folder → `ui.current_file` when dir, `file_processor` fallback → `ui.current_file`; `web_search` mirrors panel via `outcome.unwrap`.
- Plugin dispatch via executor with `player=ui, session_memory=None`.
- Exceptions are caught and returned as a `FunctionResponse` with `result` plus optional scheduling metadata from the registry.

---

## 4. Tool / plugin schema (exact current contract)

### 4.1 Real action `TOOL` example (`actions/reminder.py`, after `strip_meta`)

```json
{
  "name": "reminder",
  "description": "Sets a timed reminder using Task Scheduler.",
  "parameters": {
    "type": "OBJECT",
    "properties": {
      "date": {
        "type": "STRING",
        "description": "Date in YYYY-MM-DD format"
      },
      "time": {
        "type": "STRING",
        "description": "Time in HH:MM format (24h)"
      },
      "message": {
        "type": "STRING",
        "description": "Reminder message text"
      }
    },
    "required": [
      "date",
      "time",
      "message"
    ]
  }
}
```

Action `TOOL` shape (from `core/action_loader.py` docstring):

```python
TOOL = {
    "name": "open_app",                       # ^[a-zA-Z_][a-zA-Z0-9_]{0,63}$
    "description": "...",                     # what Gemini reads to route the call
    "parameters": {"type": "OBJECT", ...},    # Gemini function-declaration schema
    "handler": open_app,                      # callable, receives parameters + declared extras
    # optional: "tier", "brief", "behavior", "scheduling"
}
```

`strip_meta` removes project-only keys (`tier`, `brief`, etc.) before declarations reach the API; `_tool_catalog()` deliberately keeps them for local planners.

### 4.2 Plugin `PLUGIN` contract (`core/plugin_loader.py` + `plugins/_template.py`)

```python
PLUGIN = {
    "name": "my_plugin",                      # ^[a-zA-Z_][a-zA-Z0-9_]{0,63}$, unique vs inline + actions
    "description": "One or two sentences Gemini uses to decide when to call this tool.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "example_arg": {"type": "STRING", "description": "What this argument means"},
        },
        "required": [],
    },
    # optional validated extras:
    # "behavior": "BLOCKING" | "NON_BLOCKING",
    # "scheduling": validated enum (default WHEN_IDLE per loader comment),
    # "tier": budget hint,
    # "brief": short planner text,
}

# optional settings schema rendered by the settings UI:
PLUGIN_SETTINGS = {
    "namespace": "...",   # defaults to plugin name
    "title": "...",
    "action": "...",      # optional test/connect button action name
    "fields": [...],      # list of field descriptors
}

def run(parameters: dict, player=None, session_memory=None) -> str:
    """Return a short spoken string; never raise; return within a few seconds
    (put slow work on a threading.Thread and show results through player).
    player may be None; treat it as thread-safe JarvisUI only."""
```

Validation (`_validate` in `core/plugin_loader.py`): missing/invalid `PLUGIN`, bad `name` regex, empty `description`, non-dict or non-`OBJECT` `parameters`, or missing callable `run` produce a `PluginRecord(valid=False, error=...)` — never raises. Malformed `PLUGIN_SETTINGS` is ignored (plugin still loads). Loader catches exceptions from `run()` as a safety net, but plugins must not rely on that. Plugins are enabled automatically by existing; never edit `config/api_keys.json` to enable one.

Plugin/action discovery contract details:
- `_call_run` inspects `run`/handler signatures and passes only declared kwargs (`parameters`, `player`, `session_memory`, or `**kwargs`).
- `core/plugin_loader.py` checks optional third-party imports at discovery (`_FIRST_PARTY = {"core", "memory", "actions", "plugins", "dashboard", "config"}`) so missing packages show a `pip install` hint rather than a crash.

---

## 5. Secrets and configuration storage

- **Config file**: `config/api_keys.json`, written only through `memory/config_manager.py` (`_write_config`: `RLock`, temp file + `os.replace`, retries on Windows `PermissionError`, corrupt file renamed `.broken-<ts>`). Plain JSON, not encrypted. Values include Gemini key, toggles, provider settings, plugin settings, `lock_pin` hash/salt, dashboard pairing state if persisted.
- **Secret helper**: `core/secretstore.py` (DPAPI on Windows with name entropy; AES-256-GCM + OS key via `core/oskey.py` elsewhere) is available but **not called by `config_manager`** today; all config secrets sit in plain text in `api_keys.json`.
- **What is tracked now**: `config/__init__.py`, `config/jarvis.ico` only. No `config/api_keys.json` exists in this workspace.
- **`.gitignore` defect (high priority, fix before any secrets exist locally)**:
  - Lines 8–13 use **inline `#` comments** on the same line as patterns: `config/api_keys.json  # ...`, `config/certs/  # ...`, `config/whatsapp_web/  # ...`, `**/token*.json  # ...`, `**/client_secret*.json  # ...`. Git treats `#` as part of the pattern (no inline comments in `.gitignore`), so these patterns match nothing; lines 10–11 are also a broken continuation. Verified with `git check-ignore -v --no-index`:
    - **NOT ignored**: `config/api_keys.json`, `config/api_keys.json.tmp`, `config/certs/jarvis.key`, `config/whatsapp_web/session.json`, `memory/token_abc.json`, `memory/token.json`, `google/client_secret_1.json`, `memory/routines.json`, `memory/tasks/t0101.json`, `reports/report.md`, `providers/voices/voice.onnx`, `uploads/x.txt`.
    - **Ignored correctly**: `memory/long_term.json` (line 19), `memory/*.db`, `credentials.json` (`*credentials*.json`, line 14), `.env` (line 15).
  - README also claims `memory/routines.json`, `memory/tasks/`, and `reports/` (and `config/certs/`) are git-ignored; `memory/routines.json`, `memory/tasks/`, `reports/`, `uploads/` have **no entries at all** in `.gitignore`.
  - Action for Phase 1: move comments to their own lines, add missing runtime-output patterns (`memory/routines.json`, `memory/tasks/`, `reports/`, `uploads/`, generated voices), and verify with a scripted `git check-ignore` test. Do not commit any generated config/secrets; never write `config/api_keys.json` directly.

---

## 6. Dashboard: auth, pairing, tokens, phone audio

File: `dashboard/server.py`, UI `dashboard/static/app.html`, `login.html`.

### 6.1 Transport

- Plain HTTP on the LAN by default (README §"The phone dashboard" explains HTTPS was made opt-in because self-signed certs break phone QR/in-app browsers).
- HTTPS only when config `dashboard_https: true` and cert/key exist in `config/certs/` (generated on demand); `SECURE_PORT` used instead of `PORT`.
- Server docstring at top of `dashboard/server.py` still says HTTPS is required and refuses plain start — **stale docstring**; code serves HTTP by default.
- `fix_network_access()` checks Windows firewall rules (cached), invoked when user opens Remote Control (`main._make_remote_key`), on a background thread.

### 6.2 Pairing and tokens

- Pairing key: 8 chars from `_KEY_CHARS`, `new_key(expiry_secs=600)` one-time, generated when user presses Remote Control (`_make_remote_key` returns `(url, key, f"{url}/auto-login?key={key}", manual_url, bind_error)`).
- Session tokens: bearer `secrets.token_urlsafe(32)`, TTL 12 h.
- Device tokens: persistent token issued via `/auto-login?key=` (QR target) or `POST /api/device-login`, stored in browser `localStorage`; `POST /api/revoke-devices` clears device tokens and live tokens except caller.
- Routes (from `@app` decorators): `GET /login`, `GET /`, `POST /login`, `GET /auto-login`, `POST /api/device-login`, `POST /api/revoke-devices`, `POST /api/command`, `POST /api/wake`, `WS /ws/phone-audio`, upload/list/download routes (gated by optional `python-multipart`), `WS /ws`.
- `/login` throttled with `_Throttle`: `_LOGIN_MAX_TRIES = 6` per `_LOGIN_WINDOW = 300 s`, `_LOGIN_LOCKOUT = 300 s`, returns 429 when blocked; `clear(who)` on success.
- `/api/command` requires bearer auth; when request has `enc`, decrypts AES-GCM with key derived from session via PBKDF2 (200k rounds) using `dashboard/static/crypto-js.min.js`; otherwise accepts plaintext JSON command. On plain HTTP, commands are in clear on the LAN.
- `/api/command` queues text into `_command_queue`, consumed by `main._process_dashboard_commands()`; if `inputlock.held()` the command is refused with a log line (`main.py:2569`); otherwise waits up to 8 s for a session, wakes JARVIS if asleep (remote command counts as deliberate control), sends `send_client_content` turn, logs `[Web]: text`.
- Phone WS `/ws` relays logs/status/wake/file events to phone page.

### 6.3 Phone audio (current state)

- `WS /ws/phone-audio?token=...`: validates token, accepts binary PCM frames, puts `{"data": bytes, "mime_type": "audio/pcm"}` into `_phone_audio_queue` (max 200, drops when full). **One-way only: phone mic → Gemini Live.**
- `main._relay_phone_audio()` drains queue: 1 s timeout clears `_phone_active`; while phone active, PC mic is silenced; when JARVIS is not speaking and not muted, chunks are put into `out_queue` (the same path as PC mic audio).
- Phone page `app.html` (~445–594): captures mic via `getUserMedia`, resamples to 16 kHz PCM16 in an `AudioWorklet` (ScriptProcessor fallback), buffers 1024 samples, sends over `/ws/phone-audio`. It does **not** receive or play JARVIS audio, and there is no telephony/dialer/call feature anywhere in the repo. `send_message.py` is messaging only (WhatsApp via `plugins._whatsapp_core` if a plugin provides it, Telegram, etc.).
- On plain HTTP, `navigator.mediaDevices` is unavailable on phones unless Chrome's "Insecure origins treated as secure" flag is set; `app.html` shows a one-time setup card explaining this.

---

## 7. Face Lock / input lock: how commands are blocked

`core/inputlock.py` is the mechanism; a Face Lock plugin (not present in this checkout) would `hold()` it. Current enforcement points in app code:

| Path | Behavior when `inputlock.held()` | Location |
|---|---|---|
| Microphone / wake word | `_listen_audio` callback returns immediately without queueing audio — mic is not streamed, wake word included | `main.py:1817` |
| Phone dashboard commands | `_process_dashboard_commands` refuses the queued text and logs `[Dashboard] Command refused: this computer is locked` (does not wake or send) | `main.py:2569` |
| Routines / proactive speech | `_routine_ready()` returns False when locked; `_after_unlock()` resets `_last_user_speech` and pokes routines | `main.py:989`, `main.py:979` |
| Lock screen UI | `gui/lock_screen.py` covers central widget, disables siblings while shown, shows holder title/line/image + "Unlock another way" PIN row; binds screen callbacks and calls `inputlock.unlock_with_licence(pin)` | `gui/lock_screen.py`, `gui/window.py:447` |

Details:
- PIN: set in SETUP drawer (`gui/window.py`); stored as `lock_pin: {salt, hash}` in `config/api_keys.json`; PBKDF2-HMAC-SHA256 200,000 rounds, min 4 chars, not all same; changing requires current PIN; wrong tries 5 free then exponential 30 s → 300 s throttle. No PIN → Face Lock never locks at start.
- `core/inputlock.py` module docstring says phone requests are not held — **stale**: code (`main.py:2569`) and README both refuse them.
- `main._on_text_command` (typed text in UI) only checks wake/asleep, not `inputlock.held()` — verified at `main.py:1237–1252`; a typed command could still be sent while locked if the UI input were reachable (lock screen disables underlying widgets, so practical exposure depends on UI implementation).
- Plugin contract has no approval/risk metadata enforced at runtime today; `core/confirm.py` is used by `window_control` (close-others) and `computer_settings` (dangerous actions), but not by web/file paths generally.

---

## 8. Wrong / stale user assumptions and README discrepancies

1. **Tool count and declaration size**: README says 45 tools / 56,148 chars and 38 / 54,757; actual fresh checkout is **28 tools / 40,418 chars** default JSON (39,140 compact UTF-8).
2. **Academy plugins / Face Lock / WhatsApp call are not in the repo**: `plugins/` has only `__init__.py` and `_template.py`; README refers to Face Lock, Gesture Control, Holo Desk, WhatsApp call/guard, Gmail/Calendar plugins as if shipped. `models/face/*.onnx` and `models/hands/*.onnx` exist, but there is no plugin code, no `core/face/` directory, and no `plugins/face_lock.py`. Do not copy Academy code; any reimplementation must be our own.
3. **No `tests/` directory**: there is no pytest/unittest suite. Existing runnable checks are `python -m providers._tests`, `python tools/test_window_control.py`, and the module self-tests `python -m core.screenview` / `python -m core.screenact`. `core/_smoke_harness.py` is a helper invoked by `core/code_checks.py` with a project folder + JSON arg, not directly runnable.
4. **Python versions**: README supports 3.11–3.13; this host has 3.14.6 only with deps installed. The `providers._tests` ladder-latency check is flaky on this host (see §9).
5. **Face Lock blocking vs phone**: `core/inputlock.py` docstring claims phone requests are not held; code and README refuse them. Docstring should be corrected when touching that module.
6. **Dashboard docstring vs behavior**: top of `dashboard/server.py` says HTTPS is mandatory and plain start is refused; code defaults to plain HTTP and serves it, matching README's "phone dashboard" section. Docstring is stale.
7. **`.gitignore` vs README**: README says `config/certs/`, `memory/routines.json`, `memory/tasks/` and `config/api_keys.json` / WhatsApp sessions are git-ignored; due to inline-comment syntax errors and missing entries, most of those are **not** ignored (§5).
8. **Phone dashboard is not a phone-call feature**: it is a LAN remote command relay + one-way phone-mic streaming into Gemini Live; JARVIS's spoken reply is played on the PC, not on the phone. No dialer, no outbound call destination config, no two-way voice path. Do not assume "phone calls over LAN" exists.
9. **Plugins auto-enable**: a new file `plugins/<name>.py` is enabled automatically as soon as it exists; `config/api_keys.json` is not the enable mechanism.
10. **README tool tables** likely describe upstream + optional downloadable plugins, not this fork's baseline.

---

## 9. Test baseline (pre-change, recorded before any edits)

Commands run with `C:\Python314\python.exe` from repo root:

| Command | Result | Exit code | Notes |
|---|---|---:|---|
| `python -m providers._tests` | `99 passed, 0 failed` | 0 | On an earlier run in this phase: `98 passed, 1 failed` — timing subtest `the ladder decision costs 649 us` vs `< 500 us`; two reruns passed (99/0). Treat as host/Python 3.14 timing flake; do not relax the threshold. |
| `python tools/test_window_control.py` | `ALL PASSED` | 0 | Covers window actions, monitor mock, refusals, own-process protection, close-others confirm gate, close-app. |
| `python -m core.screenview` | completed (prints degraded-accessibility diagnostic for `brave.exe`: 0 interactable elements, payload ~666–758 chars) | 0 | Self-test only; not an assertion suite. |
| `python -m core.screenact` | completed (`actuation available: True`, key mapping printed, `nothing interactable to aim at`) | 0 | Self-test only. |

Bench: **no runtime latency bench exists yet**; Phase 0 recorded only the static tool payload numbers above (28 tools / 40,418 chars / 19,077 desc chars). No after-bench is possible in Phase 0 (no behavior changed).

Manual verification: not performed (no app launch/voice session in Phase 0; no API key present in workspace). Nothing was uninstalled or configured.

What was NOT verified: live Gemini connection, microphone/speaker audio path, dashboard over an actual phone, Face Lock (no plugin present), background tasks/routines execution, screen actuation on a real window, upstream install/setup flow, cross-platform behavior (only Windows examined).

---

## 10. Proposed Phase 1–5 plan (file-level, with upstream-conflict flags)

Guiding priorities from the brief: (1) reliable computer control, (2) lower latency, (3) high-value features, (4) phone calls over LAN. Every phase: own branch `improve/<phase>`, one focused commit per logical change, offline tests for new modules, no direct writes to `config/api_keys.json`, no telemetry, lazy imports for new deps, keep changes upstream-mergeable.

### Phase 1 — Safety foundation and repo hygiene (must precede new machine-acting tools)

Goal: approval tiers, confirm gate coverage, secret hygiene, test scaffold.

- **1a. Fix `.gitignore` secrets leak** — move inline comments to own lines; add `memory/routines.json`, `memory/tasks/`, `reports/`, `uploads/`, `providers/voices/` (generated), `config/api_keys.json.tmp`; new offline test/script `tests/test_gitignore.py` asserting `git check-ignore --no-index` for every secret/runtime path. File: `.gitignore`, `tests/test_gitignore.py` (new). No app behavior change.
- **1b. Approval-tier module** — new `core/approval.py` (pure Python, no Qt): tiers `read` / `reversible` / `irreversible`; registry defaults per tool name; plugin/action optional declaration (`approval` key or documented mapping; validate in loaders). Enforcement hook in `main._execute_tool` before dispatch: irreversible requires `core.confirm.request(...)` on the UI path; when invoked from web/file/phone/plugin paths, still requires confirm; refuse if no UI bound. Never allow untrusted content (web/file/MCP/call audio) to self-approve.
- **1c. Loader support for approval metadata** — `core/action_loader.py`, `core/plugin_loader.py` (keep `strip_meta` dropping it before API payload); tests `tests/test_approval.py`.
- **1d. Confirm-gate audit** — route existing irreversible/destructive branches (`computer_settings` shutdown/restart/WiFi, `window_control` close-others already gated, `file_controller` delete/move if any) through the tier check; ensure `core/outcome.py` reports `unverified`/`ask` honestly.
- **1e. Stale docstrings** — `dashboard/server.py` top docstring (HTTP default), `core/inputlock.py` (dashboard commands are refused), only doc text; no behavior change.
- Upstream conflict flags: `main.py` `_execute_tool` (large single file), `core/action_loader.py` / `core/plugin_loader.py` (upstream actively touches plugin loading), `.gitignore` (upstream may edit same lines). Keep diffs minimal.

### Phase 2 — Reliable computer control

Goal: make screen/app/browser actions verifiable and safe.

- **2a. Screen reading reliability** — `core/screenview.py` / `core/screenact.py`: surface degraded-accessibility state cleanly (brave.exe timed out to 0 elements on this host), ensure OCR fallback budgets and element targeting return `outcome.unverified`/`failed` instead of silent empty success; tests `tests/test_screenview.py` with mocked UIA/OCR.
- **2b. Element-based actuation in actions** — `actions/window_control.py`, `actions/computer_control.py`, `actions/open_app.py`, `actions/desktop.py`: route clicks/keys through `screenact` elements where possible; raw coordinates must declare source; verify post-action state; register `core.undo` for reversible settings. Extend `tools/test_window_control.py` or new `tests/test_computer_control.py`.
- **2c. Browser control verification/hardening** — verify existing `actions/browser_control.py` (lazy Playwright async, persistent real profile + separate fallback profile when browser already running); add offline tests with mocked Playwright (`tests/test_browser_control.py`), ensure failures return `outcome.failed`/`unverified` with reason, add undo/close semantics where safe. Do not add heavy deps to `requirements.txt` (Playwright stays optional/lazy).
- **2d. Outcome/undo adoption** — sweep state-changing actions in `actions/*.py` that still return freeform "Done" strings; add `core/outcome` statuses and `core/undo` push where reversible; tests per changed action.
- Upstream conflict flags: all `actions/*.py` are shared upstream files; `core/screenview.py` / `core/screenact.py` may diverge from upstream; `core/confirm.py` shared. Keep per-action changes small and test-backed.

### Phase 3 — Lower latency

Goal: cut time-to-first-audio and per-turn overhead without losing tool quality.

- **3a. Baseline bench** — new `tools/bench_latency.py` measuring: `_build_config` time, tool payload chars, memory/prompt sizes, session connect steps; run before/after each change, report numbers.
- **3b. Tool declaration slimming** — target largest descriptions/parameters: `browser_control` (2,500 desc chars), `video_player` (1,933), `background_tasks` (1,356), `open_app` (1,319), `computer_settings` (1,189), `routines` (1,190); leverage existing `brief` fields (9 tools) and `providers/schema.py` budget helpers without dropping routing-critical trigger phrases. Files: `actions/*.py` descriptions (only), `main.py` inline declarations, possibly `core/action_loader.py` budget metadata. Acceptance: tool payload substantially smaller, offline checks that every tool still has name/description/valid schema, manual routing spot-check script.
- **3c. Connect-path overhead** — `main.py` `_build_config` / prompt assembly / `_resolve_engine_caps` / `memory_manager.format_memory_for_prompt`: avoid repeated JSON/file reads on reconnect; ensure no blocking calls on the connect critical path; keep provider lazy-import guarantee. Optional: cache rendered prompt until memory/time changes.
- **3d. Audio/turn latency investigation** — inspect `_listen_audio` / `_play_audio` / echo guard / `_tuning_config` defaults; measure with bench where offline-testable (no live API calls); do not add unrequested outbound calls.
- Upstream conflict flags: `main.py` `_build_config` and declarations (heavy upstream churn), `prompt.txt`, `memory/memory_manager.py`, `actions/*.py` descriptions. Avoid mass reformatting.

### Phase 4 — High-value features (isolated modules/plugins, upstream roadmap alignment)

Goal: ship features as self-contained modules/plugins with offline tests, without destabilizing core.

- **4a. Knowledge folder** — new `core/knowledge.py` + `plugins/knowledge.py` (or action): index local folder configured via `config_manager` (plain path setting); retrieval offline-capable (keyword/index) with lazy embeddings only if user configures; wrap retrieved content with `core/outcome.untrusted`; approval tier `read`; tests `tests/test_knowledge.py` using temp dirs.
- **4b. Conversation history** — new `core/history.py` + minimal wiring in `main.py`: store recent turns locally (JSON/SQLite, git-ignored), opt-in search/recall tool with `read` tier; respect privacy (no telemetry/outbound), cap size; tests `tests/test_history.py`. Coordinate with session resumption handle so resets don't wipe history unexpectedly.
- **4c. MCP tools** — new `core/mcp/` client bridge + declarative loader integration (lazy-import MCP dependency only when configured; no new heavy dep in `requirements.txt`); each remote tool must declare approval tier, untrusted inputs wrapped, irreversible actions gated by `core.confirm`; caps/rate limits; tests `tests/test_mcp_bridge.py` with fake MCP server. Flag high upstream-conflict risk: upstream roadmap includes MCP tools, so keep namespace/format aligned if possible.
- **4d. Event-driven proactivity** — extend `core/routines` triggers with event hooks (e.g., unlock, task finished, file changed) opt-in per routine; reuse `quiet_hours`, delivery grace, lock checks; no polling speed-ups beyond existing tick; tests in `tests/test_routines_events.py`.
- Upstream conflict flags: `main.py` wiring, `core/routines/*` (upstream also owns proactivity), `requirements.txt` (do not add heavy deps; lazy import + optional extras documented only), `config_manager.py` (new settings keys).

### Phase 5 — Phone calls over LAN

Goal: working two-way voice/phone call path on the LAN, with strict destination control.

- **5a. Two-way phone audio** — extend `dashboard/server.py` `/ws/phone-audio` (or new `/ws/call`) to send assistant PCM16 back to phone; `dashboard/static/app.html` plays received audio (AudioContext queue) and shows call state; `main.py` relays `_play_audio`/receive audio to phone when phone is in call mode; keep mic gating (phone active silences PC mic) and lock refusal. Tests: `tests/test_dashboard_audio.py` with mock WebSocket/queue (offline).
- **5b. Dialer / call destination policy** — new `core/calls.py` (or plugin) + config entries in `memory/config_manager.py`: **phone number/address/call destination must come from config allowlist, never chosen by the model**; model only selects a named contact from configured entries; outbound call actions are approval tier `irreversible`, require `core.confirm` on desktop, rate-limited and hard-capped (e.g., max calls per hour via config), logged; refuse when `inputlock.held()`. If no telephony backend is available offline, implement LAN intercom/phone-to-JARVIS call mode first and guard OS/telephony integrations behind platform checks and optional dependencies.
- **5c. Auth hardening for call endpoints** — reuse existing pairing/device tokens, per-IP throttles; ensure commands arriving over call/message channels never trigger irreversible machine actions without confirm; test token expiry/revocation and lock refusal (`tests/test_dashboard_auth.py`).
- Upstream conflict flags: `dashboard/server.py`, `dashboard/static/app.html`, `main.py` audio loops — large shared files; keep call logic in new modules where possible; add config keys via `config_manager.py` only.

### Cross-cutting rules for all phases

- Worker threads (`actions/`, `plugins/`) never import or touch PyQt widgets; show UI only via `JarvisUI` thread-safe methods.
- Plugins return short strings, never raise, finish within a few seconds (slow work on `threading.Thread`); model calls only through `core.gemini`.
- New dependencies lazy-imported/on-demand; nothing heavy added to `requirements.txt`.
- Secrets only in existing config/secret store; fix `.gitignore` first; never write `config/api_keys.json` directly.
- No telemetry or unrequested outbound network calls.
- Every new machine-acting tool declares approval tier (`read` / `reversible` / `irreversible`); web/file/MCP/call audio content is untrusted and cannot trigger irreversible actions without the confirm gate.
- Report after each phase in the agreed format: Summary; files changed; test commands; bench before/after; manual verification; known limitations; what was NOT verified. Never claim unrun things as done.

---

## 11. Key risks / open questions

1. `.gitignore` currently fails to ignore `config/api_keys.json`, `config/certs/`, WhatsApp session dir, OAuth tokens/client secrets, routines/tasks/reports/uploads — fix in Phase 1 before any local run creates those files; never commit them in the meantime.
2. `providers._tests` timing subtest is flaky on Python 3.14.6 (one observed failure at 649 µs vs 500 µs); verify on a supported Python 3.11–3.13 environment when available.
3. Tool payload is 40k chars with 28 tools; trimming descriptions risks routing quality — Phase 3 must measure tool-selection quality, not just size.
4. Screen accessibility can degrade to 0 elements (observed `brave.exe` timeout on this host); computer-control reliability work must handle degraded states explicitly.
5. Dashboard is plain HTTP on LAN and commands are plaintext unless `enc` path used; phone mic requires Chrome insecure-origin flag on HTTP. Two-way phone audio and telephony do not exist yet.
6. Upstream is a moving target on `main.py`, `core/plugin_loader.py`, `actions/*.py`, and dashboard files; keep each phase's diffs narrow and feature-isolated to reduce merge conflicts.
