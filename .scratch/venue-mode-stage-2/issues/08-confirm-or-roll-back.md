# 08: Confirm or roll back

Spec: [Stage 2](../spec.md), stories 27, 29–31, 35, 37–39. ADR 0003.

**What to build:** Complete one authorized update. The stand either proves that the expected firmware resumed playback or rolls back locally. The operator checks the lights before any further updates.

**Blocked by:** 07 (Download on one playing stand)

**Status:** ready-for-agent

- [x] Recheck eligibility, authorization, fallback and verified image before switching. Bind confirmation to the attempt, stand, image, previous boot and playing release. Warn on deliberate downgrades and apply identical safeguards.
- [x] Within 75 seconds of initiating reboot require a changed boot ID, expected firmware and resumed playback of the same release. Acknowledge matching proof in a poll reply. Reject stale or mismatched proof.
- [x] Recheck local playback and mark valid before 120 seconds from boot, otherwise roll back locally. Require a successful final report before advancing. Distinguish reboot, confirmation, rollback and unknown outcome; never infer rollback from silence.
- [x] After automatic success require explicit visual approval for this exact image and rollout. Reject prevents further starts and explains recovery by a separate eligible signed rollout or USB. Support a first-and-only returning stand without reflashing current peers.
- [x] Exercise Stands and controlled native poll tests on either side of both deadlines, including lost proof, lost final report, changed release, wrong boot or image, visual rejection and fallback. Build the firmware.

## Verification

- Native engine rebuilt; the Python suite passed (346 tests). Controlled Manager and native-core tests cover matched and mismatched authorization/proof, fallback, playback changes, the 75- and 120-second boundaries, silence, late final reports, rollback reports, Manager restart and an already-current peer. A synthetic phone-sized Stands browser fixture exercised download, visual rejection and a separate approval.
- ESP-IDF 5.5.6 built the signed-update profile; its application was signed and verified with a disposable local key. No hardware was flashed or deployment performed. Actual flash, bootloader rollback, selector initialization and physical LEDs remain for ticket 11's hardware gate; the native tests do not emulate the ESP-IDF flash calls.
- Ticket 07's updater capability only downloads. Stands need this trial-capable build installed via the documented USB procedure before they can switch over the network. The running signed slot is registered as a fallback if the USB upgrader left both boot selectors empty; a persisted marker makes interrupted registration retryable.
