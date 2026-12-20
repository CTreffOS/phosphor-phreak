# 15: Stand polls the Manager over HTTPS

Spec: [venue mode, stage 1](../../venue-mode/spec.md) (Stand ↔ Manager protocol; Firmware). ADR 0002.

**What to build:** a **stand** polls the **Manager** every 5 s over one kept-alive TLS connection, signed with its own key, reports its status, and feeds time, **stand number**, Identify and **releases** from the reply into the stand logic, so a release approved in the Manager plays on the stand.

**Blocked by:** 03 (Manager answers signed stand polls), 12 (Stand plays releases at their start time), 13 (Offline animation, status pixel, stand number and Identify), 14 (Stand on the network).

**Status:** ready-for-agent

- [x] HTTPS client to `manager.phosphor-phreak.de` by host name, trusting embedded ISRG Root X1 and Root YR with host-name check; IPv6 address type when there's no IPv4
- [x] `POST /stand/v1/poll` with `X-Stand-Signature` over the raw body; body fields as in the spec (MAC, number, firmware and build hash, boot ID, counter, uptime, revisions, RSSI, BSSID, channel, free heap, clock estimate, t1, network, address families, DNS source), built by the core
- [x] Reply parsed with cJSON (unknown fields ignored); release sha256 checked before use
- [x] Poll outcomes and answers go to the core (`stand_poll_failed`, `stand_poll_answer`); when `stand_poll_answer` reports a changed stand number, store it in NVS `number` (u16), which `stand_boot_identity` reads at boot
- [x] Unreachable: backoff 5 s → 60 s with jitter; new TLS connection only after an error; refused → red and 60 s backoff
- [x] Contract test: poll bodies built by the host-compiled core and signed with a test key are accepted by the Manager's test client, and the Manager's replies drive the core to play the release
- [ ] Firmware builds with `idf.py build` (if available); host tests pass
- [ ] Hardware check for the operator: on the travel router, a release approved in the Manager plays; heap with one TLS connection open during a show

## Comments

**2026-12-19, implementation.**
- **Core** (`stand.c`): `stand_poll_body()` writes the whole JSON body (MAC,
  number, firmware, build, boot ID, counter, uptime in s, stored/playing
  revision or null, RSSI/BSSID/channel or null when not associated, free heap,
  `clock` {offset, ppm, rtt} or null before the first time sample, t1,
  network `40C3`/`test`, ipv4, ipv6_global, dns_source). ppm is printed in
  integers, since newlib's printf may lack floats. `stand_poll_wait()`
  decides the next poll: at once on a new network, 5 s after an answer,
  5/10/20/40/60 s while unreachable, 60 s when refused or without a key;
  jitter takes up to the last quarter off.
- **Contract test:** `tests/test_stand_poll.py` builds bodies in the core,
  signs them with the test key, and posts them to the Manager's test client.
  A Python stand-in for `node.c` forwards the replies, and an approved
  release plays from its start time.
- **Shell** (`node.c`): a poll task with one `esp_http_client` that keeps its
  connection open. The client is rebuilt after a transport error, a network
  change or an address-family change, with `addr_type` INET6 when there is no
  IPv4. `cert_pem` is `certs/manager_roots.pem` (ISRG Root X1 + Root YR,
  downloaded from letsencrypt.org, SHA-256
  E5:7B:7E:6F:…:A8:6F). HMAC via mbedtls. t4 is the first header or data
  event. The reply is parsed with cJSON and the release is base64-decoded,
  checked against its sha256, and stored as `newest`, with the old one as
  `previous`. A changed number goes to NVS `number`. Non-200 counts as
  unreachable, 403 as refused. Boot ID: 64 random bits.
- `CONFIG_MBEDTLS_DYNAMIC_BUFFER=y` keeps heap free while the connection
  idles.
- **Not checked here:** `idf.py build` (no ESP-IDF or rustc in this
  workspace). The APIs most likely to differ on 5.5.6 are
  `esp_http_client_config_t.addr_type` and the `json` component name. If the
  server closes the kept-alive connection, esp_http_client reconnects without
  telling the shell. The handshake then lands in that poll's round trip, and
  the clock filter (over 200 ms or over 2× the minimum) drops the sample.
- **Hardware check for the operator** (still open): on the travel router, a
  release approved in the Manager plays. Note the free heap the stand reports
  (Stands tab) during a show with the connection open.

**2026-12-19, after review.** Fixed:
- t1 is now taken after the client is ready, just before the body.
- Polls are timed from each poll's start, so answered polls come every 5 s.
- The reply's `stand_number` and `identify` are range-checked before the casts.
- Failed NVS writes are logged.
- The backoff shift can't go negative.
- One hex helper.
- Renamed `digest` and `polled_on`.
- AGENTS.md lists `test_stand_poll.py`.

Left as is:
- The shell still skips re-storing a release it already holds. That is a
  storage dedupe, not a show decision.
- A stand without a key keeps polling every 60 s, as story 84 asks.
- `dns_source` can be `dhcp` for IPv4 DNS, from the existing enum. The
  Manager doesn't show it yet.
- t4 is taken at the first header event, a small constant delay. Check it
  during the 240 fps clock-spread test.
- A silent reconnect by esp_http_client isn't flagged as a new connection.
  The round-trip filter drops that sample.
