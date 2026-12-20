# Sign firmware in a protected GitLab job, never on the Manager

Firmware application images are built and then signed in GitLab CI only for protected release tags, both on a dedicated protected runner; the signing job is started by hand, in a protected environment, with the RSA-3072 key read from GitLab Secrets Manager. The Manager only checks signatures on upload, and each stand independently verifies the signature before switching firmware: HTTPS and a hash supplied by the Manager alone would let a compromised Manager distribute arbitrary code. Signing in CI builds every release from a reviewed, tagged commit with pinned ESP-IDF and Rust versions, without the key living on one operator's laptop. Neither the CI build nor the signing job publishes firmware to stands; an operator still uploads `signed.bin` and starts a **firmware rollout**.

## Considered Options

- **Local signing only** (the earlier decision): the operator built and signed each image on their own machine, with the key backed up offline. Builds depended on one person's setup and tags did not pin what was signed. It remains a fallback with the same key, so stands need no new USB visit if GitLab is unavailable.
- **Signing key on the Manager**: rejected, because a compromised Manager could then sign and distribute arbitrary code.
- **Browser USB setup with unsigned firmware only** (an earlier version of this decision): the Manager's USB panel refused signed stands, so moving to signed firmware needed the command line. Dropped so operators can do a USB setup or USB upgrade with signed images in the browser, accepting that these writes trust the Manager (see Consequences).
- **Signing automatically on every tag**: rejected in favour of a manual job, so a release owner deliberately approves each signature.

## Consequences

Anyone who can change `.gitlab-ci.yml` on a protected ref, create protected `v*` tags, control the `firmware-signing` runner or read the project secrets can obtain a valid signature; the unsigned build runs on that runner too, because the signing job signs its output as it is. Those permissions are restricted to the people responsible for firmware releases. The key is still backed up offline; losing or changing it can require another USB visit to every stand.

Each stand, including an earlier updater-4 build without `restore_rescue: 1`, needs a USB bootstrap of the current recovery-capable build before network updates. The Manager requires both updater 4 and that extension on the running fallback and on the trial proof. Recovery may execute in either image after interrupted selector writes; older updaters cannot safely repair every selector state. We keep USB recovery available without permanently enabling hardware Secure Boot.

An OTA target, including an older version, must be signed and declare `PP-RECOVERY-PROTOCOL-4` in an application segment. This image marker is distinct from the stand's updater 4 and `restore_rescue` reports. The signed declaration is a build-author assertion, not a proof of implementation correctness. Older incompatible images are not OTA targets. Physical reflashing remains possible in principle, but the supplied USB upgrader also requires the distinct `PP-USB-RECOVERY-PROTOCOL-4` marker and refuses incompatible images. A legacy USB downgrade would require a separately designed and hardware-verified procedure; no such procedure or data-preservation guarantee is supplied here.

Power loss during an update can leave the affected stand unusable and require USB firmware recovery; neither automatic power-failure recovery nor preservation of identity, configuration or show data is guaranteed. Unaffected stands continue playback. Ordinary failures still use local rollback within 120 seconds where viable. USB preservation remains unproven until hardware checks.

USB writes through the Manager trust the Manager: a **USB setup** or **USB upgrade** in the browser writes whatever image the Manager supplies, signed or not, without checking it against a key of its own. This is accepted because it reaches only the stand plugged into the operator's computer, one at a time; network updates are still verified by each stand. For independent verification, use the USB upgrader on the command line (`python -m firmware.upgrade --public-key`).
