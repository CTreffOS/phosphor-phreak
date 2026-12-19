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
  - `stand_time_sample(t1, t2, t3, t4, new_connection)` takes one exchange. A sample is dropped if it's the first over a new connection, or if its round trip is negative or over 200 ms. The others enter a window of the last 8, and the one with the smallest round trip gives the offset.
  - **Frequency fit:** least squares of offset against local time over samples from the last 10 min, using only those within 2× the window minimum. It starts once the samples span 2 min and is capped at ±100 ppm. `stand_poll_fields` reports it as `clock_ppb`, positive when the stand's timer runs fast. Polls carry ppm; ticket 15 converts.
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
  - Room: 4 stands (−60 to +90 ppm, different boot offsets), 2–10 ms each way with one poll in ten queued up to 150 ms, a reconnect and a 30 min outage. Frames agree within 10 ms over 54 min (worst 7.8 ms; 24.7 ms with the fit disabled).
- **Not done:**
  - Neither ESP-IDF nor `rustc` is on this machine now. `node.c` wasn't compiled, and the suite ran against the existing `libphosphor.so` (the engine is unchanged).
  - `stand.c` compiles cleanly with `-Wall -Wextra -Werror -Wshadow` on the host, but a 32-bit build wasn't tried.
  - Build the firmware with `idf.py -C firmware build` and check the frame timing on a stand (ticket 09 of the map: 240 fps film) before relying on it.
