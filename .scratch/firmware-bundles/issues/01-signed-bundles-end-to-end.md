# 01: Signed firmware bundles end to end

Status: ready-for-agent

**Spec:** [Firmware bundles independent of Manager image builds](../spec.md)

**What to build:** An operator can import one fully verified signed firmware
bundle, retain it across Manager upgrades and backups, select it for browser USB
setup or USB upgrade, and use the same application for a separately started
network firmware rollout. The same bundle supports verified offline installation
and recovery, without an unsigned default.

**Blocked by:** None (can start immediately).

- [ ] Define a versioned complete bundle containing the signed application,
      matching USB support files and a signed manifest covering every file,
      firmware version and source commit.
- [ ] Provide bundle assembly and verification using established libraries and
      the existing signing key format, with disposable keys for tests.
- [ ] Enforce current image compatibility, recovery and size checks, strict
      bounded bundle parsing and atomic rejection of malformed or altered data.
- [ ] Provide manual operator import and persistent storage of each complete
      bundle, with inclusion in Manager backups and restoration.
- [ ] Make exact re-imports idempotent and reject changed bundle contents for a
      previously recorded version, including after payload deletion.
- [ ] Migrate existing storage without losing image records, duplicate legacy
      versions or rollout history; do not invent missing support files.
- [ ] Browser USB setup and USB upgrade use the selected bundle's own files.
      Remove the unsigned standard-firmware option and explain an empty library.
- [ ] Preserve existing USB write boundaries, partition checks, standalone
      flashing-library hosting and operator-controlled rollout safeguards.
- [ ] Extend offline tooling to verify and consume this same bundle, retaining
      the existing local signing fallback without republishing a used version.
- [ ] Prove the behavior through Manager HTTP/storage tests, browser USB
      controls and offline-tool tests; include tampering, metadata mismatch,
      restart, deletion, backup restoration and legacy image-only cases.
- [ ] Record real-device USB setup and USB upgrade results, or clearly identify
      hardware verification as outstanding before operational use.
- [ ] Keep the existing Docker-produced files available until ticket 03; do not
      remove a build dependency before the replacement path is usable.
