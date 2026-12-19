# Sign firmware independently of the Manager

The operator signs application images locally with a private key kept and backed up off the VPS. The Manager checks signatures on upload, and each stand independently verifies the signature before switching firmware. HTTPS and a hash supplied by the Manager alone would let a compromised Manager distribute arbitrary code.

## Consequences

Each stand, including one with an earlier updater, needs a USB bootstrap of the recovery-protocol-3 build before network updates. Recovery executes in the fallback image, so old firmware cannot acquire it from a newer failed trial. We keep USB recovery available without permanently enabling hardware Secure Boot. Losing the signing key can require another USB visit to every stand.

This protects network updates. Physical reflashing remains possible. An older signed image may be offered only if it declares recovery protocol 3; this signed declaration is an operator assertion, not a proof of implementation correctness. Older incompatible images require a separately controlled USB recovery and must be bootstrapped again before network updates.
