# 05: Signed image library

Spec: [Stage 2](../spec.md), stories 22–25, 38. ADR 0003.

**What to build:** A maintainer can build and sign one ESP32-C3 application locally. An operator can upload it to Stands, inspect its identity and manage images without initiating any firmware changes.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] Document a reproducible ESP-IDF signing workflow and separate private key backup off the VPS. Supply only public verification material to the Manager and stands. Keep signing independent of poll authentication and private credentials out of artifacts, logs and Git.
- [ ] Protect uploads and deletions as operator actions. Validate application format, chip, project, signature and signed size against the 1,966,080-byte slot. Deduplicate using full SHA-256.
- [ ] Show validation results, version and image hash in Stands. Persist images across restarts. Permit deletion of unused images only, retaining historical identity for rollout records. Upload alone never offers an update.
- [ ] Test with disposable keys and valid signed images, wrong signer, modified bytes, wrong project or chip, size boundary, duplicate upload and restart. Exercise upload, inspection and deletion in the browser.
