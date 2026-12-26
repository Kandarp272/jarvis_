# Veridic 1.0 — Desktop Experience Design System

The animated `HoloAvatar` (MediaPipe canonical face mesh rendered in software via `QPainter`) remains the primary visual identity of the native PyQt6 application. The surrounding desktop interface follows a calm, minimalist design language inspired by macOS, Apple Intelligence, ChatGPT Desktop, Raycast, and Linear — with zero hardcoded hex literals outside `gui/theme.py` and `gui/style.py`, zero network asset dependencies, and full preservation of existing AI, voice, lip-sync, media, memory, plugin, and security workflows.

## Architecture & Key Modules

| Module | Role |
| --- | --- |
| `gui/theme.py` | Centralized dark/light semantic tokens (`C`), spacing/radius constants, `set_appearance`, `apply_ui_accent`, `retheme_all_widgets`, and `is_light`. |
| `gui/style.py` | Typography stacks (`Inter` / `Segoe UI Variable` / `Segoe UI`; `JetBrains Mono` / `Cascadia Code` / `Consolas`), font helpers, and reusable Qt stylesheet builders (`btn_css`, `input_css`, `combo_css`, `slider_css`, `scroll_css`). |
| `gui/icons.py` | Unified local outline icon library (1.6 px stroke, rounded caps/joins) painted via `QPainter` across 14–24 px without emoji glyphs or external SVGs. |
| `gui/animations.py` | Motion duration tokens (`DUR_SIDEBAR`, `DUR_AVATAR`, `DUR_VOICE`, etc.), reduced-motion detection (`LOOK.motion`), and interruptible `animate_variant()`. |
| `gui/hud.py` | Borderless `StageWell` and `HudCanvas` hosting the single `HoloAvatar`, responsive height scaling, duplicate-free `show_caption` control, restrained bar-pill waveform for `LISTENING`/`SPEAKING`, minimal 3-dot pulse for `THINKING`/`PROCESSING`, and smart idle paint throttling. |
| `gui/message.py` | Safe Markdown rendering (`MarkdownNoHTML`, blocked resource loading, stripped `<img>`), rounded `CodeCard` container with language bar, `Copy`→`Copied` feedback, and palette-driven `CodeHighlighter`. |
| `gui/workspace.py` | `Sidebar` (brand mark, collapse button, rounded nav items, collapsible Diagnostics, recent slot, dynamic profile/engine footer), `ComposerFrame` & `ComposerInput`, `PillActionButton`, `ModernPanel`, `VoiceControlDock`, `CommandPalette` (Ctrl+K), and full macOS System Settings–style `SettingsDialog`. |
| `gui/widgets.py` | `StatusPill` (content-fitted centered state pill), `ChatLogWidget` (ChatGPT-style user bubbles, clean assistant prose, streaming `_partial`, painted circular scroll-to-bottom button), `IconButton`, `NoticeBellButton`, `HoloPanel`, and modernized dashboard/task/routine rows. |
| `gui/window.py` | `MainWindow` shell integrating sidebar, 56 px top bar, capture indicator pill, avatar/media stack, conversation transcript, contextual floating composer, immersive voice mode, floating mini-assistant (with pin & optional text input), vertical coding-task timeline, actionable error recovery, and overlays. |
| `gui/overlays.py`, `gui/providers_panel.py`, `gui/look.py`, `gui/notice_board.py`, `gui/attendance_panel.py`, `gui/lock_screen.py` | Modernized rounded surfaces (`14–18 px`), sentence-case headers, token-driven colours, no emoji UI chrome, and full light/dark support. |

## Design Tokens

| Role | Token | Dark | Light |
| --- | --- | --- | --- |
| Workspace background | `C.BG` | `#101012` | `#fafafa` |
| Sidebar background | `C.PANEL` | `#171719` | `#f1f1f3` |
| Primary surface | `C.PANEL2` | `#1c1c1f` | `#ffffff` |
| Elevated card | `C.CARD_BG` | `#242427` | `#f7f7f8` |
| Hover surface | `C.HOVER` | `#2b2b2f` | `#ebebee` |
| Selected surface | `C.SELECTED` | `#303034` | `#e5e5e9` |
| Composer background | `C.BAR_BG` | `#222225` | `#ffffff` |
| Code block background | `C.CODE_BG` | `#141417` | `#f4f4f6` |
| Primary text | `C.TEXT` | `#f5f5f7` | `#171719` |
| Secondary text | `C.TEXT_MED` | `#a1a1aa` | `#52525b` |
| Muted text | `C.MUTED` | `#92929c` | `#666670` |
| Subtle border | `C.BORDER` | `#303034` | `#e4e4e7` |
| Strong border | `C.BORDER_A` | `#414147` | `#d4d4d8` |
| Primary accent | `C.PRI` | `#b7c9e8` | `#42689d` |
| Avatar highlight | `C.AVATAR_HI` | `#dde9ff` | `#355f99` |
| Avatar secondary | `C.AVATAR_SEC` | `#91a9cf` | `#587bad` |
| Success | `C.GREEN` | `#63c99a` | `#22714c` |
| Warning | `C.AMB` | `#e6b96d` | `#885b10` |
| Error | `C.RED` | `#f17d83` | `#a53c44` |

Contrast verification (`tests/test_gui_redesign.py`): `TEXT`, `TEXT_MED`, and `MUTED` all maintain ≥ 4.5:1 contrast across `BG`, `PANEL`, `PANEL2`, and `CARD_BG` in both dark and light appearances.

