# 10: Release tab

Spec: [venue mode, stage 1](../../venue-mode/spec.md) (Manager web app: Release; user stories 21–29).

**What to build:** the operator reviews the **draft**, approves it, watches "Release N starts in 0:25" turn into "playing" with how many **stands** have picked it up, and reads the release history.

**Blocked by:** 04 (An approved release reaches stands through the poll), 07 (Web shell and the Stands tab with Identify).

**Status:** ready-for-agent

- [x] Review lists every included place with its stand and the stand's state; approve disabled with the reason when an included place is unassigned or a stand is assigned twice
- [x] After approval: countdown to the **start time**, then "playing"; count of stands whose stored revision is the new release
- [x] Release history
- [x] Stage 2 controls absent
- [x] Any new API covered by test-client tests; the tab checked by hand in a browser

## Comments

**2026-12-19, implementation notes.**

- **API:** `GET /api/release/status` returns `{now, release, playing, picked_up, stands}`. `release` is the newest release (revision, approval and start time), `playing` the revision that plays now, and `picked_up` how many of the `stands` holding a stand number report the newest release as stored. Stands without a place count too, since every stand receives the release. Review, approve and history (`/api/releases`) came with ticket 04.
- **Page (`release.js`):** refreshes status and review every 2 s; the history is read again only when the newest revision changes, and redrawn when a release's tag changes (Pending, Playing, Replaced).
  - **Status:** "Release N starts in m:ss. Until then, release M plays." (or the offline animation), then "Release N playing since hh:mm:ss", with "k of n stands picked up release N". The countdown ticks every 250 ms on the Manager's clock, estimated from the midpoint of the request.
  - **Review:** each included place with its stand and "seen", "not seen in 30 s" or "No stand"; the Manager's problems listed under it, and Approve disabled (described by that list) while there are any. Approve sends the reviewed draft version; a 409 or 422 shows as a notice and the review is read again.
  - **History:** each release with approval and start time, its places and cues counted, and its places and stands in a closed `<details>`.
  - No stage 2 controls (Restore, Test, firmware).
- **Tests:** `ReleaseStatus` in `tests/test_manager_releases.py`: no release, pending then playing, a pending release over a playing one, the pick-up count (stands without a place included), and a stand storing an older release not counted.
- **Checked by hand** in headless Chromium (Playwright) against a Manager with 3 simulated stands, one of which never stores releases: an unassigned place and a stand assigned twice each disabled Approve with the reason; approval counted down from 0:28 and turned into "playing" at the start time with "2 of 3 stands"; a second approval waited for release 1's loop end, and a third replaced it ("Replaced", "never started"); at 390 px the page has no horizontal scroll and an open `<details>` stays open across refreshes. No page errors.
- **Not done:** `rustc` is no longer installed on this machine, so `build-engine.sh` failed; the suite ran against the existing `libphosphor.so` (the engine is unchanged).

**2026-12-19, after review.**

Fixed:
- **History `<details>`** stay open when the list is redrawn (a tag changing at the start time used to close them).
- **Review styling:** only an unassigned place is marked as a problem; a stand not seen gets a quieter mark, since it doesn't block approval. The label says "not seen" instead of repeating the server's 30 s.
- **Countdown clock** runs on `performance.now()`, as the Timeline's does, so a wall-clock step on the operator's machine doesn't skew it.
- **One mapping** from a release to its history tag and badge style.
- **Tests:** status with a replacing approval while the first release plays, and a stand that lost its number left out of both counts.
- Re-checked in Chromium: an open entry stayed open across Pending → Playing; no page errors.

Left as is:
- **Pick-up denominator** counts every numbered stand, seen or not, matching "every stand receives the release"; a stand that's gone keeps it short of n. The Stands tab shows which.
- **Small helpers** (`el`, `count`, `countdown`, the clock offset) are copied per tab, as `stands.js` and `timeline.js` already do; a shared module is a separate refactor.
- `/api/release/status` sits beside `/api/live` rather than extending it, so the 2 s refresh doesn't carry base64 PP01.
- A Room edit whose autosave failed isn't flagged on the Release tab; approval uses the saved version the review shows, and a 409 explains a race.
- The history shows start times, not end times; the next entry's start is the end.
