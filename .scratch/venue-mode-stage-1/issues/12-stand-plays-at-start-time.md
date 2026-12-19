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
- **Shell (`node.c`):** the release is stored with its start time (NVS `start`, i64, committed with the blob). At boot and on resume after test mode, it's handed back with that start time. The interim HTTP push still starts a release "now" by the stand's clock, and test mode plays the staged show from its beginning.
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
  - Only the newest release is stored. A reboot between an approval and its start time shows the offline animation until that start time, then plays it.
- **Not done:** `node.c` wasn't compiled (no ESP-IDF here), and the native engine wasn't rebuilt (no `rustc`; the engine is unchanged).
