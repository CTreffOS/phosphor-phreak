# 07: Web shell and the Stands tab with Identify

Spec: [venue mode, stage 1](../../venue-mode/spec.md) (Manager web app; user stories 30–40).

**What to build:** the operator opens the **Manager** in a browser, sees the four-tab page in the 40C3 style, and on the Stands tab (designed for a phone) watches every **stand** live and presses Identify; the stand gets the raised counter on its next poll.

**Blocked by:** 03 (Manager answers signed stand polls).

**Status:** resolved

- [x] Static files served by Starlette: plain HTML, CSS, ES modules, no framework, no build step, no third-party requests; Hack and Jersey 10 from the editor's fonts; studio palette as CSS variables; English UI
- [x] Four tabs (Room, Timeline, Stands, Release); tabs not built yet may be empty
- [x] Stand list API and tab: stand number with a renumbered badge, place number and place name, what it plays (release N / offline animation / waiting for start), last seen, network and address families, signal, free heap, clock offset and ppm, firmware; MAC and boot ID in an expandable row
- [x] Problems first (not seen, refused, renumbered); refresh every 2 s with a plain fetch; dead stands stay listed as not seen
- [x] Identify per row raises that stand's counter (JSON + `X-Manager: 1`)
- [x] Tests through the test client for the stand list and Identify APIs; the page checked by hand in a browser at phone width

## Comments

**2026-12-19, implementation notes.**

- **Page:** `manager/static/` (`index.html`, `manager.css`, `app.js`, `stands.js`, `api.js`) is served at `/` and `/static/`, and the editor's fonts are served at `/fonts/`. The tabs follow the URL hash (`#stands`), and the page opens on Room. Room, Timeline and Release are empty panels for tickets 08–10. The palette and font roles copy `editor/studio.css`: an ink mast with Jersey 10, Hack on paper, leaf for buttons, and lilac for problems. The 40C3 style guide page lists the same colours and fonts but no layout rules.
- **`GET /api/stands`** → `{now, stands: [...]}`. `now` is Manager time, so the page can work out "seen N s ago". Each stand has:
  - number, friendly `name` (`stand_name`, which closes ticket 03's hand-off), renumbered, `problem`, MAC, boot ID;
  - `place` {number, name}, `plays`: `{"release": N}`, `"waiting for start"`, `"offline animation"`, or `null` before its first poll;
  - `state` (seen / not seen / refused), last seen, firmware, build;
  - from the latest poll, which is kept in memory only: network, ipv4, ipv6_global, rssi, free_heap, clock.
  Problems come first (not seen, refused, renumbered), and each part is sorted by stand number.
- **Place:** the place comes from the release the stand reports playing. A stand that is waiting for its start time shows its place in the stored release. The draft never gives a place, because only an approved release changes the room (story 29). A stand that plays nothing has no place.
- **"Waiting for start"** means the stand reported that nothing is playing while it holds a release that gives it a place and starts after that poll. The list always describes the stand as of its latest poll; it doesn't predict the switch.
- **Refused:** the Manager remembers in memory when each known MAC's latest poll was refused, either for a bad signature or a replay. A stand counts as refused only while it isn't seen and the refusal is less than 30 s old. Anyone can post to `/stand/` with a known MAC, so junk can't flag a stand that is polling. A stand refused long ago that has been silent since shows as not seen.
- **Identify:** `POST /api/stands/{mac}/identify` with a JSON body and `X-Manager: 1` → `{identify}`. It returns 404 for an unknown MAC. The stand gets the counter in its next poll response.
- **Page behaviour:** one fetch loop, every 2 s, runs only while the Stands tab is shown, plus one fetch as soon as the browser tab is visible again. Cards are rebuilt on each refresh, but open details, a recent "Sent" on Identify and keyboard focus all survive. All text goes in through `textContent`.
- **Tests:** `tests/test_manager_stands.py` drives the stand list, Identify and the page through the test client. Ticket 03's two tests that read `app.state.polls` now go through `/api/stands`, and `app.state.polls` is gone.
- **Checked by hand:** the page in headless Chromium at 390 px wide, against a running Manager seeded with stands in every state:
  - no console errors, and only requests to the Manager itself;
  - tabs work by click and arrow keys, and polling stops off the Stands tab;
  - Identify turns to "Sent", and details and focus survive a refresh.
- **Not verified:** Docker isn't available here. The image now also copies `editor/stand_name.py`, `editor/fonts/` and `manager/static/`; `.dockerignore` lets them through. Build it once on the VPS.

**2026-12-19, after review.** Fixed:
- place from the release the stand plays, not the newest release or the draft;
- no "waiting" without a place;
- refusals can't flag a stand that is seen, and they expire;
- a visible "Stand" label next to the number;
- friendly names;
- a server-side `problem` flag, instead of the page repeating the rule;
- a single refresh loop;
- focus kept across refreshes;
- the round-trip row removed, and plainer wording.
