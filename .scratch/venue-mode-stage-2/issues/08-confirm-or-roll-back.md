# 08: Confirm or roll back

Spec: [Stage 2](../spec.md), stories 27, 29–31, 35, 37–39. ADR 0003.

**What to build:** Complete one authorized update. The stand either proves that the expected firmware resumed playback or rolls back locally. The operator checks the lights before any further updates.

**Blocked by:** 07 (Download on one playing stand)

**Status:** ready-for-agent

- [ ] Recheck eligibility, authorization, fallback and verified image before switching. Bind confirmation to the attempt, stand, image, previous boot and playing release. Warn on deliberate downgrades and apply identical safeguards.
- [ ] Within 75 seconds of initiating reboot require a changed boot ID, expected firmware and resumed playback of the same release. Acknowledge matching proof in a poll reply. Reject stale or mismatched proof.
- [ ] Recheck local playback and mark valid before 120 seconds from boot, otherwise roll back locally. Require a successful final report before advancing. Distinguish reboot, confirmation, rollback and unknown outcome; never infer rollback from silence.
- [ ] After automatic success require explicit visual approval for this exact image and rollout. Reject prevents further starts and explains recovery by a separate eligible signed rollout or USB. Support a first-and-only returning stand without reflashing current peers.
- [ ] Exercise Stands and controlled native poll tests on either side of both deadlines, including lost proof, lost final report, changed release, wrong boot or image, visual rejection and fallback. Build the firmware.

## Partial verification

- The existing pending-trial timeout now treats exactly 120 seconds from boot as expired; a native-core test covers immediately before, at and after the boundary. This does not implement confirmation, authorization, switching, or the required end-to-end rollback checks.
- The native engine was rebuilt and the Python suite passed (331 tests). ESP-IDF 5.5.6 built the signed-update profile; its unsigned application was signed and verified with a disposable local key. No hardware was flashed or deployment performed. Stands controls and the 75-second protocol were not exercised.
- Ticket 08 remains incomplete: ticket 07 still only downloads. A stand with its existing updater capability cannot yet complete the new handshake, and no UI or Manager state for visual approval exists. Do not start ticket 09 on this partial change.
