# GUI Redesign (Playbill Desk) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Recreate the desktop window as the Playbill Desk — flat-matte ink/ivory/brass world, talking avatar with spoken-words caption centre-stage, docked chat, notice board, history & knowledge slot — without dropping any existing function.

**Architecture:** Tokens first (`gui/theme.py:C` values + `gui/style.py` families/styles recreated, mechanisms unchanged), then shell/caption/look-cull, then chat dock, notice board, right-rail pages, overlays, finish. New cross-thread surfaces follow the existing pattern exactly: `pyqtSignal` on `MainWindow` (`gui/window.py`) + thin thread-safe method on `JarvisUI` (`ui.py`), mirroring `show_content`/`_content_sig`. Standard desktop shell (masthead, nav rail, stage, right rail, chat dock); the Playbill world lends type, palette, density and the caption/notice signature moves only.

**Tech Stack:** Python 3.11–3.13 (verified here on 3.14.6), PyQt6 (existing dep, no new deps, no font files), stdlib `unittest` tests (offscreen Qt where widgets are constructed).

**Spec:** `docs/superpowers/specs/2026-12-17-gui-redesign-design.md`; product truth `PRODUCT.md`; surface brief `.impeccable/surfaces/gui-window-py.md` (direction contract, seed:ebe93435a0c6199b).

## Global Constraints

- Widgets are created and changed only on the Qt thread; tools/plugins never touch Qt. Cross-thread UI changes: `pyqtSignal` on `MainWindow` in `gui/window.py`, connected in its `__init__`, plus a thin public method on `JarvisUI` in `ui.py` that only emits the signal (copy `show_content`/`_content_sig`/`_show_content`).
- Colours come from the `C` palette in `gui/theme.py`; stylesheets use only its hex values so live re-theme (`retheme_all_widgets` exact-string replacement) keeps working. Mixed/translucent colour only via painting code reading the palette at paint time (`blend`/`with_alpha`).
- Fonts come from `gui/style.py` — `hud_font(size)`, `mono_font(size)`, `px_font(px)` (plus `serif_font` added in Task 1) — never a hard-coded family elsewhere.
- No new dependencies; no font files shipped or downloaded; system family stacks only.
- Every existing function survives: voice states, avatar/reactor/deck engines behind the well switch, camera/video, quiz, code-job/review panels, tasks/routines, drawers, providers, settings, lock screen, clipboard, live accent re-theme.
- One focused commit per logical change on `improve/gui-redesign`; no mass reformatting/renaming/moving of `gui/window.py` (~2,935 lines, upstream-churn file).
- Existing suites stay green after every task: `python -m unittest tests.test_approval tests.test_gitignore`, `python -m providers._tests`, `python tools/test_window_control.py`, `python -m py_compile` on touched files.
- No telemetry or unrequested outbound network calls (in particular, no concept-seed telemetry ping).

## Review Focus

- Minimum window 820×580: stage + caption + splitter pane + chat dock + right rail must not clip, overlap, or push the chat input off-screen — a reasonable person gets a usable window at minimum size, so Task 9 screenshots include 820×580 and Task 4/5 tests assert minimum sizes/expanding policies.
- Saved configs with retired LOOK keys or the old `deck` default: loading must not crash and must not resurrect culled glow/ground; `face` is the new default — Task 3 tests defaults with retired keys present.
- Very long spoken caption and interrupted turns: caption tail-elides to two lines and clears on interrupt, never paints outside its band or raises — Task 2 tests `elide_caption` edges and clear-on-empty behaviour.
- Notice flood and misclassification: on-demand results the user just asked for must not light unread rows; unprompted deliveries must; board caps at 50 rows — Task 6 tests the mapping rule and cap.
- Accent re-theme from the new ivory `PRI` base: picking any accent must still repaint coherently with no leftover old-palette hex in visible stylesheets — Task 1 tests derivation, Task 9 greps `gui/` for hard-coded hex outside `theme.py`/`style.py`.