### Spacing & Radii
- Spacing grid: 4, 8, 12, 16, 20, 24, 32, 40, 48, 64 px (`theme.SPACE`).
- Radii: small buttons `8 px`, navigation items `10 px`, cards/panels `14 px`, dialogs/overlays `18–20 px`, composer/voice dock `24–28 px`.

### Typography
- Sans: `Inter`, `Segoe UI Variable`, `Segoe UI`, `SF Pro Display`, `Helvetica Neue`, `Noto Sans`, `DejaVu Sans`.
- Mono: `JetBrains Mono`, `Cascadia Code`, `Consolas`, `SF Mono`, `Menlo`, `DejaVu Sans Mono`, `Courier New`.
- Hierarchy: Greeting `32 px` (500), Page title `22–24 px` (600), Section title `14–17 px` (600), Conversation text `15 px` (400), Sidebar nav `14 px` (500), Buttons `13–14 px` (500), Secondary labels `12–13 px`, Metadata `11–12 px`.

## Avatar Preservation & Lip-Sync Pipeline

1. **Unchanged Geometry & Animation**: `core/avatar_mesh.py` and `core/face_model.obj` are untouched. `HoloAvatar` retains all vertex/normal/jaw/brow/lip rigs, saccades, gaze biases, `glance()`, blinking, and expression dynamics.
2. **Rendering Performance**: `core/avatar.py` caches the radial ambient aura as an opaque pre-blended `QPixmap` (tuned delicately for light mode vs dark mode) and reuses a single 3-vertex `QPolygonF` with `drawConvexPolygon`. Micro-benchmark (offscreen): aura blit dropped from ~30 ms to **0.34 ms**, total `HoloAvatar.paint()` dropped from **65.02 ms** to **~32–45 ms**.
3. **Real-Time Lip Sync**: `main.py` continues to run `_pcm_visemes()` + `VisemeStream.frames()` + `push_visemes(frames, hop, at)`. `HudCanvas._step()` continues running every 16 ms to consume every elapsed frame (`v_seq`) even during idle paint throttling (stride 8 while idle, 4 while listening, 2 while speaking/blinking/processing). Interruptions and leaving `SPEAKING` immediately clear `_visemes` and `_vis_i`.
4. **Duplicate-Free Captions**: `HudCanvas.show_caption` is disabled while the conversation transcript is visible (`normal and active`) so streaming text appears once in the transcript, and enabled in Home, Voice, and Floating modes so synchronized captions appear directly below the avatar.
5. **Responsive Target Heights**:
   - Home: `270–340 px`
   - Active conversation: `116–152 px`
   - Immersive voice mode: `340–460 px`
   - Floating assistant: `140–190 px`
6. **Single Shared Instance**: Normal, conversation, voice, floating, and media views share one `MainWindow`, one `HudCanvas`, and one `HoloAvatar`.

## Measured Performance (`tools/desktop_capture.py --profile`)

| Metric | Before | After | Change |
| --- | --- | --- | --- |
| Idle CPU (% of 1 core, offscreen) | `44.8%` (13.0 paints/s) | `32.4%` (8.4 paints/s) | **-28%** |
| Speaking CPU (% of 1 core, offscreen) | `76.5%` (29.4 paints/s) | `69.5%` (28.2 paints/s) | **-9%** |
| Memory RSS | `116.2 MiB` | `102.5 MiB` | **-11.8%** |
| Widget/timer count (30 voice+float cycles) | `(285, 10)` → `(285, 10)` | `(318, 10)` → `(318, 10)` | **0 leaks** |

## Keyboard Shortcuts

| Shortcut | Action |
| --- | --- |
| `Ctrl+N` | New conversation |
| `Ctrl+B` | Collapse or expand sidebar |
| `Ctrl+K` | Open Raycast-style command palette |
| `Ctrl+,` | Open Settings dialog |
| `Ctrl+Shift+Space` | Toggle floating mini-assistant |
| `Ctrl+M` or `F4` | Toggle microphone mute |
| `F11` | Toggle fullscreen |
| `Escape` | Dismiss overlay/dialog or interrupt assistant |
| `Enter` / `Shift+Enter` | Send message / insert newline |

Optional `ui_shortcuts` config entries (`search`, `sidebar`, `new`, `settings`, `mute`, `float`) continue to customize or disable bindings safely.

## Running & Verification

```powershell
# Launch desktop assistant
python main.py

# Run GUI test suite (70 tests)
python -m pytest tests/test_gui_caption.py tests/test_gui_chat.py tests/test_gui_hygiene.py tests/test_gui_look.py tests/test_gui_notice.py tests/test_gui_rail.py tests/test_gui_shell.py tests/test_gui_tokens.py tests/test_desktop_workspace.py tests/test_gui_redesign.py -v

# Capture screenshots across viewports & states
python tools/desktop_capture.py

# Profile idle/speaking CPU, memory, and 30-cycle transition leaks
python tools/desktop_capture.py --profile
```

## Known Limitations & Unverified Scenarios

- Offscreen Qt captures omit native Windows OS window chrome (title bar, drop shadow, snapping) and live hardware DPI scaling (`125%` / `150%` / `200%`).
- Live microphone input, speaker playback, real Gemini Live audio latency, webcam streaming, and multi-monitor floating position recovery require interactive verification on target hardware with active credentials.
- No PyInstaller `.spec` file exists in this checkout; all new assets are pure Python (`gui/icons.py`, `gui/animations.py`, `core/face_model.obj`) and require no extra bundled binary resources or runtime internet access.
- Five unrelated pre-existing non-GUI tests fail in the baseline suite (`tests/screen_agent/test_desktop_fixes.py`, `tests/screen_agent/test_executor.py`, `tests/test_approval.py`, `tests/test_classroom_attendance.py`); they were left untouched.
