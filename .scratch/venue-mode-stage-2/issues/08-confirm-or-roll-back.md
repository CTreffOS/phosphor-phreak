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
