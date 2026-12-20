# Venue mode, Stage 2: operating the show and updating stands

Status: ready-for-agent

## Problem Statement

An operator can prepare and release a show through the Manager, but checking a draft on real LEDs currently means changing the live show. Recovering a previous look risks losing work or sending output to hardware that has since been replaced. The operator also needs to adjust brightness in the hall without another show approval.

Existing stands need USB access for firmware changes. Updating a roomful of stands this way is slow, but an unattended update that breaks playback across the room would be worse. The old desktop and enrollment instructions also leave operators with competing setup procedures.

## Solution

Keep the four Manager tabs. Test one draft place on one stand from Timeline, restore a historical show from Release history, and control brightness and firmware from Stands. Keep playback autonomous through outages. A show release always takes priority over firmware maintenance.

Power loss during a firmware update can leave the affected stand unusable and require USB firmware recovery; automatic recovery and data preservation are not guaranteed. Unaffected stands continue playback. Preserve ordinary failure handling and the 120-second rollback when viable. Hardware must establish any data-preservation claims.

Bootstrap each stand with the current recovery-capable updater and its verification key over USB. For subsequent updates, upload a locally signed recovery-capable image, check one playing stand in person, then update a fixed selection sequentially. Retire the old tools in a separate change only after the operator records successful hardware checks.

## User Stories

### Test on device

1. As an operator, I want to pick any draft place, including an excluded or unassigned one, so that I can check its output before completing the room plan.
2. As an operator, I want the assigned stand suggested and a spare selectable, so that I can test away from the live room.
3. As an operator, I want a warning before interrupting live playback, so that I can reconsider the target.
4. As an operator, I want Test to capture my current edits and start from the first cue, so that I know exactly what I am watching.
5. As an operator, I want later edits to stay in the draft until I press Test again, so that a half-finished change never appears on the stand.
6. As an operator, I want to see the target, countdown and connection status and reach End test from every tab, so that I can stop a test while editing elsewhere.
7. As an operator, I want a test to expire locally after two minutes, so that losing Wi-Fi cannot strand a stand in test playback.
8. As an operator, I want a tested stand to rejoin the current show position or return to its offline animation, so that no other stand needs to restart.
9. As an operator, I want late requests and overlapping tests prevented, so that only the stand I expect can be testing.

### Restore previous

10. As an operator, I want to review any historical release, so that I can recover more than the last change.
11. As an operator, I want the historical plan and cues with current live assignments, so that a replacement stand keeps working.
12. As an operator, I want renamed, removed and unmatched places called out, so that I can repair assignments before approval.
13. As an operator, I want a stale review rejected, so that I never approve assignments based on a superseded release.
14. As an operator, I want a fresh revision and synchronized start time, so that the fleet switches together and history stays intact.
15. As an operator, I want my draft preserved and differences from Live visible, so that I can resume editing after recovery.

### Brightness

16. As an operator, I want one fleet slider, so that I can respond to changing room light without approving a release.
17. As an operator, I want to dim a physical stand individually, so that I can correct glare without changing nearby stands.
18. As an operator, I want to see effective brightness and which stands have confirmed it, so that I can distinguish pending changes from unsupported firmware.
19. As an operator, I want brightness to survive reboot and restore, so that an older show or a network outage cannot cause an unexpected jump.
20. As an operator, I want the limits of 0% explained, so that I know which indicators and offline animations remain visible.

### Firmware rollout

21. As a maintainer, I want a documented USB upgrade for existing stands, so that they can verify future updates and retain their identity.
22. As a maintainer, I want release images built and signed off the Manager (in protected GitLab jobs, or locally as a fallback), so that the Manager never needs the signing key.
23. As an operator, I want upload validation before any update starts, so that I can catch incompatible, oversized or incorrectly signed images safely.
24. As an operator, I want a persistent image library with versions and hashes, so that I can identify the exact build I tested.
25. As an operator, I want to remove unused images while retaining history, so that I can manage storage without losing rollout records.
26. As an operator, I want to see why a stand is ineligible, so that I can resolve the problem before maintenance.
27. As an operator, I want to choose the first playing stand, so that I can watch its LEDs during the update.
28. As an operator, I want playback to continue during download and interrupted transfers to resume, so that a short Wi-Fi outage has little effect.
29. As an operator, I want proof that the new build rebooted and resumed the same release, so that a stale status report cannot advance the rollout.
30. As an operator, I want an unconfirmed build to roll back locally when viable, so that an ordinary failed update can recover without the Manager.
31. As an operator, I want to approve or reject the first stand visually after automatic confirmation, so that incorrect colors can stop further updates.
32. As an operator, I want a fixed selection with a Select all eligible shortcut, so that returning stands cannot join unexpectedly.
33. As an operator, I want one stand updated at a time with progress and failure details, so that I can see exactly where work stopped.
34. As an operator, I want to pause, stop, retry or skip safely, so that I can manage maintenance around the show.
35. As an operator, I want an unreachable stand's outcome left unknown until verified, so that silence is never mistaken for a successful rollback.
36. As an operator, I want a Manager restart to preserve progress and require manual resume, so that maintenance cannot restart unnoticed.
37. As an operator, I want show approval available during a rollout, so that maintenance cannot delay a show change.
38. As an operator, I want to return deliberately to an older recovery-capable signed build under the same safeguards, so that I can recover from a visually faulty build without weakening the fallback.
39. As an operator, I want to update a single returning stand in its own rollout, so that working stands need no redundant update.