---

### Task 1: Playbill tokens (palette + type + button/scroll styles)

**Files:**
- Modify: `gui/theme.py:99-124` (`C` values only; `_HUE_LINKED`/`apply_ui_accent` unchanged)
- Modify: `gui/style.py` (family stacks, add `SERIF_FAMILIES`/`SERIF_CSS`/`serif_font`, extend `px_font(..., serif=False)`, restyle `btn_css`/`scroll_css` values)
- Test: `tests/test_gui_tokens.py` (new; set `QT_QPA_PLATFORM=offscreen` before any PyQt import)

**Interfaces:**
- Consumes: existing `C`, `apply_ui_accent(hex)->bool`, `btn_css(kind, align)`, `scroll_css()`.
- Produces: recreated `C` values (pinned below); `serif_font(size, weight=None, italic=False) -> QFont`; `px_font(px, weight, mono=False, spacing=0.0, serif=False)` backward-compatible.

- [ ] **Step 1: Write the failing test**

```python
def test_playbill_palette_pinned(self):
    self.assertEqual(C.BG, "#121216"); self.assertEqual(C.PANEL, "#17171d")
    self.assertEqual(C.PANEL2, "#1e1e26"); self.assertEqual(C.PRI, "#ece3cb")
    self.assertEqual(C.TEXT, "#f2ead6"); self.assertEqual(C.ACC, "#e63b2e")
    self.assertEqual(C.BORDER_B, "#8a6d3b"); self.assertEqual(C.DARK, "#0d0d10")

def test_accent_derivation_still_works_from_ivory_base(self):
    self.assertTrue(apply_ui_accent("#00d4ff"))
    self.assertNotEqual(C.PRI, "#ece3cb")  # hue-shifted, then restore in finally

def test_serif_helpers_exist(self):
    self.assertTrue(serif_font(12).family())
    px_font(14, serif=True)  # must not raise
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_gui_tokens -v`
Expected: FAIL on pinned palette values.

- [ ] **Step 3: Implement**

In `theme.py:C` set exactly: `BG #121216, PANEL #17171d, PANEL2 #1e1e26, BORDER #33302a, BORDER_B #8a6d3b, BORDER_A #4a4436, PRI #ece3cb, PRI_DIM #a89a78, PRI_GHO #26241f, ACC #e63b2e, ACC2 #d98a2b, AMB #e8a33d, GREEN #3fae72, GREEN_D #2c7a50, RED #d92b3a, MUTED_C #d92b3a, TEXT #f2ead6, TEXT_DIM #8b8474, TEXT_MED #c4bba6, WHITE #faf5e9, DARK #0d0d10, BAR_BG #1a1a20`. In `style.py`: display stack gains condensed fallbacks (`Bahnschrift, Arial Narrow, Segoe UI, …`); add `SERIF_FAMILIES = ["Georgia", "Times New Roman", "DejaVu Serif"]`; `btn_css` primary = ivory text on `PRI_GHO` with brass (`BORDER_B`) border/left bar, `on` keeps green state colours, vermilion appears nowhere in button styles (reserved live/attention).

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests.test_gui_tokens -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add gui/theme.py gui/style.py tests/test_gui_tokens.py
git commit -m "feat(gui): recreate palette and type stacks as Playbill tokens"
```

### Task 2: Spoken-words caption (transcript plumbing + HUD caption)

**Files:**
- Modify: `ui.py` (`JarvisUI.set_caption(text: str) -> None`, emits new signal)
- Modify: `gui/window.py` (`MainWindow._caption_sig = pyqtSignal(str)` connected in `__init__` to `_apply_caption(self, text: str)` → `self.hud.set_caption(text)`)
- Modify: `main.py` (`_receive_audio`: bridge existing output-transcript text to `self.ui.set_caption(...)` guarded by try/except; clear on turn end/interrupt) — plumbing only, no new model behaviour
- Modify: `gui/hud.py` (`HudCanvas.set_caption(text: str) -> None` storing `_caption_text`; paint caption in serif italic under avatar, tail-elided to two lines; empty caption falls back to state word; waveform band kept)
- Modify: `gui/style.py` (`elide_caption(text: str, max_chars: int = 110) -> str` pure helper)
- Test: `tests/test_gui_caption.py` (elision edges pure; `HudCanvas.set_caption` offscreen smoke)

**Interfaces:**
- Consumes: Task 1 `serif_font`/`px_font(serif=True)`, `C` tokens.
- Produces: `elide_caption` (len ≤ max unchanged; else `"…" + tail` trimmed back to a word boundary where possible, never longer than max); caption signal chain `main` → `JarvisUI.set_caption` → `_caption_sig` → `_apply_caption` → `HudCanvas.set_caption`.

- [ ] **Step 1: Write the failing tests**

Pin: `elide_caption("short", 110) == "short"`; `len(elide_caption("word "*40, 110)) <= 110` and startswith `"…"`; `elide_caption("", 110) == ""`; offscreen `HudCanvas("face.png").set_caption("hello sir")` then `set_caption("")` do not raise and `_caption_text` tracks the last value.

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m unittest tests.test_gui_caption -v`
Expected: FAIL (helper/methods missing).

