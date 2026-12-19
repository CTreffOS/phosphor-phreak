# 08: Room tab

Spec: [venue mode, stage 1](../../venue-mode/spec.md) (Manager web app: Room; Draft handling; user stories 3–12).

**What to build:** the operator lays out **places** on the room plan, names them, assigns **stands** by **stand number**, and identifies a stand from the side panel; every edit autosaves to the **draft**.

**Blocked by:** 04 (An approved release reaches stands through the poll), 07 (Web shell and the Stands tab with Identify).

**Status:** resolved

- [x] Canvas plan with grid and 0–1 coordinates (ported from the GTK room map): select, drag to move, add places, include/exclude
- [x] Side panel: editable **place name**, assigned stand picked by stand number, Identify for that stand
- [x] Assigning a stand that's at another place moves it, leaves the old place unassigned, and shows a notice; swapping a stand keeps the place's identity and name
- [x] Autosave debounced about 500 ms; a 409 reloads the draft with a notice
- [x] "Reset draft to current release" with a confirm
- [x] API rules covered by test-client tests; the canvas checked by hand in a browser

## Comments

**2026-12-19, implementation notes.**

- **Where the rules live:** the room's edit rules run in the browser (`manager/static/room.js`). The Manager stores whatever valid draft it gets, and the review and approval (ticket 04) still block an unassigned place or a stand at two places. The rules are:
  - assigning a stand that sits at another place moves it, and the old place loses its stand with a notice;
  - a swap changes only the stand, so the place keeps its number and name;
  - places are added, never deleted, only excluded, so their numbers stay stable.
- **Plan:** the geometry and grid copy `editor/room_map.py`: margins 52/58/100/103, a pick radius of 24 px, ties going to the lower place, and the same instrument colours. A new place goes where `plan.extend()` would put it, up to 255 places.
  - Each place shows its stand ("Stand 3"). An included place with no stand gets a lilac ring and "no stand".
  - The selected place moves by drag, or by arrow keys once the plan has focus (Shift for 5×).
- **Side panel:** a place picker, the place name (40 characters), "Included in the show", and a stand picker with "Stand N · friendly name (at place M)". A number no stand holds stays as "Stand N (not known)". Identify works for the assigned stand.
  - The stand list loads when the tab opens. A stand provisioned while the tab is open appears after switching tabs.
- **Draft (`manager/static/draft.js`, shared with ticket 09's Timeline):**
  - Edits save 500 ms after the last change, one save at a time; an unreachable Manager is retried every 5 s.
  - A 409 or a refused edit (400) reloads the draft from the server with a notice, so the page never differs from the server unnoticed. A late answer about a draft that has since been replaced, by a reset for example, is ignored.
  - Leaving with an unsaved edit asks first. A phone switching apps sends the edit with `keepalive` if it fits in 64 KiB.
  - Reset asks for a confirm.
- **Notices** name their source, so the Stands refresh only clears its own, and they have a Dismiss button.
- **Tests:** `tests/test_manager_room.py` pins the API rules the page relies on: 255 places at most, and an excluded place keeps its name and stand. `test_manager_releases.py` now also checks that a 409 carries the current draft. These passed without server changes, since ticket 04 built the API.
- **Checked by hand** in headless Chromium at desktop width and at 390 px:
  - add, name, move with a notice, a swap keeping the name, include/exclude;
  - drag (100/40 px gives exactly that), click then arrow keys;
  - a stale edit reloads, a refused name reloads;
  - Identify; reset cancelled, confirmed, and without a release;
  - Dismiss by keyboard.

**2026-12-19, after review.** Fixed:
- a late save answer stamping an old version onto a reset draft;
- an edit made during a save being lost when the page closes;
- a 400 leaving the page out of step with the server;
- a 409 without a draft in its body breaking the page;
- Add place before the draft loaded;
- a drag continuing over a reloaded draft;
- the canvas not taking focus on click;
- the pick tie-break;
- the notice not being dismissable by keyboard;
- load errors blaming the draft.

Also: named canvas colours, and shared helpers for the place label, clamping and "which place holds stand N".
