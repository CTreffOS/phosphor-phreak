# 07: Download on one playing stand

Spec: [Stage 2](../spec.md), stories 26–28, 33, 37. ADRs 0002 and 0003.

**What to build:** Choose a playing stand in Stands and watch it download and verify a signed application while the show continues. This slice stops before switching the boot image.

**Blocked by:** 06 (USB upgrade), 04 (Test on device)

**Status:** ready-for-agent

- [ ] Explain exclusions and recheck eligibility before starting: online, compatible, current approved release playing, viable fallback, no pending release, different image, no offline animation, device test, Identify or setup. Refuse device tests on the updating stand while allowing eligible peers.
- [ ] Offer version, SHA-256 and download location via polling. Authenticate range requests like polls, restrict them to authorized attempts and protect active images from deletion. Show target and progress.
- [ ] Write the inactive slot while polling and playing. Resume missing ranges for up to five minutes after interruption. On timeout or reboot during download keep the old firmware and require a fresh attempt.
- [ ] Verify full hash and signature independently on the stand. Cancel unswitched work on withdrawal or show approval. Leave the boot selection untouched in this slice.
- [ ] Exercise browser selection and progress. Test signed range access, stale requests, invalid images, interrupted transfers around five minutes, cancellation, reboot and continued playback through the Manager and native harness. Build the firmware.

## Partial work (not a completed slice)

- The native stand core has an unconnected, volatile sequential-range decision seam. It rejects a wrong boot, expired attempt, and withdrawn or stale offer; it does not write flash or change the boot selection.
- Still needed: Manager eligibility and authenticated ranges, stand poll and flash integration, full-image hash and signature verification, show-priority cancellation, progress UI, and end-to-end coverage. Do not deploy this as the download feature.
- Verification: native engine built; full Python suite passed (318 tests); ESP-IDF 5.5.6 signed-update configuration built for ESP32-C3 and its output was signed and verified with a disposable key. These checks do not exercise an actual download or hardware. Browser selection/progress not exercised because no such UI exists yet.
