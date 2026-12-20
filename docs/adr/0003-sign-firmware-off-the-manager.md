# Sign firmware independently of the Manager

The operator signs application images locally with a private key kept and backed up off the VPS. The Manager checks signatures on upload, and each stand independently verifies the signature before switching firmware. HTTPS and a hash supplied by the Manager alone would let a compromised Manager distribute arbitrary code.

## Consequences

Each stand, including an earlier updater-4 build without `restore_rescue: 1`, needs a USB bootstrap of the current recovery-capable build before network updates. The Manager requires both updater 4 and that extension on the running fallback and on the trial proof. Recovery may execute in either image after interrupted selector writes; older updaters cannot safely repair every selector state. We keep USB recovery available without permanently enabling hardware Secure Boot. Losing the signing key can require another USB visit to every stand.

An OTA target, including an older version, must be signed and declare `PP-RECOVERY-PROTOCOL-4` in an application segment. This image marker is distinct from the stand's updater 4 and `restore_rescue` reports. The signed declaration is a build-author assertion, not a proof of implementation correctness. Older incompatible images are not OTA targets. Physical reflashing remains possible in principle, but the supplied USB upgrader also requires the distinct `PP-USB-RECOVERY-PROTOCOL-4` marker and refuses incompatible images. A legacy USB downgrade would require a separately designed and hardware-verified procedure; no such procedure or data-preservation guarantee is supplied here.

Power loss during an update can leave the affected stand unusable and require USB firmware recovery; neither automatic power-failure recovery nor preservation of identity, configuration or show data is guaranteed. Unaffected stands continue playback. Ordinary failures still use local rollback within 120 seconds where viable. USB preservation remains unproven until hardware checks.