### Retirement and operations

40. As an operator, I want one German setup and show checklist using the English Manager labels, so that I can follow it on site.
41. As a maintainer, I want to retain USB recovery and BOOT test-network setup, so that removing legacy enrollment preserves field recovery.
42. As a maintainer, I want the Manager and firmware to build without the desktop editor, so that their dependencies are explicit.
43. As a maintainer, I want hardware results recorded before removal, so that I can verify the replacement workflows on real stands.
44. As a hardware contributor, I want the ESPHome example available separately, so that I can consult it without installing its tooling for normal show development.

## Implementation Decisions

### Compatibility and ownership

- Preserve Stage 1 identities, stand numbers, assignments, draft versions, immutable history, stored playback and per-stand authenticated HTTPS polling. Upgrade existing Manager data in place. Keep the Manager authoritative for release selection and the shared clock authoritative for show position (ADRs 0001 and 0002).
- Extend the current poll exchange with optional test, level and firmware offers and the capability, attempt and outcome reports needed to confirm them. Older firmware must still poll and play releases. Missing support must never count as acknowledgement. Retain the current operator authentication and request protections.
- Keep decisions about playback, timeouts and update eligibility testable independently of Wi-Fi, flash and the LED driver. Reuse the shared Rust renderer and PP01 encoding across previews and stands. Preserve all four RGBW channels, including the dedicated white LED.

### Device test lifecycle

- Timeline offers a place picker and a reachable, compatible stand picker. Default to the assigned stand when eligible. Include spares. Confirm live interruption. Refuse an updating target; other stands remain available subject to the single-test rule.
- Capture a consistent draft snapshot, including edits made before Test. Resolve only the chosen place to the target for playback. Do not change assignments, publish a release or overwrite stored playback. Distinguish each test from releases and earlier requests. A deliberate repeat on the same stand replaces the snapshot and restarts the timer.
- A request can start once within 15 seconds of issue. Reject stale, duplicate, superseded or pre-reboot requests. Start at the beginning on receipt, loop locally for 120 seconds and keep normal show timing running underneath. Identify and setup take display priority without pausing the timer.
- Across tabs show target, countdown, pending, confirmed or unreachable state and End test. End test takes effect on the next successful poll. Local expiry, reboot or a new release taking effect also ends testing. Resume at the current show position or show the offline animation when no release applies.
- Allow one active device test across the fleet. If acknowledgement is lost, expire the offer after 15 seconds but reserve the slot until a stop is confirmed or the latest possible local expiry passes (135 seconds from issue). Preserve this protection across reconnects and Manager restarts.

### Restore previous

- Release history stays browsable during a pending release. Wait for its start time before restoring. In a separate review, copy historical places, coordinates, names, inclusion and cues. Match current live assignments by place number, never by name or historical hardware identity.
- Show name changes, places removed from the live plan by the restore, and historical places lacking current assignments. Allow repairs in review without modifying the draft. Require normal validation, including at least one included place and a unique known stand for each included place.
- At approval recheck the live revision and absence of a pending release. Require fresh review if the baseline changed. Use normal approval to create a new immutable revision and a fresh shared start time. Preserve prior history, draft contents and brightness. Show Draft/Live differences when applicable.

### Brightness

- Stands saves on slider release. Fleet brightness ranges from 0 to 100%, default 25%. A stand adjustment ranges from 0 to 100%, default 100%, and follows the hardware across reassignments. Effective brightness is their product: 25% times 80% yields 20%.
- Persist both settings in the Manager. Deliver the effective level on the next successful poll. Distinguish saved, confirmed and unsupported states. Each stand retains the last received effective level through reboot without requiring connectivity.
- Apply the level to all RGBW channels during releases and device tests. At 0% these outputs are dark. Offline animation, status pixel, stand number, Identify and setup displays retain their own levels.

### Firmware images and trust

