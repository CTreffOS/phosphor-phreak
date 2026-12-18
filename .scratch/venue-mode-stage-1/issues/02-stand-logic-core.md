# 02: Stand logic in plain C, ESP-NOW removed

Spec: [venue mode, stage 1](../../venue-mode/spec.md) (Implementation Decisions: Firmware; Testing Decisions: seam 2). ADR 0001.

**What to build:** the stand's decisions live in plain C with no ESP-IDF calls, compiled into the firmware and into a host test library. Events go in (poll responses, poll outcomes, network state, Identify, time) and a frame of 12 GRBW pixels for any time `t` comes out, plus the next poll's body fields. ESP-NOW and the group protocol are gone. This is the prefactor the other firmware tickets build on; it only needs one behaviour working end to end: a stored **release** with a known **start time** plays at position (time − start time) mod length.

**Blocked by:** 01 (Toolchains and a green baseline).

**Status:** ready-for-agent

- [ ] The core has a small public interface (events in, frame and poll fields out) and no ESP-IDF includes; the firmware shell forwards events into it
- [ ] ESP-NOW, beacons, leader/follower clock, the 2 s group wait and standalone start removed
- [ ] The old ESP-NOW simulation and its test deleted; a new host harness compiles the core as a shared library (linking the native engine) and loads it with ctypes
- [ ] Host test: a stored release with a start time renders the frame the engine gives for (t − start) mod length
- [ ] Full test suite passes; firmware builds with `idf.py build` (if ESP-IDF is available, see 01)
