# 07: Download on one playing stand

Spec: [Stage 2](../spec.md), stories 26–28, 33, 37. ADRs 0002 and 0003.

**What to build:** Choose a playing stand in Stands and watch it download and verify a signed application while the show continues. This slice stops before switching the boot image.

**Blocked by:** 06 (USB upgrade), 04 (Test on device)

**Status:** resolved

- [x] Explain exclusions and recheck eligibility before starting: online, compatible, current approved release playing, viable fallback, no pending release, different image, no offline animation, device test, Identify or setup. Refuse device tests on the updating stand while allowing eligible peers.
- [x] Offer version, SHA-256 and download location via polling. Authenticate range requests like polls, restrict them to authorized attempts and protect active images from deletion. Show target and progress.
- [x] Write the inactive slot while polling and playing. Resume missing ranges for up to five minutes after interruption. On timeout or reboot during download keep the old firmware and require a fresh attempt.
- [x] Verify full hash and signature independently on the stand. Cancel unswitched work on withdrawal or show approval. Leave the boot selection untouched in this slice.
- [x] Exercise browser selection and progress. Test signed range access, stale requests, invalid images, interrupted transfers around five minutes, cancellation, reboot and continued playback through the Manager and native harness. Build the firmware.

## Verification

- Native engine and WebAssembly preview rebuilt; Manager and native-stand tests cover signed ranges, rejected stale or unauthorized requests, image validation, playback and peer continuity, timeout boundaries, withdrawal, approval and reboot. The browser check uses a synthetic local fixture, including a phone-sized viewport.
- At `1f84d09`, `tests/browser_firmware_download.py` passed again, exercising download selection, progress and cancellation, firmware trial, visual approval, sequencing and interrupted rollout recovery across tickets 07–10.
- ESP-IDF 5.5.6 built signed-update and unsigned ESP32-C3 profiles. A disposable key signed and verified the signed build, and the USB upgrader accepted it with its flashing function mocked. No physical flashing, networking or deployment was performed: the IDF flash/TLS task and uninterrupted LED output still require the hardware gate in ticket 11.
- Firmware from ticket 06 alone deliberately does not advertise an updater. A stand needs the signed build containing this slice installed through the documented USB procedure before it can perform these network downloads. No boot image is selected by this slice.