- [ ] **Step 3: Implement**

`elide_caption` algorithm: if `len(text) <= max_chars` return text; else `tail = text[-(max_chars-1):]`, cut `tail` to its first space if one exists in the first half, return `"…" + tail.lstrip()`. Wire the signal chain exactly as Interfaces say (copy `_content_sig` pattern). In `main._receive_audio`, emit interim output-transcript text where it is already accumulated for turn-complete logging; clear caption wherever the turn is interrupted/ended. Caption must never raise out of paint/dispatch.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m unittest tests.test_gui_caption tests.test_gui_tokens -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add ui.py gui/window.py gui/hud.py gui/style.py main.py tests/test_gui_caption.py
git commit -m "feat(gui): spoken-words caption under the avatar"
```

### Task 3: Cull look system ground/glow; face becomes default centrepiece

**Files:**
- Modify: `gui/look.py` (HudRoot ground/connectors paint replaced by flat `C.BG` fill; retire glow/glass/parallax/boot Appearance toggles; keep modules toggles, panel modes, motion toggle)
- Modify: `gui/hud.py` (remove copied ground painting under canvas; keep deck/reactor/face engines and well switch)
- Modify: `memory/config_manager.py` (`get_hud_style` default → `"face"`; retired LOOK keys left harmless)
- Test: `tests/test_gui_look.py` (offscreen: HudRoot grab pixel is `C.BG`; defaults with retired keys present do not raise)

**Interfaces:**
- Consumes: Task 1 tokens.
- Produces: flat ground (no grid/connectors/glow paint), `get_hud_style()` default `"face"`, deck/reactor still selectable via existing settings toggle.

- [ ] **Step 1: Write the failing tests**

Pin: with a config dict containing `{"look_glow": True, "hud_style": "deck"}` (via the config loader's existing test seam or direct default-function call per its current signature), the new default resolution returns `"face"` when no style is set and never raises with retired keys present; offscreen `HudRoot` grab at centre ground pixel equals `C.BG` after cull (fails today: grid/connector ink).

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_gui_look -v`
Expected: FAIL (ground pixel not flat / default not face).

- [ ] **Step 3: Implement**

