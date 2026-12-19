# 06: USB upgrade

Spec: [Stage 2](../spec.md), stories 21–22, 41. ADRs 0002 and 0003.

**What to build:** A maintainer can upgrade an existing Stage 1 stand over USB to a build carrying the trusted firmware verifier while preserving its identity and stored playback.

**Blocked by:** 05 (Signed image library)

**Status:** ready-for-agent

- [ ] Provide the one-time USB upgrade workflow for the intended build and public key. Preserve per-stand credentials, stand number, test network, stored show and settings. Keep USB recovery available without permanently enabling hardware Secure Boot.
- [ ] Demonstrate on the stand side that the trusted signed application passes verification and a changed or untrusted image fails. Never advertise installation support before the full update path is available.
- [ ] Document upgrade and recovery steps for hardware testing. Verify the ESP-IDF build and use existing fake flashing and Manager tests to check build selection, preservation of persistent data and absence of private credentials in output. Actual flash and boot require ticket 11 evidence.
