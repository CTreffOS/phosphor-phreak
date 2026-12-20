# 08: Confirm or roll back

Spec: [Stage 2](../spec.md), stories 27, 29–31, 35, 37–39. ADR 0003.

**What to build:** Complete one authorized update. The stand proves that the expected firmware resumed playback or attempts local rollback when viable; an unresolved outcome remains unknown. The operator checks the lights before any further updates.

**Blocked by:** 07 (Download on one playing stand)

**Status:** ready-for-agent

- [x] Recheck eligibility, authorization, fallback and verified image before switching. Bind confirmation to the attempt, stand, image, previous boot and playing release. Warn on deliberate downgrades and apply identical safeguards.
- [x] Within 75 seconds of initiating reboot require a changed boot ID, expected firmware and resumed playback of the same release. Acknowledge matching proof in a poll reply. Reject stale or mismatched proof.
- [x] Recheck local playback and mark valid before 120 seconds from boot, otherwise attempt local rollback when viable. Require a successful final report before advancing. Distinguish reboot, confirmation, rollback and unknown outcome; never infer rollback from silence.
- [x] After automatic success require explicit visual approval for this exact image and rollout. Reject prevents further starts and explains recovery by a separate eligible signed rollout or USB. Support a first-and-only returning stand without reflashing current peers.
- [x] Exercise Stands and controlled native poll tests on either side of both deadlines, including lost proof, lost final report, changed release, wrong boot or image, visual rejection and fallback. Build the firmware.
- [x] Restrict OTA targets, including downgrades, to signed images declaring recovery protocol 4. Require the current stand to report updater 4 and `restore_rescue: 1`, and require the target to report both before acknowledging proof. The current running fallback must be signature-verified, valid and selected; the signed marker remains a build-author assertion.
- [x] Attempt selector restoration on either image, including a verified previous image booted without a registered selector. Verify the other slot and its recorded hash before selecting it. Never retry a trial reboot without a fresh, unexpired Manager authorization. Power-failure recovery is not guaranteed.

## Verification

- Native engine rebuilt; the Python suite passed (346 tests). Controlled Manager and native-core tests cover matched and mismatched authorization/proof, fallback, playback changes, the 75- and 120-second boundaries, silence, late final reports, rollback reports, Manager restart and an already-current peer. A synthetic phone-sized Stands browser fixture exercised download, visual rejection and a separate approval.
- ESP-IDF 5.5.6 built the signed-update profile; its application was signed and verified with a disposable local key. No hardware was flashed or deployment performed. Actual flash, bootloader rollback, selector initialization and physical LEDs remain for ticket 11's hardware gate; the native tests do not emulate the ESP-IDF flash calls.
- Ticket 07's updater capability only downloads. Before OTA, stands need the documented USB bootstrap to a build reporting updater 4 **and** `restore_rescue: 1`; earlier updater-4 builds without that extension are insufficient. The USB marker and `usb_done` receipt support retrying bootstrap; preservation of data is not proven without hardware tests. The IDF bootloader may write a valid initial `ota_0` selector before the app starts.

## Comments

- 2026-12-20: A selector erase can remove the only previous-slot entry. The target now repairs the verified previous slot when it boots with a `TRIAL_RESTORING` record; the previous image can also recreate a missing selector. Updater 4 alone and a recovery-3 target are insufficient, so Manager eligibility additionally requires `restore_rescue: 1` and signed targets require the distinct recovery-4 image marker. The target must report the same updater capability before proof is acknowledged. Both slot directions and each 0–32-byte selector-write prefix are modeled at restoration, marking, bootloader and rescue boundaries. In-memory flash contract tests compile the installed IDF 5.5.6 selector and bootloader functions and compare them to the model. The suite passed 451 tests; both firmware profiles built, with the signed image checked using a disposable key. These checks assume intact verified images and eventual storage success; arbitrary non-prefix flash corruption, actual power cuts and permanent flash/NVS faults remain unverified.

- 2026-12-20: Revised risk acceptance: no guaranteed power-failure recovery; the affected stand may need USB recovery and its data is not assumed preserved until hardware proven. Other stands continue playback. Ordinary failures and the 120-second rollback remain required when viable; unknown outcomes, authorization and matching acknowledgements remain enforced. Existing selector models do not prove physical recovery.
- 2026-12-20: The native harness now covers a verified previous boot with a PREPARED record and no registered selector, and reselecting a slot after an earlier mark when the selected slot is no longer valid. Both regression tests failed before their respective fixes. Native engine and WebAssembly builds passed; all 453 Python tests passed. ESP-IDF 5.5.6 signed and unsigned profiles built; a disposable-key signature verified. Synthetic phone-sized browser checks covered sequential rollout controls and image-library validation. No flashing or hardware sign-off.
