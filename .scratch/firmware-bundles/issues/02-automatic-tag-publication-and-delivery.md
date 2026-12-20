# 02: Publish and deliver firmware bundles from protected tags

Status: ready-for-agent

**Spec:** [Firmware bundles independent of Manager image builds](../spec.md)

**What to build:** An authorized maintainer creates a protected version tag and
the workflow automatically builds, signs, publishes the immutable bundle as a
GitHub Release asset and uploads it into the Manager library. No additional
approval is needed and no firmware rollout starts.

**Blocked by:** 01: Signed firmware bundles end to end.

- [ ] Trigger automatically from protected stable version tags in the canonical
      repository, checking version syntax, descriptor limits and ancestry on
      the protected default branch.
- [ ] Derive the application and bundle version from the tag and include the
      full source commit in the signed metadata.
- [ ] Separate secret-free build, isolated signing and publication/delivery.
      Use fresh hosted runners and same-run build artifacts.
- [ ] Keep the signing job free of repository checkout, artifact-supplied
      executable scripts and Manager credentials. Keep the delivery job free
      of the signing key.
- [ ] Use a tag-restricted signing environment without required reviewers or
      another manual release gate. Tag creation is sufficient authorization.
- [ ] Add a dedicated upload-only Manager credential and endpoint, with exact
      proxy routing and fail-closed configuration. Never reuse operator or
      fleet credentials.
- [ ] Prove that this credential cannot list/download/delete images, provision
      stands, change shows, control rollouts or access other operator routes.
- [ ] Publish the same signed bundle to GitHub Releases and the Manager; reject
      asset replacement and conflicting reuse of a published version.
- [ ] Report failed Manager delivery clearly while retaining the Release asset.
      Retry with the existing signed bundle, not a rebuilt or re-signed image.
- [ ] Ensure neither signing, publication nor upload starts a firmware rollout
      or removes the first-stand visual approval safeguard.
- [ ] Replace the existing signing ADR to record protected-tag authorization
      instead of separate reviewer approval, retaining still-valid key,
      recovery and USB trust boundaries.
- [ ] Document repository settings for restricted tag creation and protected
      update/deletion, removal of signing-environment reviewer requirements,
      verification-key installation and upload-secret provisioning.
- [ ] Document and verify deployment ordering: the Manager must support bundles
      and scoped upload routing before the first automatically delivered tag.
- [ ] Cover workflow boundaries, signing/publication interoperability, upload
      authentication, version conflicts and delivery retry in focused tests.
      Report hardware or live-deployment checks not performed.
