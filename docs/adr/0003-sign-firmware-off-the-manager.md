# Sign firmware independently of the Manager

The operator signs application images locally with a private key kept and backed up off the VPS. The Manager checks signatures on upload, and each stand independently verifies the signature before switching firmware. HTTPS and a hash supplied by the Manager alone would let a compromised Manager distribute arbitrary code.

## Consequences

Stage 1 stands need a USB update to install the updater and its public verification key. We keep USB recovery available without permanently enabling hardware Secure Boot. Losing the signing key can require another USB visit to every stand.

This protects network updates. Physical reflashing remains possible, and the Manager can still offer an older signed image. We deliberately allow returning to a known working build through the normal firmware rollout checks.
