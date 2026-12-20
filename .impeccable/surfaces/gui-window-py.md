---
version: 1
slug: "gui-window-py"
primary_target: "gui/window.py"
related_targets: []
---

# Surface brief — gui/window.py (Mark-LVIII desktop window)

Scope: the whole desktop window (`gui/window.py` shell plus `gui/hud.py`, `gui/widgets.py`, `gui/overlays.py`, `gui/providers_panel.py`, `gui/lock_screen.py`, `gui/theme.py`, `gui/style.py`). Mode: Operate.
Audience/job: the owner at their desk talking by voice; glanceable status, avatar talking as the main scene, typed chat, notices, tasks and computer-control reporting around it. Constraints: `AGENTS.md` gui rules (Qt-thread widgets, signal + `JarvisUI` plumbing, single `C` palette, `gui/style.py` font helpers, no new deps). Product truth: `PRODUCT.md`.

## Direction contract

THESIS: A stage programme for a conversation already in progress — the avatar on stage talking, everything else programme notes around it; refuses the category-default arrangement (near-black cyan neon triple-panel HUD deck) the current window ships.
OWN-WORLD: Ink-black stage ground, warm ivory type, brass hairline rules, vermilion reserved for live/attention only; condensed sans display, serif-italic caption/headlines, mono numbers; flat matte panels, no glow.
STORY: The owner understands at a glance who is speaking and what state JARVIS is in, believes notices are worth opening because changed ones stay lit until acknowledged, and acts by talking or typing in the docked chat.
FIRST VIEWPORT: Masthead (name, now-speaking state, clock) on top; left nav rail; centre stage with the talking avatar and a caption line directly beneath it, chat transcript and input docked below the stage; right rail with the notice board over an Activity/History tab. Primary action (talk/type) sits in the chat dock under the avatar.
FORM: Grounded candidate 4 of 7 in the owner's ordered list (assigned by concept-seed roll, operate mode); seed:ebe93435a0c6199b. Raises carried in: one-message notice bands re-signed in place (wayfinding), changed rows hold alert colour until noticed (boarding-pass board), lines settle in place with fixed columns (split-flap), urgency as fill level (labanotation).
FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance

Unresolved by design: exact hex tuning and family stacks (builder, within `theme.py`/`style.py`); avatar head-model replacement phasing (stage presentation first); history/knowledge backend (Phase 4).
