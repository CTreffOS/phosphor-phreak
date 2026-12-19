# 09: Timeline tab with the wasm preview

Spec: [venue mode, stage 1](../../venue-mode/spec.md) (Manager web app: Timeline, engine; Manager deploy).

**What to build:** the operator edits the cue sequence and plays, pauses and scrubs it with a preview on the room plan, rendered in the browser by `engine.rs` compiled to WebAssembly from PP01 the server builds; the Draft/Live switch shows what's being edited or what plays now.

**Blocked by:** 06 (Manager container and deploy), 08 (Room tab).

**Status:** resolved

- [x] Dockerfile gains a Rust stage compiling the engine to `wasm32-unknown-unknown` with the same flags as the native build; the Python image copies only the wasm; no wasm in Git (a local build script for development)
- [x] Preview endpoint: draft in, PP01 out via `show.image(preview=True)`; JavaScript never encodes shows
- [x] Cue strip and editor (Solid/Fade/Pulse, duration, travel, width, two colours); each colour has the native RGB picker, a white slider 0–100 % and the hex shown; the RGBW fourth byte preserved
- [x] Play/pause/scrub with the preview on the room plan
- [x] Draft/Live switch: Live renders the current **release** at the current Manager time
- [x] Test-client test for the preview endpoint; preview checked by hand in a browser against the native renderer

## Comments

**2026-12-19, implementation notes.**

- **Engine as wasm:** `editor/build-engine.sh` now takes extra rustc arguments, so the wasm build is the native build plus `--target wasm32-unknown-unknown`. The Dockerfile's `engine` stage runs that script; the Python stage copies only `engine.wasm`. `manager/build-wasm.sh` builds it locally into `manager/static/` (ignored by Git and kept out of the Docker context). The module needs no imports and exports `memory`, `pp_color` and `pp_length`. The engine allocates nothing, so the page grows its own memory page for the image and the output.
  - **Not done here:** no Docker on this machine, so the image itself wasn't built. `tests/test_manager_deploy.py` checks the Dockerfile and ignore files, and the same script built the wasm locally.
- **API:**
  - `POST /api/preview` takes `{places, cues}` (the draft the page holds, saved or not) and returns PP01 from `show.image(preview=True)` as `application/octet-stream`. It stores nothing. With no included place, it uses `preview_image(cues)` so the cue strip still plays. An invalid draft gets 400.
  - `GET /api/live` returns `{now, playing, next}`. Each release has its revision, start time, base64 PP01 and its own copy of the places. `next` is a release that is approved but hasn't started yet.
- **Page (`timeline.js`, `engine.js`, `plan.js`):**
  - The plan's geometry and grid moved from `room.js` to `plan.js`, shared by both tabs.
  - Each place is lit the way its stand would be: the page looks up its MAC in the PP01 place table (in a draft preview, the place number) and passes the image's x/y bytes to `pp_color`. The white LED is mixed in as in `Renderer.rgb`. Excluded places stay dark.
  - **Draft view:** Play/Pause, a scrub slider, and a click on the cue strip selects that cue and seeks to it. Edits ask for a new preview 150 ms later.
  - **Live view:** the clock is offset from `/api/live` (the midpoint of the request), refreshed every 5 s. A pending release takes over at its start time, with "release N starts in m:ss" until then. Play and scrub are disabled.
  - **Cue editor:** Add (copies the selected cue), Remove, Earlier and Later; effect, duration, travel and width (travel and width only for Pulse); two colours (the second hidden for Solid but kept). Each colour has a native RGB picker, a white slider from 0 to 100 % and the RGBW hex. The picker never touches the white byte; only the slider rewrites it. An out-of-range number is marked, not saved, and restored on leaving the field.
- **Tests:** `tests/test_manager_timeline.py` reads the preview and Live images through the native engine (`libphosphor.so`): colours with the white byte, loop length, an empty room, the draft left alone, a 400, and Live before, at and between releases. The no-third-party-requests check now scans only `.html`, `.js` and `.css`, since a built `engine.wasm` is binary.
- **Checked by hand** in headless Chromium over CDP, against a Manager with 3 stands and a release:
  - **wasm against native:** `pp_color` on the same PP01 gave 0 mismatches over 11,124 samples (x, y and time). The canvas pixel at each place equals the engine's colour at 0.5, 2 and 5 s.
  - **Controls:** play, pause, scrub and a strip click; the edits saved; an RGB pick kept the white byte (`0000ff40` → `12ab3440`); the slider gave `…80` for 50 %; an invalid duration was refused, then restored; Solid hides travel, width and the second colour; Add, Earlier and Remove.
  - **Live:** "release 1 … release 2 starts in 0:31" counted down, then switched to release 2 at 0.0 s on release 1's loop end.
  - **Layout:** desktop width and 390 px; the Room tab still drags and saves after the `plan.js` move.
- The Room tab's own Draft/Live switch (spec, Room) isn't part of this ticket. The switch is on the Timeline's preview plan.

**2026-12-19, after review.**

Fixed:
- **One loop length.** Every cue length, total, strip block and strip click now rounds the way `show.py` does (half to even, in tenths). A 0.25 s cue reads 0.2 s, which is what the engine plays.
- **Shared code:**
  - one `checked_draft()` for saving and previewing a draft;
  - one `plan.drawPlace()` for both tabs (their label offsets had already drifted apart).
- **Colour controls** are found by class, not by position.
- **Play label:** the disabled Play button no longer reads "Pause" in the Live view.
- **Tests:**
  - the timeline test binds the engine with declared ctypes types, as `show.Renderer` does;
  - the no-third-party check skips only `.wasm`;
  - a preview without `X-Manager` is refused.
- **Comments** cross-reference the PP01 layout the page reads.

Re-checked in Chromium, each run in a new browser: a cue at 0.25 s; play, pause, scrub and edits; the pixels at each place (they match); wasm against native (0 mismatches in 11,124 samples); the Room tab's drag.
- The earlier one-off "Play didn't register" came from the test driver. It had reattached to an older browser, where a same-URL navigation changed only the hash and didn't reload the page.

Left as is:
- Live's clock is the midpoint of each 5 s request, unfiltered; that's good enough for a preview.
- The strip shows the previous preview's colours for about 150 ms after an edit.
- In Live, the strip shows the draft's cues, because it's the editor.

**Open:** the spec lists a Draft/Live preview under the Room tab, and no ticket covers it. The Timeline's switch meets story 17 ("a Draft/Live switch on the room plan"); is that enough?
