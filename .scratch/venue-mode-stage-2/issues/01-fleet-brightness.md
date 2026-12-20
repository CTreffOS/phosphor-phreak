# 01: Fleet brightness

Spec: [Stage 2](../spec.md), stories 16, 18–20. ADRs 0001 and 0002.

**What to build:** An operator can adjust show brightness for the whole room from Stands without approving a release. Each stand reports what it applied and remembers that level offline.

**Blocked by:** None (can start immediately)

**Status:** resolved

- [x] Save the 0–100% slider on release, default 25%. Retain the setting across Manager restarts. Upgrade existing data without changing identities, assignments, draft versions or release history.
- [x] Preserve operator request protections. Deliver effective brightness through the next authenticated poll. Show saved, confirmed and unsupported states on phone-sized Stands. Stage 1 stands continue polling and playing without falsely confirming support.
- [x] Remember the last received level through offline reboot. Scale all four RGBW channels during show playback without changing show position. Device tests use this same brightness rule once available.
- [x] Explain that 0% leaves offline animation, status, number, Identify and setup displays unchanged.
- [x] Exercise the slider in the browser. Drive multiple native stands against the Manager, including old poll bodies, missed polls, restarts, a white-only cue and zero output. Verify changes never create a release or restart playback.

## Comments

Verification on `s2-01`: rebuilt the native engine; all 288 tests passed.
`FleetBrightness` covers signed polls from two native stands, legacy reports,
missed polls, Manager restart, simulated offline boot, RGBW, white-only and
zero output, fixed displays, cue position and unchanged history. Reopened
a database populated by the `bc1b313` Manager and checked stand identity,
draft, assignment, history and the 25% default. ESP-IDF built for ESP32-C3;
`stands.js` passed Node syntax checking.

The [ticket 02 phone browser check](02-stand-adjustments.md) also exercised
the fleet slider at 360 × 800: touch release saved once, the level survived
refresh, and pending, confirmed and unsupported states fit without horizontal
overflow. `FleetBrightness` passed again at `1f84d09`. Native reboot tests
simulate NVS; physical verification remains in ticket 11.
