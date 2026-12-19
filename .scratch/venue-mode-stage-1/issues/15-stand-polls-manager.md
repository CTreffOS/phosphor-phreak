# 15: Stand polls the Manager over HTTPS

Spec: [venue mode, stage 1](../../venue-mode/spec.md) (Stand ↔ Manager protocol; Firmware). ADR 0002.

**What to build:** a **stand** polls the **Manager** every 5 s over one kept-alive TLS connection, signed with its own key, reports its status, and feeds time, **stand number**, Identify and **releases** from the reply into the stand logic, so a release approved in the Manager plays on the stand.

**Blocked by:** 03 (Manager answers signed stand polls), 12 (Stand plays releases at their start time), 13 (Offline animation, status pixel, stand number and Identify), 14 (Stand on the network).

**Status:** ready-for-agent

- [ ] HTTPS client to `manager.phosphor-phreak.de` by host name, trusting embedded ISRG Root X1 and Root YR with host-name check; IPv6 address type when there's no IPv4
- [ ] `POST /stand/v1/poll` with `X-Stand-Signature` over the raw body; body fields as in the spec (MAC, number, firmware and build hash, boot ID, counter, uptime, revisions, RSSI, BSSID, channel, free heap, clock estimate, t1, network, address families, DNS source), built by the core
- [ ] Reply parsed with cJSON (unknown fields ignored); release sha256 checked before use
- [ ] Poll outcomes and answers go to the core (`stand_poll_failed`, `stand_poll_answer`); when `stand_poll_answer` reports a changed stand number, store it in NVS `number` (u16), which `stand_boot_identity` reads at boot
- [ ] Unreachable: backoff 5 s → 60 s with jitter; new TLS connection only after an error; refused → red and 60 s backoff
- [ ] Contract test: poll bodies built by the host-compiled core and signed with a test key are accepted by the Manager's test client, and the Manager's replies drive the core to play the release
- [ ] Firmware builds with `idf.py build` (if available); host tests pass
- [ ] Hardware check for the operator: on the travel router, a release approved in the Manager plays; heap with one TLS connection open during a show