- Follow ADR 0004. Each stand, including one with an earlier updater, needs USB bootstrap to the current updater before network updates. The running stand must advertise updater capability **4** and `restore_rescue: 1`, implement bounded switch authorization and have a verified, valid, selected running fallback. Earlier updater-4 builds without that extension cannot repair every interrupted selector restore. The supplied USB bootstrap is intended to leave identity, test network and stored show data untouched, but preservation is not assumed until verified on hardware; do not enable hardware Secure Boot.
- Build and sign each release image in the protected GitLab jobs (local signing with the same key remains the fallback). Back up the private signing key separately off the VPS. The Manager and stands need only the public verification key for firmware signatures. Keep signing independent of poll authentication.
- Upload through Stands. Validate ESP32-C3 application format, project, signature and signed size against the 1,966,080-byte slot. Require the signed application to declare recovery support with `PP-RECOVERY-PROTOCOL-4` in an application segment; recheck stored targets before offering them. This image marker differs from the running stand's updater capability 4 and its `restore_rescue` extension. Each marker or reported capability is a build-author assertion, not a proof of correct recovery. Deduplicate using full SHA-256. Upload alone never starts a rollout. Retain images and history across restarts. Allow manual deletion of unused images, protect active images and retain history after deletion.
- Show version and image hash. A deliberate OTA downgrade is allowed only to a signed target with the recovery marker, and uses the same rollout and fallback checks. An older image without that marker is not an OTA target. It would require USB or another separately designed and hardware-verified recovery method; the supplied `firmware.upgrade` uses the same recovery validation, additionally requires `PP-USB-RECOVERY-PROTOCOL-4` in an application segment, and does **not** install such an image. Do not promise preservation of identity or other data for an unimplemented path. A local rollback of an unconfirmed build requires no operator approval.

### Firmware rollout and recovery

- Require an online stand reporting updater 4 with `restore_rescue: 1`, playing the current approved release, a verified and valid running fallback slot selected for boot, and no pending show release. Exclude stands already running the image or showing offline animation, a device test, Identify or setup. Explain exclusions and recheck eligibility before each start. The target's recovery marker does not itself establish that the current stand can safely initiate a trial.
- The operator chooses the first stand. After automatic confirmation require a visual check and explicit approval for this exact image and rollout. Reject stops further updates. Recovery after confirmation requires a separate signed rollout if eligible or USB. Approval survives a pause or Manager restart within that rollout only.
- After approval select a fixed list of remaining targets, optionally all eligible stands. Add no later arrivals automatically. A returning stand can be the first and only target of a fresh rollout with the same checks. Require the trial target to report updater 4 and `restore_rescue: 1` before acknowledging its proof, so an incorrectly declared target is not confirmed or stranded on an older updater.
- Offer version, SHA-256 and download location via polling. Authenticate range requests like polls. Write the inactive slot while playback and polling continue. Resume missing ranges for up to five minutes after interruption. On timeout or reboot during download keep the old firmware and require a fresh attempt.
- Independently verify the full hash, signature and recovery marker on the stand. Recheck the short-lived Manager authorization before selector changes and before reboot, charging request transit time against it. Restore the previous selector rather than retrying a switch without fresh authorization. For ordinary restoration failures, verify the previous slot and reselect it where viable; do not infer recovery after a power interruption. Bind proof and confirmation to the active attempt, stand, image, previous boot and playing release. Never accept stale confirmation.
- Within 75 seconds of initiating reboot the Manager must observe a changed boot ID, expected firmware and resumed playback of the same release. Acknowledge matching proof in a poll reply. The stand rechecks playback and marks the image valid before its local 120-second deadline from boot. Otherwise attempt local rollback when viable; do not assume recovery, especially after power loss. Advance only after the stand reports successful confirmation.
- Update one stand at a time. Show queue position, download progress, reboot, confirmation, rollback and error details. Pause prevents the next start. Stop also withdraws offers and cancels unswitched downloads. Neither interrupts an already authorized reboot or its safety checks.
- Pause on first failure, missing confirmation or newly ineligible target. Silence leaves the outcome unknown. Require definitive device status or recorded operator verification that the stand is powered off or isolated. Withdraw the unresolved attempt before proceeding. Once accounted for, offer Retry, Skip or Stop. Leave skipped stands visibly incomplete. Never bypass first-stand approval.
- Show approval takes priority: pause the queue, cancel unswitched downloads and allow an already rebooted stand to prove the same release or attempt rollback when viable. Recheck eligibility before resuming. Persist progress and decisions. After a Manager restart reconcile outstanding work and continue safety checks, but wait for manual resume before any further start.

### Separate cleanup after hardware sign-off

