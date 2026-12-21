# 01: Signed firmware bundles end to end

Status: resolved

**Spec:** [Firmware bundles independent of Manager image builds](../spec.md)

**What to build:** An operator can import one fully verified signed firmware
bundle, retain it across Manager upgrades and backups, select it for browser USB
setup or USB upgrade, and use the same application for a separately started
network firmware rollout. The same bundle supports verified offline installation
and recovery, without an unsigned default.

**Blocked by:** None (can start immediately).

- [x] Define a versioned complete bundle containing the signed application,
      matching USB support files and a signed manifest covering every file,
      firmware version and source commit.
- [x] Provide bundle assembly and verification using established libraries and
      the existing signing key format, with disposable keys for tests.
- [x] Enforce current image compatibility, recovery and size checks, strict
      bounded bundle parsing and atomic rejection of malformed or altered data.
- [x] Provide manual operator import and persistent storage of each complete
      bundle, with inclusion in Manager backups and restoration.
- [x] Make exact re-imports idempotent and reject changed bundle contents for a
      previously recorded version, including after payload deletion.
- [x] Migrate existing storage without losing image records, duplicate legacy
      versions or rollout history; do not invent missing support files.
- [x] Browser USB setup and USB upgrade use the selected bundle's own files.
      Remove the unsigned standard-firmware option and explain an empty library.
- [x] Preserve existing USB write boundaries, partition checks, standalone
      flashing-library hosting and operator-controlled rollout safeguards.
- [x] Extend offline tooling to verify and consume this same bundle, retaining
      the existing local signing fallback without republishing a used version.
- [x] Prove the behavior through Manager HTTP/storage tests, browser USB
      controls and offline-tool tests; include tampering, metadata mismatch,
      restart, deletion, backup restoration and legacy image-only cases.
- [x] Record real-device USB setup and USB upgrade results, or clearly identify
      hardware verification as outstanding before operational use.
- [x] Keep the existing Docker-produced files available until ticket 03; do not
      remove a build dependency before the replacement path is usable.

## Comments

### Review follow-up against `a6cb5e1` (SPEC1, SPEC4, SPEC5)

- The signed manifest previously admitted arbitrary bootloader bytes. Ten
  invalid cases reproduced this, including a different chip, a damaged digest
  and a segment length masked by esptool padding. Verification now checks
  the C3 RAM image, descriptor, entry point, bounds, checksum and digest.
  Esptool generates the test images. A separate local check assembled and
  verified all four ticket 03 ESP-IDF 5.5.6 outputs (version `0.0.0`, 20,912-byte
  bootloader) with a disposable signing key. Hardware compatibility remains
  unverified.
- Legacy HTTP import returned 201 for new bytes under an existing version.
  It now rejects that conflict before and after deletion and restart. The
  migration fixture seeds duplicate history and confirms exact restoration
  and unchanged rollout history.
- Chromium reproduced the incompatible-layout message recommending an
  equally incompatible offline upgrade. It now checks the matching-layout
  requirement and recovery reference. The USB setup plan takes the complete
  selected bundle and identity. The offline flash command belongs only to
  the verified bundle; the old build reader is used solely by the exporter.
  Browser selection shares one eligibility check, and both forms call
  `uploadBundle`.

### Original implementation

- Claimed on `feature/firmware-bundles-01-signed-bundles`, based on integration
  commit `c833053306d23a4eafdb980157f0d8a02350bfc4`; clean worktree confirmed.
- TDD seams are those approved in the spec: operator HTTP and persisted storage,
  browser USB controls/write plans, and offline bundle tools. Test signing keys
  are disposable. No release/auth workflow or Docker-stage changes in this ticket.
- Initial red: importing a complete bundle through `/api/firmware` returned
  HTTP 400, `Send a signed application image.` Existing image-only tests
  (7) and deployment/backup tests (6) still pass with the backend extension.

## Answer

Implemented complete signed bundles through operator import, durable storage,
browser USB selection and offline tools. The format and assembly contract are in
[`docs/firmware-bundle.md`](../../../docs/firmware-bundle.md).

### Behavior and compatibility

- Format 1 is a bounded ZIP with a canonical signed manifest and exactly four
  installation files. `cryptography` verifies RSA-3072/PKCS#1 v1.5/SHA-256 with the
  existing public key; the application retains all established ESP-IDF checks.
- Application identities and rollout references remain unchanged. New tables keep
  immutable bundle/version reservations separately from deletable payloads.
  Payloads are SQLite BLOBs, covered by the existing online backup. Legacy duplicate
  versions, deleted legacy identities and rollout history survive migration and
  conflicting imports are refused.
- Browser USB uses only complete signed bundles, fetching every selected bundle's
  own support files. Empty-library import remains usable. Legacy image-only entries
  remain network-only; import does not start a rollout.
