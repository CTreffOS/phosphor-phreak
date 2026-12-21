# Protected tag creation authorizes complete firmware bundles

Creating an eligible protected version tag is the sole human authorization to
build, sign, publish and deliver a firmware bundle. We replace ADR 0005's separate
signing approval: authorizing the same release twice added a manual dependency
without changing who must be trusted. Publication and upload never start a
**firmware rollout**; the operator still approves the first updated **stand**
visually.

## Considered Options

- **Reviewer-approved signing environment** (ADR 0005, replaced): dropped in
  favour of restricted protected-tag creation, with protected updates/deletion
  and reviewed changes to the protected default branch. The signing environment
  remains tag-only, but has no reviewers, wait timer or custom approval gate.
- **Signing on the Manager**: rejected; a compromised Manager must not acquire
  authority to sign arbitrary firmware.
- **Unsigned USB default or image-only releases**: rejected for new publication;
  one signed manifest covers the application and all USB installation files.
  Existing image records and rollout history remain intact.
- **Local signing only**: retained as an offline fallback with the existing key,
  not as permission to replace a published version.

## Consequences

GitHub, fresh hosted runners, reviewed workflow code and pinned signing tooling
are trusted for build integrity and key confidentiality. A maintainer who can
change those protections can expose the key. Tag creation, update and deletion
rules and environment settings must be configured explicitly before adding
secrets; YAML alone does not establish them. The canonical repository and
protected-default-branch ancestry restrict eligible tags.

Build, signing/assembly and publication/delivery run separately. Signing consumes
only same-run build data, checks out no repository and executes no artifact
scripts; its tooling and dependency lock are pinned by reviewed file hashes. Only signing gets
the existing RSA-3072 private key, never a Manager credential. Delivery gets only
an upload-only bearer and Release publication rights, never the signing key; it
delivers only a Release that GitHub reports as immutable after publication.
The Manager stores only the public verification key. Retain the offline private
key backup: changing it requires another USB visit to every stand.

The immutable GitHub Release asset is the durable recovery source for exactly
the bundle delivered to the Manager. Delivery failure leaves it intact. Retries
reuse the signed artifact or Release asset rather than signing again; changed
contents require a new version. Manager version reservations outlive payload
deletion. Old registry images, legacy firmware images and history are retained.

Each stand independently verifies a network application's ESP-IDF signature;
Manager HTTPS and hashes alone are insufficient. Recovery still requires updater
4 with `restore_rescue: 1` on both fallback and trial proof. OTA targets declare
`PP-RECOVERY-PROTOCOL-4`; USB upgrades additionally require
`PP-USB-RECOVERY-PROTOCOL-4`. These signed declarations assert compatibility, not
proof of correct recovery. Hardware Secure Boot is not enabled permanently.

Browser USB setup/upgrade trusts the Manager and reaches only the locally
connected stand; use the offline bundle verifier for independent verification.
Power failure can still require USB recovery. No new guarantee covers legacy
bootloaders, data preservation or automatic recovery; ordinary local rollback
within 120 seconds remains where viable. Unaffected stands continue playback.
