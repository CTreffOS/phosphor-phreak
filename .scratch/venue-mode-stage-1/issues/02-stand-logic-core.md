# 02: Stand logic in plain C, ESP-NOW removed

Spec: [venue mode, stage 1](../../venue-mode/spec.md) (Implementation Decisions: Firmware; Testing Decisions: seam 2). ADR 0001.

**What to build:** the stand's decisions live in plain C with no ESP-IDF calls, compiled into the firmware and into a host test library. Events go in (poll responses, poll outcomes, network state, Identify, time) and a frame of 12 GRBW pixels for any time `t` comes out, plus the next poll's body fields. ESP-NOW and the group protocol are gone. This is the prefactor the other firmware tickets build on; it only needs one behaviour working end to end: a stored **release** with a known **start time** plays at position (time − start time) mod length.

**Blocked by:** 01 (Toolchains and a green baseline).

**Status:** resolved

- [x] The core has a small public interface (events in, frame and poll fields out) and no ESP-IDF includes; the firmware shell forwards events into it
- [x] ESP-NOW, beacons, leader/follower clock, the 2 s group wait and standalone start removed
- [x] The old ESP-NOW simulation and its test deleted; a new host harness compiles the core as a shared library (linking the native engine) and loads it with ctypes
- [x] Host test: a stored release with a start time renders the frame the engine gives for (t − start) mod length
- [x] Full test suite passes; firmware builds with `idf.py build` (if ESP-IDF is available, see 01)

## Comments

**2026-12-19, implementation notes.**

- **Core:** `firmware/main/stand.{h,c}`. It holds its state in an explicit `Stand` struct, so several cores can run in one process (for ticket 11's multi-stand test), and it has no ESP-IDF includes. Events go in through `stand_release` (PP01 plus start time in Manager µs), `stand_time_sample` (t1–t4), `stand_identify` and `stand_set_level`. What comes out is `stand_frame` (12 GRBW pixels for any local µs), `stand_poll_fields` and `stand_manager_time`. Later tickets add the poll outcome and network-state events when they give them behaviour (13, 14). I left them out here rather than add no-op calls.
- **Clock for now:** the latest time sample sets the offset (`((t2−t1)+(t3−t4))/2`). Ticket 11 replaces this with the filter and frequency fit.
- **Host harness:** `tests/stand_harness.py` compiles `stand.c` with `-Wall -Wextra -Werror`, links `editor/libphosphor.so` and loads the result with ctypes. OpenSSL is no longer needed. The test is `tests/test_stand.py`.
- **Interim shell behaviour until tickets 14 and 15:**
  - The HTTP endpoints, the UDP status line, staging, test mode and the automatic hotspot are still in place. Ticket 14 removes them.
  - With no Manager yet, `node.c` hands every release to the core with start time = "now" on the stand's clock. Each stand therefore plays from receipt and stands are not in step with each other until the Manager supplies time.
  - Moved unchanged into the core and to be replaced by ticket 13: the walking dim-white pixel (no release here), the 3 s Identify blink and the 300 ms fade-in.
  - The status line's `incompatible` field is always 0. It came from ESP-NOW transfers.
- **README:** I only corrected the statements this change makes false (ESP-NOW sync, the cold-start group wait, peer distribution, brightness passed on by radio, the group steps in the acceptance test). The full rewrite stays with the GTK retirement work.
- Firmware builds with `idf.py -C firmware build` with no warnings.

**2026-12-19, after review.**

- **Fixed:**
  - Added `stand_stop` (drop the release, keep the clock), so ending test mode no longer re-initialises the core.
  - Test mode only starts if the core accepts the staged show.
  - The core's poll fields no longer claim a "stored" revision. The shell tracks which revision it handed to the core for the status line, and ticket 15 adds `stored_revision` where the stored release lives.
  - The render task builds the frame under the mutex and transmits outside it.
  - `engine.h` declares the engine for the shell and the core.
  - `now_us` / `now_ms` name their units.
- **Behaviour changes to know about, left for later tickets:**
  - A new release now switches immediately with the 300 ms fade-in, not at the loop boundary. Ticket 12 brings switching at the start time.
  - The 150 ms seek fade went with the ESP-NOW leader seek. Ticket 11 brings it back for steps.
- **Deferred:**
  - Poll-outcome and network-state inputs arrive with the tickets that give them behaviour (13, 14).
  - The PP01 header layout is now read in `engine.rs`, `stand.c` and `node.c` (`rev`). `node.c`'s copy goes when staging does (ticket 14).
  - No test yet for a time before the start time: ticket 12 defines that behaviour (keep playing the current show).