- Offline setup requires `--bundle` and `--public-key`; upgrade accepts that same
  bundle and retains the signed local-build fallback. Bundle upgrade reads and
  matches the stand's partition table before any write. Upgrade writes remain the
  recovery marker, selectors and application only. Setup preserves bundle flash
  header settings and leaves NVS untouched. Existing `just flash*` recipes now use
  the package entry point.
- Existing Docker export and release/auth workflows are unchanged for tickets
  03 and 02 respectively. No push, tag, release, deployment or fleet update made.

### Verification

- Red → green: bundle HTTP import, bundle library/assembly, offline bundle input,
  removal of unsigned CLI default, browser bundle loading/guidance, and preserving
  offline flash headers. Regression tests cover tampering, malformed metadata,
  bounds, atomic storage-failure rollback, restart, deletion, backup restoration,
  legacy duplicate/history migration, explicit rollout and in-use deletion.
- `sh firmware/build-engine.sh`: pass.
- `sh manager/build-wasm.sh`: pass.
- `uv run --locked ruff check`: pass.
- `uv run --locked python -m unittest discover -s tests`: **500 tests pass**.
- Frontend oxlint, TypeScript, six Node tests and Vite production build: pass.
- Playwright `tests/browser_usb_bundles.py`: pass, including import, two-bundle
  switching, matching-file requests, setup/upgrade confirmation, partition refusal,
  no baked-manifest fetch, Room reassignment and Timeline playback smoke.
- Existing `tests/browser_device_test_retry.py`: red on the removed static/unsigned
  assumptions, then green with current bundle expectations; device-test retries,
  Room, Timeline, brightness and themes pass.
- Existing `tests/browser_firmware_download.py`: pass for phone-sized legacy
  firmware rollout controls, sequential offers, pause and stop.
- `git diff --check`: pass.

`uv` was initially absent; it was installed into a disposable tools directory.
Locked checks used `UV_PROJECT_ENVIRONMENT=/tmp/opencode/firmware-bundles-locked-env`
and `/tmp/opencode/firmware-bundles-test-tools/bin/uv`. Frontend commands used
`corepack pnpm exec` because nested `pnpm run build` cannot find `pnpm` on PATH.
Python tests emit existing connection ResourceWarnings; Vite emits dependency
directive/runtime-font warnings, but all gates succeed.

Independent review found no blocking defects. Its malformed-ZIP64-offset edge
case was reproduced red (`OverflowError`), then fixed to reject as `ValueError`
so operator import returns a validation error rather than HTTP 500. The focused
regression is green. Stale development/agent USB guidance was updated, and bundle
deletion now explains that the version remains reserved.

**Hardware NOT tested:** USB transport in browser tests and esptool calls in
offline tests are simulated. Real-device USB setup, USB upgrade, playback,
single-stand network update, recovery and rollback checks remain required before
operational use. Software completion is not hardware sign-off.

### Contract for ticket 02

- Operator POST `/api/firmware` accepts JSON `{"bundle": "<base64 ZIP>"}`.
  The existing application-only API remains compatible for legacy network tools;
  the new CI upload-only route should require the bundle form and call the same
  transaction/validation/immutability seam, not grant operator access.
- `firmware.bundle.verify(data, pem)` returns the verified manifest/files,
  application, version, source commit and transport-independent bundle identity.
  `manager.firmware.MAX_BUNDLE_SIZE` is 3 MiB; bound JSON/base64 streams as well.
- Canonical manifest schema, fixed filenames/roles/offsets and signing details
  are documented in the format guide. Assembly consumes already-signed
  `signed.bin`, matching `phosphor_phreak.bin`, bootloader, partition table and
  `ota_data_initial.bin`. Never execute artifact-supplied assembly scripts in the
  isolated signing job. Publish/retry the exact existing signed archive.
- GET `/api/firmware/{application-sha}/bundle/manifest.json` and sibling declared
  filenames are operator download routes, not CI permissions. Library rows add
  `bundle`, `bundle_id` and `source_commit` only when complete payloads exist.
- Protected-tag creation alone is the approved final publication authorization.
  Ticket 02 must replace the old reviewer-based policy/workflow and add exact-route
  upload authentication/proxy isolation; neither publication nor upload starts a
  firmware rollout.

### Independent verification follow-up against `a99d786`

Three signed images with intersecting load ranges passed the old verifier.
The verifier now rejects intersections between declared nonempty RAM ranges
`[start, end)` in any order. Both adjacent boundaries pass. This compares
declared addresses only; it does not model physical memory aliases or execute
the bootloader. Existing chip, integrity, RAM region, alignment, descriptor,
entry point and archive limits remain in force. The signing workflow pins the
updated verifier.

All 32 focused and 521 full Python tests passed with the full run using local
Traefik. Locked Ruff, actionlint and `git diff --check` passed. Reassembled
ticket 03's ESP-IDF 5.5.6 build (`0.0.0`) with a disposable signing key and
verified all four files byte-for-byte, including the 20,912-byte bootloader.
Docker, hosted repository configuration and Actions, and hardware acceptance
remain open as recorded in ticket 03.
