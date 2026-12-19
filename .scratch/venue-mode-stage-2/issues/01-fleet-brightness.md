# 01: Fleet brightness

Spec: [Stage 2](../spec.md), stories 16, 18–20. ADRs 0001 and 0002.

**What to build:** An operator can adjust show brightness for the whole room from Stands without approving a release. Each stand reports what it applied and remembers that level offline.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] Save the 0–100% slider on release, default 25%. Retain the setting across Manager restarts. Upgrade existing data without changing identities, assignments, draft versions or release history.
- [ ] Preserve operator request protections. Deliver effective brightness through the next authenticated poll. Show saved, confirmed and unsupported states on phone-sized Stands. Stage 1 stands continue polling and playing without falsely confirming support.
- [ ] Remember the last received level through offline reboot. Scale all four RGBW channels during show playback without changing show position. Device tests use this same brightness rule once available.
- [ ] Explain that 0% leaves offline animation, status, number, Identify and setup displays unchanged.
- [ ] Exercise the slider in the browser. Drive multiple native stands against the Manager, including old poll bodies, missed polls, restarts, a white-only cue and zero output. Verify changes never create a release or restart playback.
