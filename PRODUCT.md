# Product

<!-- impeccable:product-schema 1 -->

## Platform

desktop (PyQt6; Windows primary in this workspace, macOS/Linux supported by the same codebase)

## Users

The owner, seated at their desk, talking to JARVIS by voice. The window is open in front of them while they work and talk; they glance at it rather than operating it like a dashboard.

## Product Purpose

A voice-first AI assistant embodied in a desktop window: the user talks, the avatar visibly talks back, the user can also type to the AI in a chat surface, JARVIS puts notices on a notice board to reach the user (news headlines, alerts, routine output), and JARVIS can act on the computer and report back. Success is a window the owner wants open all day: the avatar talking is the main scene, chat and notices are first-class, and everything else supports those.

## Positioning

Repo-evident mechanism (confirmed in its mechanics by the owner’s answers, wording not separately approved): a live voice conversation with a visible embodied avatar, joined to real computer control and proactive notices on the same surface — the assistant is present in the room, not a chat page that happens to have a microphone.

## Operating Context

- Primary scene: owner at a desk in a lit room, speaking aloud, glancing at the window between other work on the same machine.
- Secondary scenes that must keep working after the redesign: typed chat input, watching JARVIS act on the computer (tasks, files, browser, windows), setup/configuration drawers, providers/plugins settings, camera/video/quiz content, lock screen, clipboard panel.
- Existing surfaces today (function inventory only; the look is being replaced): header with state/clock, left SYSTEMS/WINDOWS/NETWORK/STATUS/TASKS panels, centre HUD/camera/video stack over content and quiz panels, right communications log and command input, SETUP/CONTROLS drawers, providers panel, lock screen, clipboard panel (`gui/window.py`, `gui/hud.py`, `gui/overlays.py`, `gui/widgets.py`, `gui/providers_panel.py`, `gui/lock_screen.py`).

## Capabilities and Constraints

- All existing product function must survive the redesign: voice session and states, avatar/HUD centrepiece behaviour, chat/command input, communications log, notices/routines output, tasks, content/quiz/video/camera, drawers, settings, lock screen, clipboard.
- New surfaces the owner asked for: history & knowledge, a proper chat-with-AI place, and a notice board where JARVIS reaches the user unprompted (e.g. “fetch me today’s news” → “Major headline on your screen, sir”). Backends for history/knowledge are roadmap items (Phase 4 in `docs/AUDIT.md`), not built yet; the redesign must leave them a home without inventing capabilities.
- Project rules that bind any new look (`AGENTS.md`): widgets are created/changed only on the Qt thread (`gui/` package, `ui.py` re-exports); colours come from the single `C` palette in `gui/theme.py` and stylesheets use only its hex values so the live re-theme keeps working (the values themselves may be recreated); fonts come from `gui/style.py` helpers (`hud_font`/`mono_font`/`px_font`), never hard-coded families (the families may be recreated there); cross-thread UI changes go through `pyqtSignal` + thin `JarvisUI` methods.
- Version/name single source of truth stays `APP_VERSION` in `gui/theme.py`.

## Brand Commitments

- Full recreation, in the owner’s words: “we would recreate everything in our way. avatar and all would be redesigned by us.” Identity, layout, and the avatar centrepiece are all open; only product function is conserved.
- The avatar talking is the main scene of the window.

## Evidence on Hand

- Real code and tokens: `gui/theme.py` (palette, live accent re-derivation), `gui/style.py` (type helpers, button/scroll styles, chamfer shapes), `gui/hud.py` (avatar/reactor centrepiece), `gui/window.py` (layout), `docs/AUDIT.md` (architecture and Phase 1–5 plan).
- No PRODUCT.md or DESIGN.md existed before this file. No screenshots/GIFs of the running window are committed in the repo; none may be invented as evidence.
- Profile/demo assets referenced by the app (`face.png` avatar path) are user-supplied/runtime, not committed evidence.

## Product Principles

1. The avatar talking is the show; chrome exists to support it.
2. Talking to JARVIS happens in two equal voices: spoken, and typed chat.
3. The notice board is how JARVIS reaches the owner unprompted; notices must be glanceable and dismissible.
4. History and knowledge are the owner’s memory made visible, not a settings page.
5. At a desk, mid-conversation: legibility and calm win over density and decoration.

## Open Decisions

- The replacement visual world itself (direction round next; nothing pinned yet beyond full recreation).
- Which existing panels retire, merge, or move in the new layout.
- Accessibility requirements: not yet established — record a decision before build if the new world needs one.
