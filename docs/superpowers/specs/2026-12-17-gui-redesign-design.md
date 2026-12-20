# GUI Redesign — Design Doc

Date: 2026-12-17
Branch: `improve/gui-redesign` (stacked on `improve/phase-1-safety-foundation`)
Status: awaiting builder check, then owner approval. Nothing is built until approved.
Product brief: `PRODUCT.md` (committed `41ff304`). Surface brief: `.impeccable/surfaces/` (direction contract).

## Intent and why

The owner asked to improve the GUI and chose **new look / new panels**, then made it binding: “we would recreate everything in our way. avatar and all would be redesigned by us.” The scene is the owner at their desk talking by voice, glancing at the window. The surfaces that must earn their place: the **avatar talking** (main scene), a proper **place to chat with the AI**, a **notice board where JARVIS reaches the user** (“fetch me today's news” → “Major headline on your screen, sir”), and **history & knowledge**.

## Goals

- Replace the visual world (near-black cyan neon HUD) with the chosen **Playbill Desk** world, at full fidelity in the first viewport shown.
- Keep every existing product function working (voice session/states, avatar engines, camera/video, quiz/content, tasks/routines, drawers, settings, providers, lock screen, clipboard, live accent re-theme mechanism).
- Give chat, notices, and history/knowledge first-class homes in the new shell.
- Ship in reviewable slices, each visually verified by offscreen screenshots at 980×700, 820×580 (minimum), and a large size.

## Non-goals / anti-goals

- No backend changes: no new model calls, no new tools, no Phase 4/5 capabilities invented (history/knowledge backend, telephony). Slots are built; backends arrive in their own phases. Sole plumbing exception (owner-decided below): the existing response transcript is bridged to the GUI as a caption signal — no new model behaviour, no new transcription.
- No wholesale `window.py` rewrite in one commit; no mass rename/move (upstream churn in `gui/` is already the conflict risk).
- Anti-goal: a theatrical costume — playbill material may lend type, palette, density and one signature move only (Operate mode). Layout, navigation and controls stay standard desktop-app patterns.
- Anti-goal: breaking the live re-theme or the single-source palette/font rules in `AGENTS.md`.

## Constraints

- `AGENTS.md` (gui rules): widgets only on the Qt thread; cross-thread changes via `pyqtSignal` on `MainWindow` + thin `JarvisUI` method (copy `show_content`/`_content_sig` pattern); colours only from palette `C` in `gui/theme.py` (stylesheets use only its hex values so live re-theme string replacement keeps working); fonts only via `gui/style.py` helpers (`hud_font`/`mono_font`/`px_font`), never hard-coded families.
- Colours may be *painted* (mixed/translucent) only through painting code that reads the palette at paint time (`gui/style.py` `blend`/`with_alpha`), per `gui/style.py` docstring.
- Existing test suites must stay green: `python -m unittest tests.test_approval tests.test_gitignore`, `python -m providers._tests`, `python tools/test_window_control.py`, plus `py_compile`.
- No new dependencies; no font files shipped/downloaded (system family stacks only, per `gui/style.py`).

## Approaches considered

Direction roll (impeccable concept-seed, operate mode, seed:ebe93435a0c6199b): assigned candidate 4 of seven grounded directions. Six catalog challengers were fused and weighed against it on audience identification + product clarity; none won both axes. Competitive alternates offered: station wayfinding bands, boarding-pass/gate board, split-flap board. Also offered: the top-ranked grounded candidate (Broadcast Desk, the literal presenter framing) and the standing exit (Classic Neon HUD, the category standard). The owner chose **The Playbill Desk**; no re-roll.

Donations folded into the chosen direction (named by donor): one-message notice bands re-signed in place (airport wayfinding); a changed notice row holds its alert colour until noticed (boarding-pass/gate board); arriving notice/log lines settle in place with columns fixed (split-flap); urgency encoded as fill level on notice rows (labanotation, declined as a world).

## Chosen direction: The Playbill Desk

A stage programme for a conversation already in progress. The avatar is on stage, talking; everything else is programme notes around it and never competes for the lights.

**Palette/material (values recreated in `theme.py:C`, mechanism unchanged):** ink-black stage ground, warm ivory primary type, brass hairlines/borders, vermilion reserved for *live/attention only* (changed notice, speaking indicator), amber for degraded/attention states, green/red kept as state colours only. Elevated-panel steps stay within the ink family. Live accent re-derivation (`apply_ui_accent`) keeps working from the new `PRI` base; the settings accent picker must still produce a coherent theme (verified in slice 1).

**Type:** condensed system sans for display/names (Bahnschrift-first stack as today), serif italic for the caption line and notice headlines, mono for times/codes/numbers. Family stacks are extended in `gui/style.py` helpers only; no downloads.

**Signature move:** the “now speaking” caption line directly beneath the avatar — the state line as a playbill line that changes in place without moving the layout — plus notice rows that arrive as billboard bands and stay lit until acknowledged.

### First viewport (standard shell, Playbill world)

```
┌──────────────────────────────────────────────────────────────────────┐
│ MARK LVIII · J.A.R.V.I.S        ● LISTENING              14:32 Tue   │  masthead
├──────────┬───────────────────────────────────────────┬───────────────┤
│ nav rail │        ┌─────────────────────┐            │ NOTICE BOARD  │
│  Chat    │        │                     │            │ ▸ headline…   │
│  Notices │        │   AVATAR (talking)  │            │ ▸ task done   │
│  History │        │                     │            │               │
│  Tasks   │        └─────────────────────┘            │ ACTIVITY /    │
│  Systems │   “caption line — now speaking…”          │ HISTORY tab   │
│  Setup…  │  ┌─────────────────────────────────────┐  │               │
│          │  │ chat transcript …                   │  │               │
│          │  │ [ type to JARVIS…           ] [▸]   │  │               │
└──────────┴───────────────────────────────────────────┴───────────────┘
```

Region mapping (old function → new home; no function dropped):

| Existing surface | New home |
|---|---|
| Header (logo/name/state chip/clock) | Masthead row, restyled; state chip becomes the now-speaking indicator |
| Left panels SYSTEMS/WINDOWS/NETWORK/STATUS/TASKS(+routines) | Nav-rail destinations opening in the right rail stack (stage keeps its size); TASKS keeps routines sub-view |
| Centre HUD avatar/reactor ⇄ camera/video stack | Stage well, restyled frame; engine switch (face/reactor/camera/video) unchanged |
| BRIEFING content panel (`show_content`) | Opens as an expanded notice card in the notice rail |
| Code-job panel (`_show_code_job`, live HTML) + document review (`_show_review`) | Centre splitter pane below the stage, above the chat dock (builder call: live HTML and long bodies do not fit a ~300px rail at minimum size, and floating overlays would need new focus handling; reveal-shrinks-stage behaviour is preserved) |
| QUIZ panel | Centre splitter pane above the chat dock, with code-job/review |
| COMMUNICATIONS log + COMMAND input | Chat dock: transcript above, input row below (existing `_on_text_command` path untouched) |
| SETUP / CONTROLS drawers, providers panel, lock screen, clipboard panel | Same overlays, restyled into the world via shared `btn_css`/palette tokens |
| Footer buttons | Masthead/footer bar, restyled; same actions/signals |

### Chat dock

A first-class typed-conversation surface under the stage: a filtered mirror of the conversation log (You/JARVIS lines only, typed *and* voice turns, SYS/tool lines excluded — builder call, using the classification `LogWidget` already has), input row at the bottom. Built only from the existing `_log_sig` path; honest limitation inherited from today: lines appear at turn-complete and interrupted speech is not logged — no streaming claim. The full communications log widget moves to the Activity page so no information surface is lost.

### Notice board

New widget (`gui/notice_board.py` proposed; builder may place it in `widgets.py` if simpler): time-ordered billboard rows, one message per band, changed/unread rows hold vermilion until acknowledged, urgency as fill level, empty state (“Nothing needs you right now”), capped row count with oldest-data policy stated in code. Plumbing follows `AGENTS.md`: `pyqtSignal` on `MainWindow` + thin `JarvisUI.show_notice(title, text, kind="info")` in `ui.py`.

Mapping rule (builder call): a notice is created only for *unprompted* deliveries — background-task/routine completions, news and monitor pushes (e.g. “Major headline on your screen, sir”). On-demand results the user just asked for open as a detail card without a lit-unread row, and opening a card for a title that matches a live notice acknowledges that notice. `kind` defaults to `"info"`; no title-prefix guessing — producers that want urgency pass it explicitly (Phase 2+ may extend producers). Ack model: click a row expands it and acknowledges it (row dims, stays); the row's dismiss control removes it. Slice 3 inventories the `show_content` call sites and may add an optional announce flag at those call sites (plumbing only, defaulting to today's behaviour) where unprompted vs on-demand cannot be distinguished in pure `gui/` code.

