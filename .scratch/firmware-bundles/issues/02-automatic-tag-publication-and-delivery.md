# 02: Publish and deliver firmware bundles from protected tags

Status: resolved

**Spec:** [Firmware bundles independent of Manager image builds](../spec.md)

**What to build:** An authorized maintainer creates a protected version tag and
the workflow automatically builds, signs, publishes the immutable bundle as a
GitHub Release asset and uploads it into the Manager library. No additional
approval is needed and no firmware rollout starts.

**Blocked by:** 01: Signed firmware bundles end to end.

- [x] Trigger automatically from protected stable version tags in the canonical
      repository, checking version syntax, descriptor limits and ancestry on
      the protected default branch.
- [x] Derive the application and bundle version from the tag and include the
      full source commit in the signed metadata.
- [x] Separate secret-free build, isolated signing and publication/delivery.
      Use fresh hosted runners and same-run build artifacts.
- [x] Keep the signing job free of repository checkout, artifact-supplied
      executable scripts and Manager credentials. Keep the delivery job free
      of the signing key.
- [x] Use a tag-restricted signing environment without required reviewers or
      another manual release gate. Tag creation is sufficient authorization.
- [x] Add a dedicated upload-only Manager credential and endpoint, with exact
      proxy routing and fail-closed configuration. Never reuse operator or
      fleet credentials.
- [x] Prove that this credential cannot list/download/delete images, provision
      stands, change shows, control rollouts or access other operator routes.
- [x] Publish the same signed bundle to GitHub Releases and the Manager; reject
      asset replacement and conflicting reuse of a published version.
- [x] Report failed Manager delivery clearly while retaining the Release asset.
      Retry with the existing signed bundle, not a rebuilt or re-signed image.
- [x] Ensure neither signing, publication nor upload starts a firmware rollout
      or removes the first-stand visual approval safeguard.
- [x] Replace the existing signing ADR to record protected-tag authorization
      instead of separate reviewer approval, retaining still-valid key,
      recovery and USB trust boundaries.
- [x] Document repository settings for restricted tag creation and protected
      update/deletion, removal of signing-environment reviewer requirements,
      verification-key installation and upload-secret provisioning.
- [x] Document and verify deployment ordering: the Manager must support bundles
      and scoped upload routing before the first automatically delivered tag.
- [x] Cover workflow boundaries, signing/publication interoperability, upload
      authentication, version conflicts and delivery retry in focused tests.
      Report hardware or live-deployment checks not performed.

## Comments

### Review follow-up against `a6cb5e1` (SPEC2, SPEC3, standards)

- The local HTTP fixture reproduced publication while immutability was off.
  GitHub's [repository endpoint](https://docs.github.com/en/rest/repos/repos#check-if-immutable-releases-are-enabled-for-a-repository)
  documents 200 with `enabled: true`, 404 when disabled and Administration
  read permission. The delivery environment needs `FIRMWARE_SETTINGS_TOKEN`
  scoped to this repository with that read permission. Missing confirmation
  leaves the draft unpublished; the published Release is still checked,
  since the two requests cannot be atomic. Existing immutable Releases
  remain usable for retry without the settings token.
- The CLI previously reported success for all nine invalid local receipt
  cases. It now accepts only 200/201 with the verified bundle ID, application
  SHA-256, version, source commit and bundle flag. Failed delivery retries
  use the exact Release bytes. No external publication or upload was run.
- A space-padded secret previously authorized an upload. Only one optional
  LF or CRLF is removed now; spaces, tabs, bare CR and extra newlines fail
  closed. Updated signing-tool pins cover both changed verifier files.
- Review verification across tickets 01 and 02: native and WASM builds,
  locked Ruff, 520 Python tests including local Traefik, 58 focused firmware
  and USB checks, actionlint, design lint, frontend lint, TypeScript, six Node
  tests, Vite build and three Chromium scripts passed. Browser checks included
  Room assignment and Timeline playback. Docker CLI/socket unavailable;
  hosted Actions, live repository settings and real stands remain unverified.

## Answer

Implemented on `feature/firmware-bundles-02-publication` from clean integration
`618f2ea9d895bfc7d0189792122ad95aea36caf9`. See [ADR 0006](../../../docs/adr/0006-protected-tags-authorize-firmware-bundles.md)
and [deployment order](../../../docs/firmware.md#manager-upload-vor-dem-ersten-tag-einrichten).
Only protected stable tag creation authorizes the three jobs. Signing uses
hash-pinned tooling outside the same-run artifact directory. Delivery verifies
the durable immutable Release bytes before sending them to the upload-only
Manager endpoint. With no retained signed output a rerun fails closed.

- Red → green: new HTTP route returned 404; proxy rule and secret overlay absent;
  runtime lacked `firmware/bundle.py`; tag creation and signing-tool hashes had
  no guards; unrelated draft assets were published by the local fixture. Fixed
  and covered. The original workflow assertions were updated for the three jobs.
- Both engine builds, locked Ruff, actionlint, and all 517 Python tests passed
  with `TRAEFIK_BIN` set (real local Traefik 3.6.1, file provider). Disposable
  test keys exercised the actual signing step. Local HTTP fixtures covered
  GitHub publication, Manager failure, retry and byte identity.
- Frontend lint, typecheck, six tests and Vite build passed with existing
  dependencies. Three synthetic browser fixtures passed, including Room
  assignment and Timeline playback. No Docker executable here; image inputs
  checked statically. Ticket 03 must keep the runtime verifier and remove only
  the legacy firmware export/build and associated image coupling.
- Repository rules, no-reviewer signing/delivery environments, immutable
  releases, secrets, live TLS/proxy routing and deployment order require real
  operator setup and verification before tagging. No live Actions run, Docker
  build, ESP-IDF build, external upload, release, tag, deployment or hardware
  verification was performed. USB and one-stand network acceptance remain open.
