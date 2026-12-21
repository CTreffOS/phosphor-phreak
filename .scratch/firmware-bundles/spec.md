# Firmware bundles independent of Manager image builds

Status: resolved

Software implementation and local checks are complete. See [final verifier
checks](issues/01-signed-bundles-end-to-end.md#independent-verification-follow-up-against-a99d786)
and [publication checks](issues/02-automatic-tag-publication-and-delivery.md).
Docker image and volume replacement, hosted Actions and repository/environment
setup, live proxy and delivery verification, and real-device USB, playback and
one-stand network acceptance remain outstanding. This status covers local
software verification only.

## Problem Statement

Building a Manager Docker image also compiles ESP32 firmware using ESP-IDF.
This makes ordinary Manager changes expensive in time, memory and runner disk
space. Firmware publication and Manager deployment are unnecessarily coupled.

Browser USB setup and USB upgrade currently depend on installation files baked
into that image. Simply removing the firmware build would break both workflows.
The unsigned USB default and separately signed update image also give operators
two competing firmware paths.

## Solution

Build and publish a complete signed firmware bundle independently of the Manager
image. Creating a protected version tag is the deliberate release authorization:
it automatically triggers building, signing, GitHub Release publication and
upload-only delivery to the deployed Manager. There is no separate manual
workflow dispatch, environment reviewer approval or publication approval.

The Manager stores verified bundles for browser USB setup, USB upgrade and
operator-controlled network firmware rollouts. GitHub Releases provide the same
bundle for offline installation and recovery. Publication and upload never
start a firmware rollout.

## User Stories

1. As a Manager contributor, I want image builds without ESP-IDF, so that ordinary changes use less time and runner capacity.
2. As a firmware contributor, I want relevant PRs to compile the real ESP32 firmware, so that platform-specific compilation failures are caught.
3. As a Manager contributor, I want unrelated PRs to skip that expensive compile, so that checks remain focused.
4. As a firmware maintainer, I want creating a protected version tag to authorize publication, so that I do not approve the same release twice.
5. As a firmware maintainer, I want the version derived from the tag, so that firmware, bundle and GitHub Release agree.
6. As an operator, I want the source commit recorded with each bundle, so that I can trace the build I installed.
7. As a firmware maintainer, I want published versions to be immutable, so that a version always identifies the same bundle.
8. As an operator, I want identical uploads to be safe retries, so that a lost response does not force a new version.
9. As an operator, I want automatic delivery into the Manager library, so that I do not manually transfer every release.
10. As an operator, I want CI upload access isolated from operator access, so that its credential cannot control my show or stands.
11. As an operator, I want the Manager to verify every installation file, so that a valid application cannot conceal altered USB support files.
12. As an operator, I want one signed bundle for USB setup and USB upgrade, so that neither depends on an unsigned default.
13. As an operator, I want the same signed application available for network firmware rollouts, so that the tested build is the deployed build.
14. As an operator, I want to choose when a firmware rollout starts, so that publication never interrupts playback.
15. As an operator, I want bundles to survive Manager upgrades, restarts and backup restoration, so that installation files remain available.
16. As an operator, I want a useful empty-library message, so that a new Manager explains why USB installation needs a bundle.
17. As a maintainer, I want a downloadable GitHub Release bundle, so that Manager downtime does not remove offline recovery.
18. As a maintainer, I want failed delivery retried with the already-signed artifact, so that transient downtime does not change release identity.
19. As a maintainer, I want the signing key confined to the signing job, so that neither the Manager nor the delivery job can sign firmware.
20. As an operator, I want existing images and rollout history preserved, so that introducing bundles does not discard operational data.

## Implementation Decisions

### Release authorization and identity

- Accept only protected tags matching the existing stable version convention,
  such as v1.4.0, whose commits are reachable from the protected default branch.
  Embed 1.4.0 in the application and bundle; enforce the existing descriptor
  length limit. Record the full source commit in the signed bundle metadata.
- Authority to create the protected tag is sufficient to trigger build, signing,
  GitHub Release publication and upload-only delivery. Do not add a manual
  dispatch or required-reviewer gate. Keep a tag-restricted signing environment
  for secret scoping, without a separate approval requirement.
- Restrict release jobs to the canonical repository and eligible protected
  refs. PR checks and unprotected refs must not receive release credentials.
- Protect version tags against replacement and deletion, and do not overwrite
  published release assets. Once a version has been published, any changed
  bundle requires a new version.
- Treat bundle identity as the signed manifest and its complete declared file
  contents, not merely the application hash. An identical bundle upload is
  idempotent. Reject different contents for an already-recorded version,
  including after its stored payload has been deleted. Preserve the version
  reservation with history.
- Preserve existing image records and rollout references. Legacy duplicate
  versions must not be silently relabeled, removed or assigned new contents.
  Migration tests must establish that incoming conflicting bundles are refused
  without damaging those records.

### Complete signed bundle

- Include the signed application, matching bootloader, partition table, initial
  OTA selector data, and a versioned manifest describing their roles, sizes,
  hashes, firmware version and source commit.
- Retain the application's established ESP-IDF signature and all existing chip,
  project, slot-size and recovery-capability checks. Additionally sign the
  manifest using an established signing library and the existing trusted key;
  verify the manifest and every declared file before committing an upload.
- Use one signed application for initial USB setup, USB upgrade and network
  updates. An unsigned application may exist as an intermediate build input,
  but is not a second operator-facing installation choice.
- Implement bounded, strict bundle parsing. Reject missing or duplicate entries,
  unexpected installation roles, invalid sizes or offsets, unsafe archive paths,
  malformed metadata, mismatched versions and any invalid signature or hash.
  Failed validation must not leave a partially usable bundle in the library.
- Keep each bundle's installation files together with its application in
  persistent Manager storage, covered by the existing backup workflow. Never
  combine the support files from one firmware version with another application.
- Extend offline tooling to verify and use the same bundle without fetching
  installation files from a running Manager. Preserve existing local-signing
  fallback capability without allowing an existing published version to change.

### Manager upload and USB behavior

- Add a dedicated upload-only API authenticated with a separate bearer secret.
  It must not grant image listing, download, deletion, provisioning, show
  changes, rollout control or any other operator capability.
- Expose exactly that route through the deployment proxy without operator Basic
  Auth; verify its credential inside the Manager. Existing operator and stand
  authentication boundaries remain unchanged. Do not give CI the operator
  password, fleet key or per-stand credentials.
- Keep the public firmware verification key on the Manager; never deploy the
  private signing key there. Missing verification or upload configuration fails
  closed. Bound upload sizes to accommodate the complete bundle.
- Manual operator import remains available for offline or failed-CI delivery.
  Both import paths use the same bundle validation and immutability rules.
- Browser USB setup and USB upgrade select uploaded signed bundles. Remove the
  unsigned standard-firmware option and reliance on container-baked firmware.
  With an empty library, explain how to import a bundle without disabling
  unrelated Manager controls.
- Continue self-hosting the browser flashing library. Preserve existing USB
  write boundaries: setup installs the bundle's bootloader and partition table;
  upgrade retains the stand's bootloader and checks its partition layout.
  Do not broaden compatibility claims for custom or older bootloaders.
- Retain legacy signed-image records for existing network rollouts. Do not
  synthesize missing USB support files or present image-only records as complete
  installation bundles.

### CI and delivery isolation

- Keep three separate responsibilities: a secret-free firmware build, isolated
  signing and bundle assembly, and publication/delivery.
- Use fresh GitHub-hosted runners. The signing job consumes only artifacts from
  its own workflow run, does not check out repository code, and receives no
  Manager credential. Do not execute artifact-supplied scripts during signing.
- Publication/delivery receives only the permissions and upload credential it
  needs, never the signing key. Publish the exact same signed bundle to GitHub
  Releases and the Manager.
- A failed Manager upload is a visible workflow failure, not a rollback or
  deletion of the GitHub Release. Retrying publication or delivery reuses the
  exact signed artifact; it must not overwrite assets or silently re-sign a
  published version. Retain the durable Release asset as the recovery source
  after temporary workflow artifacts expire.
- Remove ESP-IDF and its firmware export stage from Manager Docker builds.
  Keep the shared Rust engine's WebAssembly build for Timeline previews, the
  frontend build and the self-hosted browser flashing library.
- Add a separate, secret-free ESP-IDF PR compile check, selected by firmware
  sources and all effective build dependencies, including shared inputs and
  build/workflow configuration. Unrelated Manager changes skip the expensive
  compile. The compile-only check does not publish or sign anything.

### Policy and deployment transition

- This explicitly changes the existing signing policy: separate reviewer
  approval is replaced by protected-tag creation as release authorization.
  Replace the existing signing ADR when implementing this change, preserving
  its still-applicable key isolation, recovery and operator-controlled rollout
  decisions and documenting the changed trust boundary.
- Deploy bundle support, the public key, upload-only routing and the dedicated
  secret before creating the first tag that automatically delivers a bundle.
  Removing required reviewers from the signing environment and protecting tag
  creation/update/deletion are explicit repository settings tasks, not effects
  of adding an environment name to workflow YAML.
- Preserve playback autonomy and the existing first-stand visual approval
  during firmware rollouts. Removing release-signing approval does not remove
  that operational rollout safeguard.

## Testing Decisions

Test externally visible behavior rather than private helper structure. Reuse
the current Manager HTTP tests, persisted-storage tests, browser USB tests,
firmware-tool tests and workflow/deployment checks; do not introduce a new test
framework.

1. Upload real test-key-signed bundles through the operator and CI HTTP
   boundaries. Cover valid imports, malformed or tampered files and metadata,
   missing verification configuration, oversized payloads and atomic rejection.
2. Verify the CI credential can upload but cannot list or retrieve images,
   provision stands, change shows, delete firmware or initiate a rollout.
   Exercise proxy routing as well as application-level authentication.
3. Repeat identical imports, lose the first response, restart the Manager,
   delete payloads, and restore backups. Confirm safe retries, permanent version
   reservations and rejection of changed application or support files.
4. Exercise browser selection of multiple bundles with their own USB support
   files, empty-library guidance, legacy image-only records, USB setup and USB
   upgrade write plans. Verify offline tooling accepts the same signed bundle.
5. Verify the tag-derived version, commit metadata, protected-tag/default-branch
   restrictions, absence of separate approval gates, job secret separation,
   artifact reuse and non-overwriting publication. Test failed delivery and
   retry without signing again.
6. Verify Docker builds without ESP-IDF or a pre-existing firmware bundle;
   preview assets and the flashing library remain self-hosted. Check positive
   and negative PR path-filter cases, including shared firmware dependencies.
7. Run the repository's native engine and WebAssembly builds, Python lint and
   unit suite, frontend checks and affected browser controls. Exercise Room
   assignments and Timeline playback to rule out show regressions.
8. On real hardware, verify signed-bundle USB setup, USB upgrade, playback and
   a single-stand network update before fleet rollout. Preserve existing
   recovery and rollback checks; simulated tests are not hardware sign-off.

## Out of Scope

- Automatic firmware rollouts or removal of first-stand visual approval.
- Firmware builds on the Manager, signing keys on the VPS, hardware Secure
  Boot changes, key rotation or new cryptographic primitives.
- A general-purpose CI administration API or replacement of operator auth.
- Show formats, cue encoding, assignments, playback timing and fleet enrollment.
- New guarantees for legacy/custom bootloaders, power-failure recovery or
  preservation of stand data without hardware verification.
- Replacing existing release history or retroactively republishing legacy
  images as complete signed bundles.

## Further Notes

The final authorization decision supersedes the earlier interview recommendation
to retain signing approval. Protected-tag creation is the only human release
authorization; publication and Manager upload follow automatically.

Implementation is split into three dependency-ordered tickets. This document
records the approved design; it does not claim that workflows, environment
settings or the deployed Manager have already changed.
