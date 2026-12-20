# 05: Signed image library

Spec: [Stage 2](../spec.md), stories 22–25, 38. ADR 0003.

**What to build:** A maintainer can build and sign one ESP32-C3 application locally. An operator can upload it to Stands, inspect its identity and manage images without initiating any firmware changes.

**Blocked by:** None (can start immediately)

**Status:** resolved

- [x] Document a reproducible ESP-IDF signing workflow and separate private key backup off the VPS. Supply only public verification material to the Manager and stands. Keep signing independent of poll authentication and private credentials out of artifacts, logs and Git.
- [x] Protect uploads and deletions as operator actions. Validate application format, chip, project, signature and signed size against the 1,966,080-byte slot. Deduplicate using full SHA-256.
- [x] Show validation results, version and image hash in Stands. Persist images across restarts. Permit deletion of unused images only, retaining historical identity for rollout records. Upload alone never offers an update.
- [x] Test with disposable keys and valid signed images, wrong signer, modified bytes, wrong project or chip, size boundary, duplicate upload and restart.
- [x] Apply the approved recovery-capable-only OTA policy to older versions as well: require the signed target image marker `PP-RECOVERY-PROTOCOL-4` in an application segment on upload and when rechecking stored images. The marker is distinct from the running stand's updater-4 / `restore_rescue: 1` capability; it is an assertion by the trusted build author, not proof.
- [x] The supported USB upgrader also requires the separate `PP-USB-RECOVERY-PROTOCOL-4` image marker. Do not claim that it can flash older incompatible images or preserve their data using an unimplemented alternative.
- [x] Exercise upload, inspection and deletion in the browser.

## Comments

Verification: built native and WebAssembly engines. ESP-IDF 5.5.6 built the
ESP32-C3 application with `sdkconfig.signed`; espsecure 5.6.0 signed and
verified a 1,052,672-byte image with a disposable key. The Manager test client
accepted it as version 0.4.0. After merging `c65aa8f`, all 293 tests passed;
native, WebAssembly and signed-profile ESP-IDF builds passed again. No deployment
or flash.

Integration: ticket 07 should reference `firmware_files(sha256)` from active
work (foreign keys enabled; deletion returns 409 on conflict). Historical
records can reference `firmware_images(sha256)` after the bytes are deleted.
There are no active rollouts to exercise in ticket 05.

- 2026-12-20: The operator approved recovery-capable-only OTA downgrades. Manager tests reject marker-3 and unmarked images on upload and when already stored, including markers outside application segments; marker-4 targets are accepted. The USB installer separately rejects images lacking its PPR4-support marker before any USB call. The native/Manager suite passed 451 tests, including IDF-source-backed selector checks; signed and unsigned ESP-IDF 5.5.6 builds, a disposable-key signature check, a fake-esptool installer run and the synthetic firmware browser check passed. No device was flashed or deployment performed.

- 2026-12-20: Revised risk acceptance: power loss during update can require USB recovery; automatic recovery and preservation of identity or other data are not guaranteed. Other stands continue playback. USB data preservation needs hardware evidence. Signed compatibility gates remain required.

- 2026-12-20: At `1f84d09`, `tests/browser_firmware_download.py` passed with images seeded in the database. A separate 390 × 844 Chromium check exercised the library against a temporary local Manager: it rejected an unsigned synthetic image, accepted the same image signed by a disposable trusted key, showed version, byte size and full SHA-256, retained the image after page reload, and deleted it through Stands. The library stayed empty on reload after deletion, and upload left the update status at “No update started.” The `test_manager_firmware.Firmware` tests passed again. No hardware was used.

- Stage 2 review follow-up: the Manager declares its direct `cryptography`
  dependency. Firmware verification still uses the established checks.
