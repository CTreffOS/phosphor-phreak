# 11: Stand clock from Manager time

Spec: [venue mode, stage 1](../../venue-mode/spec.md) (Firmware: clock; Testing seam 2). Decision ticket 02 of the map.

**What to build:** a **stand** keeps Manager time from its poll exchanges and stays in step with other stands within about 10 ms, through outages and crystal error, correcting without visible jumps.

**Blocked by:** 02 (Stand logic in plain C, ESP-NOW removed).

**Status:** ready-for-agent

- [x] Four-timestamp exchange (t1/t4 local µs, t2/t3 Manager µs); keep the minimum-round-trip sample of the last 8; drop samples > 2× the window minimum or > 200 ms, and the first over a new connection
- [x] Frequency fit over about 10 min, capped at ±100 ppm; the clock keeps running corrected without samples
- [x] Error under 125 ms slewed at most 1.6 %; otherwise (or before playback) step with the 150 ms seek fade
- [x] Frames scheduled on the shared clock's grid
- [x] Host tests: filter rules, ppm cap, slew vs. step, and several simulated stands with different offsets, crystal errors and jittered round trips whose frames agree within 10 ms

## Comments

**2026-12-19, implementation notes.**

- **Core (`stand.c`/`stand.h`):**
  - `stand_time_sample(t1, t2, t3, t4, new_connection)` takes one exchange. A sample is dropped if it's the first over a new connection, or if its round trip is negative or over 200 ms. Above twice the window minimum, only the RTT ages through the eight-poll window. Rejected offsets never enter selection or fitting. The shortest usable exchange in that window supplies the offset, with a 40 s age limit.
  - **Frequency fit:** each accepted exchange bounds the offset by half its RTT on either side of the midpoint estimate. Project the last 10 min of bounds to the latest poll and choose the middle of the drift range that maximizes their overlap. The fit starts once samples span 30 s and is capped at ±100 ppm. `stand_poll_fields` reports it as `clock_ppb`, positive when the stand's timer runs fast. Polls carry ppm; ticket 15 converts.
  - **Played clock:** an anchor plus drift and an optional slew, kept as a `before` and an `after` segment around a switch time, so frames stay a pure function of local time.
    - An error under 125 ms while a show plays is slewed at 1.6 %. There's no jump, and it ends when the error is gone.
    - Otherwise, while a show plays, the old clock fades out over 150 ms, steps, then fades in over 300 ms, as the ESP-NOW seek did.
    - With nothing playing, it steps at once.
    - A stand already playing on its own clock steps into place with the fade on its first sample (story 77).
  - `stand_next_frame(local)` gives the local time of the next 25 ms step of Manager time.
  - `stand_poll_fields` now takes the local time, since the offset it reports is the played clock's, which a slew changes.
- **Shell (`node.c`):** the render task renders the frame for its slot on the grid ahead of time and sends it when the slot comes, timed by a one-shot `esp_timer` and a task notification instead of `vTaskDelay(25)`. Nothing feeds time samples yet; ticket 15 adds the poll.
- **Tests (`tests/test_stand.py`):**
  - Filter: the minimum of the window, the window ageing, the over-200 ms, negative and new-connection drops.
  - Fit: crystal error reported; 1 h without samples stays under 5 ms at −65 ppm; the cap both ways; slow samples kept out of the fit (fails without the 2× rule).
  - Correction: slew at 1.6 % without a jump; step with the fade levels; a stand playing on its own clock fades into place; a stand playing nothing steps at once.
  - Grid: the next frame lands on a 25 ms step at 80 ppm.
  - Room: 4 stands (−60 to +90 ppm, different boot offsets), 2–10 ms each way with one poll in ten queued up to 150 ms, a reconnect and a 30 min outage. Frames agree within 10 ms over 54 min (worst 9.464 ms across seeds 0–99, comparing the same Manager frame).
- **Not done:**
  - Neither ESP-IDF nor `rustc` is on this machine now. `node.c` wasn't compiled, and the suite ran against the existing `libphosphor.so` (the engine is unchanged).
  - `stand.c` compiles cleanly with `-Wall -Wextra -Werror -Wshadow` on the host, but a 32-bit build wasn't tried.
  - Build the firmware with `idf.py -C firmware build` and check the frame timing on a stand (ticket 09 of the map: 240 fps film) before relying on it.

**2026-12-19, first review follow-up (filter superseded below).**