Inventory `look.py` symbols first (single-purpose pass): delete ground/connector/glow/glass/parallax/boot *painting and their Appearance toggle rows*; keep LOOK modules + panel-mode + motion plumbing and all public names other files import. Remove the canvas's copied-ground paint in `hud.py`. Change only the `get_hud_style` default.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests.test_gui_look tests.test_gui_tokens -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add gui/look.py gui/hud.py memory/config_manager.py tests/test_gui_look.py
git commit -m "feat(gui): flat matte ground; retire glow system; face is default centrepiece"
```

### Task 4: Shell frame — masthead, nav rail, stage well

**Files:**
- Modify: `gui/window.py` (`_build_header` masthead restyle — brand, state chip kept as non-caption indicator, clock; left column replaced by nav rail widget with destination buttons Chat/Notices/History/Tasks/Systems/Setup/Controls emitting existing drawer/page actions; stage well frame around `_hud_cam_stack`)
- Modify: `gui/hud.py` (stage frame paint: brass hairline well, flat matte)
- Test: `tests/test_gui_shell.py` (offscreen construct `MainWindow` if feasible on this host; else widget-level + textual wiring pins in the Phase 1 shadow-test style — builder records which level was achievable and why)

**Interfaces:**
- Consumes: Tasks 1–3 tokens/caption/flat ground; existing drawer open/close methods and `_hud_cam_stack` unchanged.
- Produces: nav rail widget attribute `self._nav_rail` with buttons carrying `data-page` accessible names; masthead attribute names unchanged where other code references them.

- [ ] **Step 1: Write the failing test**

Pin at achievable level: nav rail exists with the seven destinations; minimum window size still 820×580 (`_MIN_W/_MIN_H` unchanged); stage well contains `_hud_cam_stack` (parentage assert when constructible, textual pin otherwise).

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_gui_shell -v`
Expected: FAIL (nav rail missing).

- [ ] **Step 3: Implement**

Replace the always-visible left column *layout* with the rail (panels themselves move in Task 7 — rail buttons for Systems/Tasks may call existing panel focus/scroll helpers until then; no behaviour dropped in between). Keep every existing attribute name other code touches. No logic changes to drawers/splitter.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests.test_gui_shell tests.test_gui_tokens tests.test_gui_caption tests.test_gui_look -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add gui/window.py gui/hud.py tests/test_gui_shell.py
git commit -m "feat(gui): Playbill shell frame — masthead, nav rail, stage well"
```

### Task 5: Chat dock (filtered transcript mirror) + Activity page

**Files:**
- Modify: `gui/widgets.py` (`ChatLogWidget`: filtered You/JARVIS-only view reusing `LogWidget`'s existing line classification; builder names the exact reused helper after inventory)
- Modify: `gui/window.py` (chat dock under stage: `ChatLogWidget` + existing input row from `_build_input_row`; existing full `LogWidget` becomes the Activity page content in the right rail stack slot)
- Test: `tests/test_gui_chat.py` (offscreen: feed `_log_sig`-equivalent lines `You: hi`, `JARVIS: hello`, `SYS: x`, `ERR: y` through the widget's public append path; assert mirror contains only You/JARVIS lines)

**Interfaces:**
- Consumes: existing `_log_sig`/`write_log` path and `_on_text_command` input handling unchanged; Task 4 shell slot.
- Produces: `ChatLogWidget.append_line(text: str) -> None` (no-op for SYS/ERR/tool lines), docked in centre column below the stage.

- [ ] **Step 1: Write the failing test**

Pin the four-line filter behaviour above plus: empty/SYS-only input leaves mirror empty; a 4,000-char line does not raise (scroll behaviour inherited).

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_gui_chat -v`
Expected: FAIL (widget missing).

- [ ] **Step 3: Implement**

