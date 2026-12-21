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
