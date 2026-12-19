# 13: Offline animation, status pixel, stand number and Identify

Spec: [venue mode, stage 1](../../venue-mode/spec.md) (Firmware: offline animation, stand-number display). Decision tickets 04 and 06 of the map.

**What to build:** a **stand** without a **release** breathes through the rainbow, with pixel 12 telling its situation; it shows its **stand number** at boot, runs Identify when asked, and shows a changed number once.

**Blocked by:** 02 (Stand logic in plain C, ESP-NOW removed).

**Status:** ready-for-agent

- [x] Built-in PP01 show of 24 Fade cues: floor 8/255 → peak 46/255 of hue n over 4 s, peak of n → floor of n+1 over 4 s, 30° hue steps; rendered by `pp_color` at x = y = 0; absolute levels (brightness ignored)
- [x] Status pixel 12 blinks 1 s in every 3 s at about 35 %: lilac (no Wi-Fi), amber (Manager unreachable), red (refused or no identity); none when all is well; only during the offline animation
- [x] Boot display: fill-in from pixel 1 (ones bit), 120 ms per bit, 1 = `#75B54B` at about 90 %, 0 = white LED 20/255, pixels above the highest 1 dark, then hold (about 5.5 s); skipped without a number
- [x] Identify: full-strip blink at 55, 200 ms on/off 1.5 s → number → blink → number (about 14 s), then back; runs once per counter rise, never on the first poll after boot
- [x] Stand-number authority: identity record number, overridden by a Manager number stored in NVS; a changed number shown once
- [x] Host tests: levels and hue order, each status colour and its absence during a release, number bits, Identify trigger rules, number change shown once
- [ ] Hardware check for the operator (not the agent): fade steps near the floor, status pixel readable against the breathing

## Comments

**2026-12-19, implementation notes.**

- **Core (`stand.c`/`stand.h`):**
  - The offline animation is a PP01 show of one place (no MAC, x = y = 0) and 24 Fade cues (334 bytes), built at `stand_init` into `Stand.offline`. It's rendered by `pp_color` on the stand's own timer at absolute levels, replacing the walking dim pixel.
  - New inputs:
    - `stand_boot_identity(provisioned, has_key, stored, local)`: the NVS number wins over the record's, and the boot display starts at `local`;
    - `stand_network(StandNetwork)`;
    - `stand_poll_failed(refused)`;
    - `stand_poll_answer(number, identify, local)`, which returns true when the number changed, for the shell to store in NVS.
  - Status pixel 12, during the offline animation only, is on in the first second of every 3 s of local time, at 35 %:
    - red: no key, or refused;
    - lilac: no network;
    - amber: on a network but no answer yet, or unreachable;
    - none: the Manager answers.
    Joining a network resets the result to "no answer yet". Colours: studio lilac `#B78FBF`, amber `#E09A2A`, red `#FF0000`.
  - Number display: pixel i lights at i × 120 ms, 1 = `#75B54B` × 90 %, 0 = W 20, held to 5.5 s; it covers a release too. Identify runs 1.5 s blink (55, 200 ms halves) + 5.5 s number, twice, over anything.
  - Identify runs on any rise of the counter after the first answer since boot; the first answer only takes the counter over. A number of 0 from the Manager keeps the stand's own.
  - A number change during Identify doesn't add a display; Identify shows the new number.
  - `StandPollFields.stand_number` reports the number.
- **Shell (`node.c`):** passes the NVS `number` (u16) to `stand_identity` with no record and no key, so the offline animation blinks red until ticket 14 reads the identity record. Wi-Fi up/down goes to `stand_network` as the test network. Storing a number from a poll answer is left for ticket 15, along with poll outcomes.
- **Tests:** `tests/test_stand_display.py` (named in AGENTS.md) covers levels and hue order, brightness ignored, each status colour and its absence during a release, number bits and fill-in, number authority, Identify sequence and counter rules, and a changed number shown once.
- **Not done:** `node.c` wasn't compiled (no ESP-IDF), and the engine wasn't rebuilt (no `rustc`; unchanged). The hardware check of fade steps and status pixel readability is for the operator.

**2026-12-19, review fixes.** The Standards and Spec reviews found these.

- **Fixed, each with a test that failed first:**
  - A refused stand now stays red when its network changes. Before, it showed amber until its next refused poll, up to 60 s.
  - The number display is capped at 6 bits, as the spec says.
  - Amber is now the prototype's `#E09A2A`.
- **New guard tests:**
  - no status pixel during the number display or Identify, checked in the blink's on-phase;
  - lilac takes priority over refused;
  - a counter rise by several runs Identify only once.
- **Renames:**
  - `stand_identity` → `stand_boot_identity`, so it isn't one letter off `stand_identify`;
  - `StandManager`/`s->manager` → `StandPoll`/`s->poll`, since `manager` means Manager time elsewhere in the core;
  - `identify` → `identify_seen`, `status` → `status_color`, and in `node.c`, `network_state` → `set_online`.
- **Tidying:**
  - A `put` helper does the RGBW → GRBW reorder at a gain for every path.
  - The offline show uses `CUE_BYTES` and `STAND_OFFLINE_CUES`, with a `_Static_assert` that it fills `Stand.offline`.
  - AGENTS.md names `build_offline` as a third PP01 encoder.
  - The tests use `STATUS_RED` and a module-level import.
- **Ticket 15** gains a checklist line: feed poll outcomes and answers to the core, and store a changed number in NVS `number`.
- **Left as is:**
  - The number display and Identify cut a release out and back in without a fade. The spec says "then back to what was showing"; check on hardware.
  - A counter rise during Identify restarts it.
  - The `40C3`/test distinction in `StandNetwork` stays for ticket 14 and the poll body.
