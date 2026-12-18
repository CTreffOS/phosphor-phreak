# Stand ↔ Manager protocol

Type: grilling
Status: resolved
Blocked by: 01, 02, 03

## Question

How do **stands** talk to the **Manager**? Decide the transport (HTTPS polling, long polling, or another protocol that works through `outboundonly` and NAT64), the poll interval, and what a poll returns: current **release** (or only its revision, then a download), time, and commands such as Identify. Also decide how stands report status (firmware version, boot ID, revision playing, signal), how a stand proves it is genuine (reuse the fleet key HMAC from `node.c`?), and how the stand verifies the server (TLS certificate pinning vs. CA bundle). A poll also reports the stand's stored **stand number**, and the response carries the Manager's, using the authority rules in [Manager server design](03-manager-server-design.md); stand paths sit under one prefix, outside the operator's basicauth. The Manager's certificate chains to ISRG Root X1 (RSA key). Stage 2's firmware updates must fit in later without redesign.

## Answer

Decided in a grilling session on 18 Dec 2026. ADR: [0002: The Manager is the authority; stands hold only their own key](../../../docs/adr/0002-manager-is-the-authority-stands-hold-own-key.md). New glossary term: **start time**.

### Transport

- **HTTPS short polling every 5 s** on one kept-alive TLS connection: `POST /stand/v1/poll` with a JSON body. About 10 requests/s for 50 stands. Identify reacts within 5 s.
- Rejected: long polling. The stand would lose the round-trip time the clock exchange needs on every reply, and the connection would have to stay open through NAT.
- **When the Manager can't be reached:** back off exponentially from 5 s to 60 s with random jitter, and keep playing on the corrected clock. Open a new TLS connection only after an error, and drop the first time sample taken over a new connection.
- **Format:** JSON both ways (cJSON in ESP-IDF). The release travels as base64.

### Server authenticity

- The stand embeds **ISRG Root X1 and ISRG Root YR** (about 3 KB) and checks the host name `manager.phosphor-phreak.de`. No CA bundle, no fingerprint pinning, so certificate renewal never needs a firmware change.
- Since June 2026 Let's Encrypt RSA certificates chain leaf ← YR1/YR2 ← Root YR (cross-signed) ← X1. X1 alone works today. YR covers the day the cross-signed certificate is no longer served.
- Responses aren't signed: TLS authenticates them.

### Stand authenticity

- **Per-stand key** = `HMAC-SHA256(fleet key, MAC)`. When the USB provisioning script registers a MAC (operator password), the Manager returns this key with the **stand number**, and the script writes both to NVS. The fleet key never leaves the VPS. The firmware image holds no secret, so one build fits every stand.
- Each poll carries `X-Stand-Signature`: an HMAC over the raw body with the stand's key. The body holds the MAC, boot ID and a counter that rises with every poll. The Manager rejects a bad signature, and a counter it has already seen for that boot ID. (After a Manager restart that memory is gone. Replaying an old poll only rewrites status, which is acceptable.)
- An unknown MAC with a valid signature is genuine by construction, and gets a **stand number** by the rules in [Manager server design](03-manager-server-design.md).

### Poll body (stand → Manager)

MAC, stored **stand number** (or none), firmware version and build hash, boot ID, counter, uptime, stored revision and playing revision (or offline animation), RSSI, BSSID and channel, free heap, clock estimate (offset, ppm, last round trip), and T1 (`esp_timer` µs since boot). Also which network (`40C3` or the test network), whether it has IPv4 and/or a global IPv6 address, and the DNS source (router advertisement or DHCPv6), added by [Testing before and at the event](09-pre-event-testing.md). The Manager keeps the latest values in memory and writes last seen, firmware, boot ID and playing revision to SQLite.

### Poll response (Manager → stand)

- T2/T3 in **Manager time**: Unix µs from the host clock, kept accurate by chrony.
- The Manager's **stand number** for this stand. The stand updates its NVS copy if it differs.
- The current **release**: revision, **start time** (Manager time), SHA-256, and the PP01 bytes base64-encoded, **only when the stand's stored revision differs**. PP01 is unchanged (at most 2,470 bytes).
- **Identify counter.** The stand runs the Identify sequence (blink, number, blink, number) once each time the counter rises. On its first poll after boot it takes over the counter silently, so a reboot never blinks. A press during a reboot is lost.

### Releases

- **Every stand gets the current release**, including stands with no **place** in it. Those show the offline animation.
- **Start time:** the first loop end of the playing release that is at least 30 s after approval (approval + 30 s if nothing is playing). Each stand plays the old release until the start time, then plays position = (Manager time − start time) mod length. A stand that receives the release late joins at the matching position. The stand keeps the start time in NVS with the release, so after a reboot it resumes at the right place once it has time samples.
- **A newer approval wins:** approving release 9 before 8's start time replaces 8 as pending, with the start time computed again from what is playing. Stands that already hold 8 drop it.
- **The Manager names the revision; the stand plays exactly that**, even a lower one (ADR 0002). The Manager keeps its revision counter above any revision a stand reports, so a restored backup never reuses numbers.

### Removed from the firmware

The HTTP server and all its endpoints (`/stage`, `/release`, `/identify`, `/test`, `/resume`, `/level`, `/ota`, `/confirm`), the challenge/token scheme, the UDP status broadcast, and the fleet key itself.

### Stage 2 fits in without redesign

Both sides ignore unknown JSON fields. Stage 2 only adds response fields: `firmware` {version, sha256, url}, fetched with `GET /stand/v1/firmware/<sha>` in ranges and signed the same way; `test` {revision, until}; `level` (brightness). The existing safeguards (rollback partition, confirm only while playing, one stand first) stay with the stand, which decides when to confirm.
