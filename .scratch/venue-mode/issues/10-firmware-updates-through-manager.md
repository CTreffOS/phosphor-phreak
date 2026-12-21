# Firmware updates through the Manager

Type: grilling
Status: resolved
Blocked by: 05, 08

## Question

How do **stands** get new firmware through the **Manager** in stage 2, keeping today's safeguards (test on one playing stand first, roll back if unconfirmed, roll out one by one)? The protocol reserves a `firmware` {version, sha256, url} response field and `GET /stand/v1/firmware/<sha>` fetched in ranges and signed like a poll (see [Stand ↔ Manager protocol](05-stand-manager-protocol.md)). The firmware rollback check (`pending_firmware`) stays (see [Stand states](06-stand-states.md)). Decide: how a firmware image reaches the Manager (upload in the UI, built on the VPS?); whether images are signed beyond TLS, given the build now holds no secret (see [Per-stand USB provisioning script](08-usb-provisioning-script.md)); how the stand confirms (poll field, while playing a release, within 120 s); how the Manager picks the test stand and paces the rollout; what happens to a stand mid-download when Wi-Fi drops; and what the operator sees on the Stands tab.

## Answer

### Image and trust

- Each Stage 1 stand needs one USB update to install the updater and public verification key. Keep USB recovery available. Build and sign one application image locally with ESP-IDF; back up the signing key separately, off the VPS. See [current ADR 0006](../../../docs/adr/0006-protected-tags-authorize-firmware-bundles.md).
- Upload in Stands. Validate ESP32-C3 application format, project, signed size against the 0x1e0000-byte slot and signature. Deduplicate by full SHA-256. Upload never starts an update. Persist images and rollout history across restarts; allow manual deletion of unused images while retaining history. Warn on deliberate downgrades and apply the same checks to older signed builds.

### First stand and selection

- The operator picks one online, compatible stand playing the current approved release. Recheck before each update. Exclude stands already on the image, offline animation, device tests, Identify and setup displays. No pending show release. Refuse device tests on an updating stand; allow them elsewhere. Spares need an actual place in a playing release or USB.
- After automatic confirmation, require an in-person visual check and explicit approval for this exact image and rollout. Reject stops the rollout; recover explicitly via the normal signed update process if eligible, or USB. Automatic rollback has ended by this point.
- Select a fixed list of remaining stands, with Select all eligible and exclusion reasons. Never add returning stands automatically. A later rollout requires its own first-stand check, even for one returning stand, which can be the first and only target.

### Transfer, confirmation and rollback

- Use the [stand protocol](05-stand-manager-protocol.md) firmware offer and authenticated HTTPS range requests. Keep playing while writing the inactive slot. Resume missing ranges for up to five minutes after a Wi-Fi interruption. On timeout or reboot during download keep the old firmware and require a fresh attempt.
- Verify the full image hash and signature on the stand and recheck authorization before switching. Require a viable rollback slot. Within 75 seconds of initiating reboot, the Manager must see a changed boot ID, expected firmware and resumed playback of the same release. Acknowledge matching proof in a poll reply. The stand rechecks playback and marks the image valid before its local 120-second deadline from boot, otherwise rolls back. Advance only after the stand reports successful confirmation.
- Update one at a time. Pause on the first failure, missing confirmation or newly ineligible target. Never infer rollback from silence. Resolve an unknown outcome by device report or explicit operator verification of power-off or isolation; record isolation and withdraw the attempt before proceeding. Offer Retry, Skip (visibly incomplete) or Stop once accounted for. Never bypass first-stand approval.

### Operator controls

- Stands shows validation, version, image hash, first-stand approval, queue position, download progress, reboot, confirmation, rollback and error details. Pause prevents the next start. Stop also withdraws outstanding offers and cancels unswitched downloads. Neither interrupts an authorized reboot or its safety checks.
- Show approval always takes priority. Pause the rollout, cancel unswitched downloads and let a rebooted stand prove playback of the same release or roll back. Recheck eligibility before resuming.
- Persist progress and visual approval across pauses and Manager restarts. On restart reconcile with stands, continue safety checks and require manual resume before starting further updates.