Reuse `LogWidget` classification verbatim (no reimplementation of prefixes). Move the full log widget into the Activity slot; dock the mirror + existing input row. Honest limitation stands: lines arrive at turn-complete.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests.test_gui_chat tests.test_gui_shell -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add gui/widgets.py gui/window.py tests/test_gui_chat.py
git commit -m "feat(gui): docked chat mirror under the stage; log moves to Activity"
```

### Task 6: Notice board widget + show_notice plumbing + producer mapping

**Files:**
- Create: `gui/notice_board.py` (`NoticeBoard(QWidget)`, `MAX_NOTICES = 50`)
- Modify: `gui/window.py` (`_notice_sig = pyqtSignal(str, str, str)` → `_show_notice(self, title, text, kind)`; board placed top of right rail)
- Modify: `ui.py` (`JarvisUI.show_notice(title: str, text: str, kind: str = "info") -> None`)
- Modify: `main.py`, `core/tasks/desktop.py` (only the inventoried unprompted call sites pass `announce=True`-equivalent via existing `show_content` plumbing — builder records the exact call-site list in the commit body)
- Test: `tests/test_gui_notice.py` (offscreen widget tests)

**Interfaces:**
- Consumes: Task 5 rail slot; existing `show_content(title, text)` callers.
- Produces: `NoticeBoard.post(title: str, text: str, kind: str = "info") -> None` (newest first, cap 50 oldest dropped, unread rows carry `unread=True`), `NoticeBoard.count() -> int`, `NoticeBoard.acknowledge_all() -> None`; row click expands + acknowledges, dismiss control removes the row; `JarvisUI.show_notice` thread-safe entry point.

- [ ] **Step 1: Write the failing tests**

Pin: post 3 → count 3, first row unread; click-equivalent `acknowledge_all` → no unread; post 55 → count 50; empty board `count() == 0` and not raising; on-demand mapping helper (builder extracts the smallest testable predicate, e.g. `is_unprompted_delivery(title)` if call-site tagging needs it) returns False for task-detail opens.

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m unittest tests.test_gui_notice -v`
Expected: FAIL (module missing).

- [ ] **Step 3: Implement**

Widget per Interfaces (vermilion fill only on unread rows — vermilion reserved live/attention; read rows ink/ivory). Wire signal chain copying `_content_sig`. Inventory every `show_content` call site; tag only unprompted producers (task/routine completion, news/monitor pushes) to also post a notice; on-demand calls change nothing. Opening a content card whose title matches a live notice acknowledges it.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m unittest tests.test_gui_notice tests.test_gui_chat -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add gui/notice_board.py gui/window.py ui.py main.py core/tasks/desktop.py tests/test_gui_notice.py
git commit -m "feat(gui): notice board with lit-until-acknowledged rows"
```

### Task 7: Right-rail page stack, centre splitter pane, history slot, LOOK module wiring

**Files:**
- Modify: `gui/window.py` (right rail = fixed `NoticeBoard` top + `QStackedWidget` pages Activity/Systems/Windows/Network/Status/Tasks/History&Knowledge; `_center_split` pane kept below stage above chat dock hosting code-job/review/quiz content; `_fit_side_columns`/`_modules()`/connectors removed or reduced to page switching; LOOK module toggles hide nav item + page; History page = honest empty state + read-only memory index listing only if trivially safe via existing `memory_manager`)
- Test: `tests/test_gui_rail.py` (page-switch behaviour at achievable level per Task 4 note; LOOK-off hides page)

**Interfaces:**
- Consumes: Tasks 4–6 (nav rail, chat dock, notice board); existing `_show_code_job`/`_show_review`/quiz reveal paths unchanged in signature.
- Produces: `MainWindow.show_rail_page(name: str) -> None` with names `activity|systems|windows|network|status|tasks|history`; default page `activity` at startup.

- [ ] **Step 1: Write the failing tests**

Pin: default page is activity; `show_rail_page("tasks")` selects tasks page; unknown page name is a no-op (no raise); with the network module off via LOOK, `show_rail_page("network")` does not select it.

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m unittest tests.test_gui_rail -v`
Expected: FAIL (page API missing).

- [ ] **Step 3: Implement**

