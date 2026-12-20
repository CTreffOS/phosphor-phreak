# 06: USB upgrade

Spec: [Stage 2](../spec.md), stories 21–22, 41. ADRs 0002 and 0004.

**What to build:** A maintainer can upgrade an existing Stage 1 stand over USB to a build carrying the trusted firmware verifier while preserving its identity and stored playback.

**Blocked by:** 05 (Signed image library)

**Status:** resolved

- [x] Provide the one-time USB upgrade workflow for the intended build and public key. Preserve per-stand credentials, stand number, test network, stored show and settings. Keep USB recovery available without permanently enabling hardware Secure Boot.
- [x] Demonstrate on the stand side that the trusted signed application passes verification and a changed or untrusted image fails. Never advertise installation support before the full update path is available.
- [x] Document upgrade and recovery steps for hardware testing. Verify the ESP-IDF build and use existing fake flashing and Manager tests to check build selection, preservation of persistent data and absence of private credentials in output. Actual flash and boot require ticket 11 evidence.

## Comments

Verification after merging `9b47924`: rebuilt the native engine, 315 tests
passed. ESP-IDF 5.5.6 built the default and signed ESP32-C3 profiles with
hardware Secure Boot and flash encryption off. espsecure 5.6.0 signed and
verified a 1,052,672-byte application with a disposable RSA-3072 key. The
private key was absent from the image (PEM and DER checks). Fake USB wrote
only the verified image and erased boot selectors; the default profile was
rejected before USB. This assumes the existing Stage 1 partition layout.

The native stand core accepted that application and rejected a byte change
and a different signer using espsecure for the host signature check. On the
ESP32-C3 the signed build uses IDF's `esp_secure_boot_verify_sbv2_signature_block`
against the running application's key. Startup logs the result; no poll
advertises installation. No physical flash, boot, recovery, eFuse changes or
deployment. Ticket 11 still needs the on-device verification and playback checks.
