# Manager web app design

Type: grilling
Status: resolved
Blocked by: 03

## Question

How is the **Manager** web UI built for stage 1? Decide the frontend stack and build, how `firmware/engine.rs` is compiled to WebAssembly for the preview (one rendering code path with the stands), how the room plan and timeline from `editor/workbench.py` and `room_map.py` are ported, and how the 40C3 style guide, bundled fonts and `editor/studio.css` palette carry over. Must the Manager also work without internet access (e.g. no CDN assets)? Which stage-1 screens are needed: room plan, timeline, preview, stand assignment, Identify, Review release?

Stands are shown by **stand number** (MAC only in details, "renumbered" flagged), and **places** carry an editable **place name**; see [Manager server design](03-manager-server-design.md).

From [Stand ↔ Manager protocol](05-stand-manager-protocol.md): an approved release waits for its **start time** (at least 30 s), Identify reaches a stand within one 5 s poll, and the poll reports per-stand status (firmware, signal, free heap, clock estimate) the stand list can show.

## Answer

Decided in a grilling session on 18 Dec 2026.

### Stack and build

- **Plain HTML, CSS and JavaScript ES modules, no framework, no build step**, served as static files by Starlette next to a small JSON API. The room plan, cue strip and preview are canvas drawing. Rejected: Svelte/React with Vite (a Node toolchain for a few screens), HTMX (the heavy parts are canvas anyway).
- **Engine:** a two-stage `manager/Dockerfile`. Stage 1 (`rust:slim` + `wasm32-unknown-unknown`) compiles `firmware/engine.rs` with the same `rustc` flags as `editor/build-engine.sh`. The Python image only copies `engine.wasm`. No Rust at runtime and no wasm in Git.
- **One encoder, one renderer:** the browser sends the draft, the server builds PP01 with `show.image(preview=True)`, and the browser renders those bytes with the wasm `pp_color`. JavaScript never encodes shows.
- **Self-contained:** the Manager serves everything itself: Hack and Jersey 10 from `editor/fonts`, no CDN, no third-party requests. The `studio.css` palette (ink, paper, leaf, rule, lilac) becomes CSS variables. English UI, 40C3 style guide.
- **CSRF:** the API accepts changes only as `application/json` with the header `X-Manager: 1`, and sends no CORS headers. Another site can't make the browser send such a request, which matters because Basic-auth credentials are sent automatically.

### Screens (one page, four tabs)

Stage-2 controls (Test on device, brightness, firmware, Restore previous) are absent, not greyed out.

1. **Room:** the plan canvas from `room_map.py` (0–1 coordinates, grid, drag to move, select, add places, include/exclude). A side panel shows the **place name** (editable), the assigned **stand** picked by **stand number**, and **Identify** for that stand. Assigning a stand that's already at another place **moves** it and leaves the old place unassigned, with a notice. A broken stand is swapped by picking the new stand for the same place, which keeps its identity and place name. **Draft / Live** switch: Draft previews the timeline being edited; Live renders the current **release** at the current Manager time.
2. **Timeline:** the cue strip and cue editor from `workbench.py` (Solid/Fade/Pulse, duration, travel, width, two colours), and play/pause/scrub with the preview on the room plan. Each colour uses the native colour picker for RGB plus a separate **white slider (0–100 %)**, with the hex shown. The fourth byte drives the white LED.
3. **Stands:** stand number (with a "renumbered" badge); place (number and place name); what it plays (release N, offline animation, waiting for start); last seen; network (40C3 or **test network**) and address families; signal; free heap; clock offset and ppm; firmware. MAC and boot ID go in an expandable details row, with **Identify** per row. Problems sort first: not seen, refused, renumbered. The list refreshes every 2 s with a plain fetch (no WebSockets or server-sent events). **This tab and Identify are designed for a phone**; Room and Timeline are laptop-first.
4. **Release:** review lists every included place with its stand and the stand's state (seen within 30 s / not seen / unassigned). Only **unassigned places or a stand assigned twice** block approval; a stand not seen recently collects the release on its next poll. After approval: "Release N starts in 0:25", then "playing", plus how many stands have picked it up (from the revision each stand stores). Then the release history.

### Draft handling

- **Autosave** every edit (debounced about 500 ms); no Save button. A draft version number makes a stale write from a second tab or phone get 409, and that page reloads the draft with a notice.
- **"Reset draft to current release"** (with a confirm) copies the current release's places, assignments, place names and cues back into the draft.

### Stands are never forgotten (stage 1)

No "forget stand": a dead stand stays at the end of the list as not seen, and its **stand number** stays reserved, so a sticker never points at two stands.

### No import from the GTK app

The GTK app wasn't in use yet, so there are no projects or releases to move. The Manager starts empty.
