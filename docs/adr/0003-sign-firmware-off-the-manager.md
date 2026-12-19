# Sign firmware independently of the Manager

The operator signs application images locally with a private key kept and backed up off the VPS. The Manager checks signatures on upload, and each stand independently verifies the signature before switching firmware. HTTPS and a hash supplied by the Manager alone would let a compromised Manager distribute arbitrary code.

## Consequences

Each stand, including one with an earlier updater, needs a USB bootstrap of the recovery-capable build with updater protocol 4 before network updates. Recovery executes in the fallback image, and older updaters cannot enforce bounded switch authorization. We keep USB recovery available without permanently enabling hardware Secure Boot. Losing the signing key can require another USB visit to every stand.

This protects network updates. Physical reflashing remains possible. The existing image check allows an older signed image only if it declares recovery protocol 3; whether to retain that restriction is a pending product decision. The signed declaration is an operator assertion, not a proof of implementation correctness. A stand running an older updater needs USB bootstrap before further network updates.
