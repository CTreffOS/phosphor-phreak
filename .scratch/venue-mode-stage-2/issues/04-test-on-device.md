# 04: Test on device

Spec: [Stage 2](../spec.md), stories 1–9, 20. ADRs 0001 and 0002.

**What to build:** From Timeline, play one draft place temporarily on one physical stand. The operator can end the test from any tab and the stand returns to normal playback even if connectivity fails.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [x] Pick any place including excluded or unassigned places. Suggest its eligible assigned stand; allow reachable compatible spares. Confirm interruption of live playback. Keep unsupported stands playing normally.
- [x] Capture edits through the moment Test is pressed. Resolve only the chosen place to the target using the shared encoding and renderer. Preserve assignments, stored release and history. Later edits require another Test; a deliberate repeat on that stand replaces the snapshot and timer.
- [x] Accept each request only once within 15 seconds of issue. Reject stale, duplicate, superseded and pre-reboot requests. Start at the first cue and loop locally for 120 seconds using normal RGBW show brightness. Identify and setup take priority without pausing the timer.
- [x] Show target, countdown, pending, confirmed or unreachable state and End test across tabs. Stop on the next successful poll after cancellation, local expiry, reboot or a new release taking effect. Rejoin the current position or return to the offline animation. Leave other stands uninterrupted.
- [x] Enforce one active test fleet-wide. With lost acknowledgement, expire the offer after 15 seconds but reserve the slot until confirmed stop or latest possible expiry, up to 135 seconds from issue, including across Manager restarts.
- [ ] Exercise Timeline and cross-tab controls. Use signed native poll tests and controlled clocks around all three deadlines, including outages, restart, duplicate delivery, replacement snapshots and unaffected peers.

## Comments

- After merging `ad58d67`, rebuilt the native and WebAssembly engines. All 309 Python tests passed, including 11 signed native device-test cases in `tests/test_device_test.py`. ESP-IDF 5.5.6 built the ESP32-C3 application (0xefff0 bytes). JavaScript syntax checks passed for Timeline and device tests.
- Browser verification of Timeline and the shared banner remains with the central session. No hardware verification, flash or deployment. The Manager excludes stands reporting `updating`; rollout integration must keep that signal current.