### History & knowledge slot

Right-rail tab beneath the notice board. Honest empty state first; may list existing memory index keys read-only via `memory_manager` if that proves trivially safe offline. The real backend is Phase 4 (`docs/AUDIT.md`) — this design only reserves the home and the look.

### Avatar centrepiece

Restyle the stage presentation in `gui/hud.py`: playbill frame/well, caption line beneath the avatar, speaking/listening/muted state treatments in the new palette. The `HoloAvatar` head model (`core/avatar.py`) and `Reactor3D` stay behind the well switch for the first slices; replacing the head model itself is a later, separate slice decided by what the stage presentation proves. (Owner’s “avatar redesigned by us” is honoured by the staged recreation; flagging here so approval covers the phasing.)

**Caption line — DECIDED (owner): actual spoken words.** Subtitles under the avatar showing JARVIS's words as the turn speaks. Plumbing (slice 1 inventories the exact transcript variables in `main.py:_receive_audio`): `main.py` bridges the existing output-transcript text to the GUI via a new `JarvisUI` caption signal (same `pyqtSignal` pattern), emitted as interim transcript arrives and cleared on turn end/interrupt; the caption keeps the most recent words tail-elided to at most two lines (exact character budget set at minimum window size in the slice). When JARVIS is not speaking, the same line shows the state word (LISTENING etc.) — one speaking indicator, the caption; the masthead chip no longer duplicates speaking state. The HUD waveform band is kept. Inherited honesty: interrupted speech clears the caption (words shown were partly heard); user speech is never captioned.