- Move show encoding, room planning, stand naming and licensed fonts into the Manager package. Use package imports without an editor search path. Preserve independent firmware generation of stand words. Move the native engine build script beside the shared renderer. Update native and WebAssembly builds, font serving, container inputs, ignore rules and tests.
- Remove the editor directory, GTK UI, artwork, desktop packaging, simulation and legacy fleet and release tooling. Preserve the 40C3 palette and bundled fonts in the Manager.
- Remove legacy enrollment and its exclusive helpers. Keep USB test-network provisioning, both current BOOT setup routes and hotspot tests. Retire the ESPHome fleet rollout script, inventory example and instructions. Keep the hardware YAML and secrets example. After checking remaining consumers, make ESPHome an optional installation documented in the reference; retain esptool.
- Rewrite the German README as one checklist: deploy and back up the Manager, provision over USB, test on the travel router, check one stand on site, then operate the show. Use exact English UI labels and link existing deployment detail. Cover recovery, initial USB upgrade, signing key backup and signed rollout separately.
- Replace GTK verification in the English agent instructions with the relocated engine build, full Python suite, WebAssembly build, affected browser controls and separate hardware checklist.

## Testing Decisions

Test externally visible behavior: operator responses, signed exchanges, displayed RGBW frames, persisted settings, boot outcomes and recovery. Avoid assertions about private helpers, database layout or the order of incidental internal calls.

1. **Manager API and native stand polling together.** Extend the existing release, provisioning and signed poll tests. Drive real stand requests through the Manager test client and feed replies back to multiple native stands. Exercise Stage 1 compatibility and data upgrades, snapshot isolation, lost acknowledgements, restore after hardware replacement, stale review, brightness confirmation, and unaffected peers. Reopen persisted state after Manager restarts.
2. **Stand harness.** Extend existing clock, playback, display and polling tests with controlled time, storage and boot outcomes. Probe both sides of the 15-, 120- and 135-second test boundaries, duplicate requests, reboot, display overrides and resumption in sync. Check a white-only cue, proportional dimming, zero, offline reboot and fixed indicator levels.
3. **Firmware through those same boundaries.** Use disposable signing keys and signed test images. Check invalid signatures, changed bytes, wrong project or chip, slot overflow, authenticated ranges, interrupted transfers, stale attempts and cancellation before switching. Reject old or falsely placed recovery markers and missing updater/restore capabilities; accept the declared recovery-capable signed target with the same downgrade safeguards. Exercise the five-minute resume limit, 75-second proof window and independent 120-second rollback deadline. Simulate lost final reports, manual isolation, visual rejection, sequential gating, show approval during download or reboot, restart reconciliation and later single-stand rollouts. Exercise ordinary selector restoration and retries in both slot directions. Existing power-cut models and IDF-source-backed tests are not hardware evidence or a recovery guarantee.
4. **USB provisioning.** Extend existing tests with fake Manager and flashing tool. Verify the one-time upgrade selects the intended build, avoids intended writes to identity and persistent data, and keeps private credentials out of artifacts and logs. Verify actual preservation, flash and boot behavior on hardware.
5. **Browser and build checks.** Exercise Timeline, cross-tab test status, restore review, brightness and rollout controls, including phone-sized Stands, with the WebAssembly preview. Rebuild the native engine and run the full Python suite. For cleanup verify WebAssembly, container and firmware builds without editor dependencies. Preserve geometry, looping, RGBW, image-limit, naming and buffer-limit coverage before deleting mixed legacy tests.
6. **Hardware gate.** On the travel-router test network use at least three real stands for release timing, late joining and outages. Retain the Stage 1 clock-spread and soak checks. Record the tested build, results and explicit operator sign-off in the cleanup implementation ticket: device test and synchronized return, restore with current assignments, brightness after reboot, successful signed rollout with visual approval, and actual rollback of an unconfirmed update. Verify unaffected stands keep playing. Cleanup must wait for this evidence. Venue network checks remain separate.

## Out of Scope

- Replacing clock synchronization, changing the show format, direct stand-to-stand radio or automatic hotspots.
- Live streaming of edits, concurrent device tests, historical assignment rollback by default or brightness embedded in releases.
- Server-side firmware builds, permanent hardware Secure Boot, general semantic-version anti-rollback, automatic fleet enrollment in rollouts or unattended first-stand approval. The recovery-capability gates above are required even when an older version is otherwise allowed.
- User roles, forgetting stands, importing GTK projects, restoring desktop simulation or redesigning the ESPHome hardware reference.
- A new browser automation framework or a local replica of the venue network.

## Further Notes

This spec follows the venue-mode map decisions **Firmware updates through the Manager**, **Test on device, Restore previous and brightness**, and **Retiring the GTK app, enroll.py and hotspot enrollment**. Stage 1 remains the operational baseline. Stage 2 must not block the event. The cleanup decision authorizes planning; it supplies no hardware sign-off.
