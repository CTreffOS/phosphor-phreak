# 11: Stand clock from Manager time

Spec: [venue mode, stage 1](../../venue-mode/spec.md) (Firmware: clock; Testing seam 2). Decision ticket 02 of the map.

**What to build:** a **stand** keeps Manager time from its poll exchanges and stays in step with other stands within about 10 ms, through outages and crystal error, correcting without visible jumps.

**Blocked by:** 02 (Stand logic in plain C, ESP-NOW removed).

**Status:** ready-for-agent

- [ ] Four-timestamp exchange (t1/t4 local µs, t2/t3 Manager µs); keep the minimum-round-trip sample of the last 8; drop samples > 2× the window minimum or > 200 ms, and the first over a new connection
- [ ] Frequency fit over about 10 min, capped at ±100 ppm; the clock keeps running corrected without samples
- [ ] Error under 125 ms slewed at most 1.6 %; otherwise (or before playback) step with the 150 ms seek fade
- [ ] Frames scheduled on the shared clock's grid
- [ ] Host tests: filter rules, ppm cap, slew vs. step, and several simulated stands with different offsets, crystal errors and jittered round trips whose frames agree within 10 ms