**Look system — DECIDED (owner): flat matte, keep engines.** The Mark 58 painted ground (grid/hex/stars), panel-to-core connectors, and glow/glass/parallax/boot treatments are culled (surface brief: flat matte, no glow); their Appearance options are retired from the UI. `deck` and `reactor` remain switchable centrepieces behind the well switch; **`face` (talking avatar) becomes the default** (`get_hud_style` default), so first launch shows the avatar talking as the first viewport promises. Unknown/retired config keys are left harmless; only defaults and UI surfaces change.

## Build slices (each: own commit(s), tests + offscreen screenshots)

0. **Tokens:** recreate `C` values + `gui/style.py` family stacks/button/scroll styles for Playbill; verify re-theme still transforms coherently; screenshot a restyled existing panel.
1. **Masthead + nav rail + stage frame:** header and left rail replace current header/left column shell; stage well + spoken-words caption line in `hud.py` (transcript signal plumbing from `main.py`); cull `gui/look.py` ground/connectors/glow treatments and retire their Appearance options; `face` becomes the default centrepiece (`deck`/`reactor` stay switchable).
2. **Chat dock:** transcript + input under stage from existing signals; Activity tab preserves the log.
3. **Notice board:** widget + `show_notice` plumbing + content-producer wiring; ack/lit-until-noticed behaviour.
4. **Right rail destinations:** the rail is a *fixed notice board* (top, always visible) over a *page stack* below it — pages: Activity (default at startup), Systems, Windows, Network, Status, Tasks(+routines), History&Knowledge. Nav-rail items for Chat and Notices are focus actions (focus the chat dock / flash the notice board), not pages. `LOOK.modules` toggles hide the matching nav item and page (Appearance behaviour preserved). Content-as-notice-card and the centre splitter pane (code-job/review/quiz) land here.
5. **Overlays:** drawers, providers panel, settings, lock screen, clipboard, footer — full world pass via shared tokens; fix paint-only leftovers.
6. **Finish:** full-size screenshot review (980×700, 820×580, large), existing suites green, `DESIGN.md` written from the built world, finish review against this contract.

## Verification

- Existing suites green after every slice (commands in Constraints).
- Offscreen grabs (`QT_QPA_PLATFORM=offscreen`, `grab()` to PNG) inspected at the three sizes; no clipped/overlapping text at minimum size.
- Re-theme smoke: apply a non-default accent offscreen, confirm palette derivation + stylesheet replacement produce no leftover old hex in visible widgets.
- Tool payload unchanged (no declaration changes); approvals shadow-logging unchanged.

## Risks

- `gui/window.py` (~2,935 lines) is the upstream-churn file; slices must keep diffs surgical and never reformat wholesale.
- Live re-theme works by exact hex string replacement — any hard-coded hex in a stylesheet silently breaks it; slice reviews grep `gui/` for hex outside `theme.py`/`style.py` constants.
- Avatar engines are coupled to `HudCanvas` painting; stage redesign must keep face/reactor/deck fallback behaviour intact.
- Culling `look.py` treatments touches `LOOK` consumers in `widgets.py`/`hud.py` and defaults in `memory/config_manager.py`; retired Appearance options must disappear from the UI without breaking existing saved configs (unknown keys stay harmless).

## Left to the builder

Exact hex tuning within the named roles; final family stacks per role; animation durations (settle/caption crossfade); notice-row cap numbers; widget file placement; slice commit boundaries within the order above; whether the memory-index listing belongs in slice 4 or stays an empty state.