Move existing left-panel widgets into stack pages verbatim (same construction code, new parent); keep height-gating only as page-content behaviour if still needed. Keep the splitter pane and all three reveal paths working identically. History page: empty-state copy naming it as coming from the memory phase; list index keys only if the existing read API is sync-safe from the Qt thread (builder records the decision in the commit body).

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m unittest tests.test_gui_rail tests.test_gui_notice tests.test_gui_chat tests.test_gui_shell -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add gui/window.py gui/look.py tests/test_gui_rail.py
git commit -m "feat(gui): right-rail page stack and history slot; splitter pane kept"
```

### Task 8: Overlays and remaining surfaces restyle pass

**Files:**
- Modify: `gui/overlays.py`, `gui/providers_panel.py`, `gui/lock_screen.py`, `gui/widgets.py` (remaining custom-painted surfaces), `gui/window.py` (clipboard panel, footer, quiz/content restyle leftovers)
- Test: `tests/test_gui_hygiene.py` (hex audit + offscreen smoke construction of lock screen)

**Interfaces:**
- Consumes: Tasks 1–7 tokens/widgets.
- Produces: no surface outside the Playbill tokens; hex audit clean.

- [ ] **Step 1: Write the failing test**

Pin: scan `gui/*.py` for `#[0-9a-fA-F]{6}` literals outside `gui/theme.py` palette definitions and the Task 1 pinned test values; failures list file:line (builder records any justified paint-time exceptions with a comment at the site, per `style.py` painting rule — exceptions must read `C.` values, not literals). Lock screen constructs offscreen without raising.

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_gui_hygiene -v`
Expected: FAIL listing legacy literals.

- [ ] **Step 3: Implement**

Replace literals with `C` values and restyle custom paints to flat matte (no glow: remove shadow/blur paint paths in overlays/widgets where they exist). Keep every signal/slot and public method name unchanged.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests.test_gui_hygiene -v`
Expected: PASS (or only recorded justified exceptions).

- [ ] **Step 5: Commit**

```bash
git add gui/overlays.py gui/providers_panel.py gui/lock_screen.py gui/widgets.py gui/window.py tests/test_gui_hygiene.py
git commit -m "feat(gui): restyle overlays and remaining surfaces into Playbill world"
```

### Task 9: Finish — screenshot tool, visual verification, DESIGN.md

**Files:**
- Create: `tools/gui_shot.py` (offscreen: construct `JarvisUI`, `resize(W,H)`, `grab()` → PNG; args `out.png width height`, `QT_QPA_PLATFORM=offscreen` set by the tool itself before Qt import)
- Create: `DESIGN.md` (written from the built world per surface-brief FINISH line)
- Test: existing suites (below)

**Interfaces:**
- Consumes: Tasks 1–8 complete window.
- Produces: verified screenshots at 980×700, 820×580, 1400×900; `DESIGN.md` recording palette/type/components/signature moves as built.

- [ ] **Step 1: Write the failing check**

Run the screenshot tool before Task 8's restyle is complete is N/A — RED here is the hygiene/visual gate: `python tools/gui_shot.py` must exist and produce a non-empty PNG at 820×580 with no clipped chat input (asserted by inspecting the image, recorded in the commit body).

- [ ] **Step 2: Run it**

Run: `python tools/gui_shot.py shot-980.png 980 700`, `python tools/gui_shot.py shot-min.png 820 580`, `python tools/gui_shot.py shot-large.png 1400 900`
Expected: three PNGs; open and inspect each (clipping, overlap, caption legibility, notice-row contrast, accent coherence).

- [ ] **Step 3: Fix what the screenshots show; write DESIGN.md**

One fix commit per screenshot defect found (own logical changes). Write `DESIGN.md` from the built tokens/components (palette roles, type roles, signature moves, what was retired), recording the avatar head-model replacement as a deferred follow-up slice if the stage presentation did not already require it.

- [ ] **Step 4: Full verification**

Run: `python -m unittest discover -s tests -v`, `python -m providers._tests`, `python tools/test_window_control.py`, `python -m py_compile main.py ui.py gui/*.py core/approval.py`
Expected: all green (providers timing subtest may flake on this host — rerun once before concluding, per audit).

- [ ] **Step 5: Commit**

```bash
git add tools/gui_shot.py DESIGN.md
git commit -m "docs(gui): record built Playbill design system; screenshot verification"
```
