# 12: Stand plays releases at their start time

Spec: [venue mode, stage 1](../../venue-mode/spec.md) (Firmware: stand logic core; user stories 68–77). ADR 0002.

**What to build:** a **stand** plays exactly the **release** the Manager names, switching at its **start time** and joining late at the matching position, and behaves sensibly at boot before it has time.

**Blocked by:** 11 (Stand clock from Manager time).

**Status:** ready-for-agent

- [x] Before a future start time the current show keeps playing; at the start time it switches with the 150 ms fade
- [x] A past start time: once synced, fade in at (Manager time − start time) mod length immediately
- [x] The named revision plays even if lower than the stored one
- [x] No **place** in the release → the old show fades out and the **offline animation** shows, with no status pixel
- [x] The release and its start time are stored (NVS via the shell) and resume at the right place after a reboot once synced
- [x] Boot with a stored release: offline animation up to 30 s while syncing, then fade in; no sync after 30 s → play from the beginning on the stand's own clock, step into place when sync arrives
- [x] Playback continues indefinitely through Wi-Fi or Manager loss with no hint
- [x] Host tests for every rule above

## Comments

**2026-12-19, implementation notes.**

- **Core (`stand.c`/`stand.h`):**
  - The stand holds two releases: the one `playing` and the `next`, the newest one the Manager named. `stand_release` always fills `next`, whatever its revision, so a lower revision plays too.
  - Each release takes over at a time on the Manager's clock: its start time, or "now" if that has passed. That's "now + 150 ms" when a release is showing, so the old one fades out first.
  - Which release is on the strip is a pure function of Manager time, so every stand switches together. The old release fades out over the 150 ms before the takeover; the new one fades in over 300 ms after it.
  - A release that took over moves to `playing` when the next one arrives.
  - **No place** in the release on the strip: the offline animation shows. The old release still fades out first.
  - **Before the first time sample** (boot, release from storage), the core runs the stand's own clock so that Manager time equals the release's start time at 30 s after boot, or at the call if that's later. That alone keeps the strip dark through the boot wait, then plays the release from its beginning. The first time sample:
    - if the release wasn't showing, steps the clock at once and fades the release in at the matching position;
    - if it was playing on its own clock, steps it into place with the seek fade (ticket 11).
  - Poll fields gain `stored`: the newest release's revision.
- **Shell (`node.c`):** the release is stored with its start time (see the review notes below for the final layout). At boot and on resume after test mode, it's handed back with that start time. The interim HTTP push still starts a release "now" by the stand's clock, and test mode plays the staged show from its beginning.
- **Tests:** `tests/test_stand_playback.py`, named in AGENTS.md.
  - A future start time: the old release plays, fades out, then the new one fades in at the start time.
  - A passed start time fades in at once at the matching position, after the old one fades out.
  - A lower revision plays.
  - No place: fade-out, then the offline animation, with `playing` 0 and `stored` 2.
  - `stored` is the newest release before it starts.
  - A day without time samples stays at the right position.
  - Boot: dark while waiting, then fades in at the matching position on sync; from the beginning after 30 s without time; then steps into place with the fade.
  - Each rule was checked by mutating the core: all seven mutations failed a test. One check turned out redundant (an explicit boot wait in the frame, which the own-clock anchor already covers) and was removed.
  - Two ticket 11 tests changed:
    - "playing on its own clock steps into place" moved to `Boot`, since before 30 s the strip is now dark;
    - the grid-across-a-step test's release starts a minute earlier, because it had started in the future.
- **Left for other tickets:**
  - "Offline animation" is still the core's walking dim pixel, and there's no status pixel yet. Ticket 13 brings both.
  - The core has no network input yet (tickets 13/14). Playback never depends on polls: a day without samples is tested.
  - The interim HTTP `/release` still refuses a lower revision. Ticket 14 removes that path, and the Manager's poll (ticket 15) uses the core's rule.
- **Not done:** `node.c` wasn't compiled (no ESP-IDF here), and the native engine wasn't rebuilt (no `rustc`; the engine is unchanged).

**2026-12-19, review fixes.** The Standards and Spec reviews found these; each fix has a test that fails without it.

- **A release named before the first time sample threw away the one playing.** It was cut over at once from its beginning. With ticket 15 dropping a connection's first sample, that would be every first poll.
  - Only the first release before sync (the stored one at boot) anchors the stand's own clock.
  - Later ones wait for their start time by that clock, so the stored release keeps playing. The first sample then puts everything on the Manager's clock.
  - The shell's interim push and test mode, which start "now" by the stand's clock, play at once as before.
  - I tried rescheduling a pending release at the first sync. It changed only which fade shows, so I removed it.
- **A reboot before the newest release's start time went dark until then.** The shell now stores the newest release and the previous one, each as one NVS blob (`newest`, `previous`): the start time (i64), then the PP01.
  - At boot and on resume it hands over the previous release, then the newest, so the previous one plays until the newest one's start time.
  - Each blob carries its own start time, so the two can't disagree after a failed write or a power cut. If writing `newest` fails after `previous` succeeded, both hold the old release, and the core ignores the repeat.
  - A stand upgraded from older firmware loads its old `released` blob with start time 0.
- **A replacement arriving during a fade-out restarted the fade.** A release whose start has passed now finishes the fade-out already under way.
- **Naming the newest release again faded out and back in.** It now changes nothing.
- **A backward clock step after a takeover brought the old release back.** A release that took over moves to `playing` and is marked started. A clock step doesn't take it off the strip or fade it in again: the seek fade covers the step.
- **Cleanups:**
  - removed a duplicated, outdated comment on `position_ms`;
  - the boot test now says "offline animation", not "dark".
- **Not changed:**
  - `shown`/`showing`, the `takes_over`/`SWITCH_FADE_US` names, and `stored`, which mirrors the poll body's `stored_revision`.
  - The interim push still stores a start time from the stand's own clock until ticket 15.
- **New tests:**
  - a replacement continues the fade-out;
  - the same release named again;
  - a backward step after a takeover;
  - a release named before time waits while the stored one plays;
  - a release started "now" by the stand's own clock plays at once;
  - after a reboot, the previous release plays until the newer one starts;
  - a release named before time plays at its start time once time arrives.
- **Mutation testing** of the fixes:
  - caught: no repeat check, no fade-out continuation, anchoring on every release before sync, no fade-in reset after a step;
  - the "started" check in `shown()` turned out redundant and was removed.
- `node.c` is still not compiled here.