- Reproduced a 10.5 ms offset from eight outliers. Both buffers now share one insertion helper and receive only accepted samples. To recover after a sustained latency increase, eight consecutive relative outliers clear the selection window. Their minimum RTT screens fresh polls at the same 2× threshold. The played clock holds its estimate and no rejected offset is reused.
- Reproduced wrong frame deadlines across ±203 ms steps. Solve on the old clock only until the switch, then use the first grid point on or after the switch on the new clock.
- The room test used to report zero spread for a stand one frame late. It now matches Manager frame numbers after replies arrive and measures 25 ms in that regression. The seeded four-stand run peaked at 9.927 ms, close to the 10 ms limit.
- An asymmetric poll exposed a 7 ms receipt-time error in the test helper. It now returns the actual t4. Corrected the drift comment to ns per second.
- All 173 host tests passed using the existing native engine. The stand core passed the strict C warning check including -Wshadow. The engine rebuild still needs rustc. ESP-IDF build and physical timing checks remain outstanding.

**2026-12-19, second review follow-up.**

- The original simulation failed 55 of 100 seeds. Six polls from seed 5 reproduced a 38.212 ms error. Removing the old reference reduced it to 2.939 ms. Balancing the delays reduced it to 14 µs. Rejected polls kept an old reference alive while asymmetric delays biased the fitted rate, magnifying the error over the outage.
- The eight-poll filter now ages on relative outliers and expires old offsets independently of RTT screening. After a long gap the stand keeps its learned frequency until enough new samples arrive. The first usable poll replaces the stale reference. The outage regression previously measured 180.6 ms error after that poll.
- The bounded frequency fit above uses both directions of the exchange to reduce queue bias. Starting after 30 s reduces startup drift. The 10 min horizon and ±100 ppm cap remain unchanged.
- Under a negative slew, the old grid solver could stop 1 µs early and schedule another frame 1 µs later. It now checks the first local tick reaching the requested Manager grid point.
- The room test now assigns all four stands to the release and runs seeds 0–99. All passed, worst 9.464 ms (seed 65). Replaying the original assignment fixture also passed all 100, worst 9.465 ms. These are simulated results.
- All 176 host tests passed with the existing native engine. The stand core passed the strict C warning check including -Wshadow. Missing rustc prevented rebuilding the native engine. ESP-IDF build, fit runtime on the C3 and physical timing remain unverified.

**2026-12-19, third review (both axes over `962a261..HEAD`).**

Fixed:
- **A short return between outages threw away the learned frequency.** The fit started at 30 s of span and skipped samples over 10 min old. One minute of polls after an outage refitted to noise, often the ±100 ppm cap. In a sweep of 60 seeds (−30 to +30 ppm, 20 min of polls, 30 min out, 1 min back, 30 min out), 36 ended over 10 ms, seed 2 at 145 ms. Now the fit uses the last 128 accepted polls (about 10 min of polling) however old, so it spans an outage, and the first fit needs 3 min of span. The ±1 s offset filter still drops samples across a discontinuity, or beyond about 2.7 h at 100 ppm. The sweep now has 0 of 60 over 10 ms.
- **Picking the window's best sample before a fit.** With the fit starting later, a 40 s-old minimum-RTT sample at 90 ppm with no frequency drifted 3.6 ms. The room test went just over 10 ms on 4 of 100 seeds. The best sample is now the one with the tightest bound: RTT/2 plus its age times 100 ppm before a fit and 2 ppm after. Once the frequency is fitted, that is the minimum RTT, as the spec says. The room test's worst case is now 9.02 ms over 100 seeds, at startup.
- **A slew during the fade-in cut the fade.** Slews no longer touch the step's fade, which keeps its own `stepped_at`.
- **Naming:** `switch_at` is now `change_at`, since the glossary avoids "switch time". The 5 s poll period is `STAND_POLL_US`, and the window age and fit size derive from it.
- **Tests:** a short return between outages (seed 2); a slew during the fade-in; a sample during a pending step (that branch was untested). The step exchanges use `Crystal.poll(manager_step=…)`. `poll_fields` needs its local time. Constants are at the top, with `FRAME` for 25 ms.

Left as is:
- **`stand_time_sample` times a correction from t4.** The header now says to call it as soon as the answer arrives. Ticket 15 should feed samples promptly.
- **Render-task priority:** frame timing depends on the render task (priority 5) running right after the esp_timer task. Check this when ticket 15 adds the poll and TLS tasks.
- **A 60 s backoff leaves one usable sample in the 40 s window.** That's acceptable while the Manager is unreachable.
- **Refactors not done:**
  - a ring struct for the two buffers;
  - a shared fade ramp;
  - a separate `stand_clock.c`;
  - distinct types for local and Manager µs.
- **Untested branches:** the ±1 s discontinuity filter, and a step landing exactly on a grid point.
- **Not done:** as before, no ESP-IDF, 32-bit or `rustc` build, and no timing on a C3.
