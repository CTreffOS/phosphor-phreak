# Venue mode: stands on the venue network, managed from a server

Labels: wayfinder:map

## Destination

A spec for venue mode, ready for implementation, in two stages.

- **Stage 1 (by 26 Dec 2026):** the firmware has the 40C3 settings built in (SSID `40C3`, EAP-TTLS/PAP, login `outboundonly`, CA ISRG Root X1 pinned to CN `radius.c3noc.net`). Stands poll the **Manager** at `manager.phosphor-phreak.de` and keep in step by clock. There's no ESP-NOW and no hotspot that opens automatically. A stand plays its stored **release**, or the **offline animation** if it has none. The **Manager** is a web app in a container that replaces the GTK app: room plan, timeline, WebAssembly preview, stand assignment, Identify, Review release.
- **Stage 2:** firmware updates through the server (keeping the current safeguards), Test on device, Restore previous, brightness.

## Notes

- **Deadline: 26 Dec 2026** (charted 18 Dec). Anything that doesn't fit stage 1 must not block the event.
- **Planning, not doing:** tickets produce decisions, not code.
- Every session consults the `grilling` and `domain-modeling` skills, uses the terms in `GLOSSARY.md`, and follows `AGENTS.md` (shared `engine.rs`, RGBW fourth byte, English UI, 40C3 style guide).
- **Venue facts (40C3):**
  - SSID `40C3`, WPA3 802.1X.
  - EAP-TTLS with PAP, or PEAP with MSCHAPv2 / EAP-MSCHAPv2 / PAP.
  - Server certificate: CN `radius.c3noc.net`, CA ISRG Root X1, SHA256 `CC:66:…:DB:AF` given by the venue is the RADIUS server's short-lived certificate, not the CA: don't pin it.
  - The login selects the VLAN: `40C3` (filtered, inbound from the event allowed), `outboundonly`, `allowany`, `v6only` (NAT64), `dualstack`. The network is IPv6-mostly with NAT64.
  - Own access points are discouraged. If one is unavoidable: 2.4 GHz channel 1/5/9/13 at 20 MHz, no 802.11b, at least 12 Mbit/s, beacon interval ≥ 100 ms, ≤ 2 SSIDs, no SSID starting with "40C3", about 6 dBm.
  - Devices may not be able to reach each other on the network; plan as if they can't.
- **Hardware:** ESP32-C3 (2.4 GHz only), ESP-IDF 5.5.6, 4 MB flash, 12× SK6812 GRBW on GPIO3.
- **Hosting:** an existing VPS behind an existing Traefik, Docker network `proxy-net`, host `manager.phosphor-phreak.de`. One operator, shared password.
- **Hotspot:** allowed only while **BOOT** is held, follows the venue's access-point rules everywhere, and shuts down after 10 minutes.
- **ADRs:** [0001: Stands keep in step by clock, not by talking to each other](../../docs/adr/0001-stands-keep-in-step-by-clock.md), [0002: The Manager is the authority; stands hold only their own key](../../docs/adr/0002-manager-is-the-authority-stands-hold-own-key.md)

## Decisions so far

- Destination, stages, venue login, built-in 40C3 settings, removing ESP-NOW and the hotspot rules: decided while charting (see Destination, Notes and ADR 0001).
- [ESP32-C3 on the 40C3 network](issues/01-esp32c3-on-40c3.md): feasible with TTLS/PAP only, pinning ISRG Root X1 and the CN `radius.c3noc.net`. IPv6 needs config and code changes; reach the Manager by host name. The app grows to 49 % of its flash slot. `node.c`'s IPv4-only online check and its inbound HTTP/UDP must go.
- [Keeping stands in step by clock](issues/02-clock-sync-accuracy.md): stands take time from the Manager's poll responses using the NTP four-timestamp exchange and filtering, and slew the show rate. Target ≤ 10 ms spread. Frames must be scheduled on the shared clock.
- [Manager server design](issues/03-manager-server-design.md): Python + Starlette reusing `editor/` modules, SQLite on a volume (one draft, all releases kept), built on the VPS behind Traefik basicauth (except stand paths), Let's Encrypt RSA cert chaining to ISRG Root X1, a fresh fleet key as a Docker secret. Stands get **stand numbers** at per-stand USB provisioning, with the Manager as the authority; places get Manager-only **place names**.
- [Offline animation look](issues/04-offline-animation-look.md): rainbow breathing (8 s per breath between 3 % and 18 %, never dark, next of 12 hues each breath) as a built-in 24-cue PP01 show through `pp_color`, independent per stand; one blinking status pixel (pixel 12) hints the situation. Stand number at boot fills in from pixel 1 (ones), green 1, dim white 0, 6 bits for < 50 stands. Identify = blink, number, blink, number.
- [Stand ↔ Manager protocol](issues/05-stand-manager-protocol.md): HTTPS short polling every 5 s (JSON, kept-alive, `/stand/v1/`), stands embed ISRG Root X1 + YR. Per-stand keys derived from the fleet key and handed out at provisioning sign each poll. The release goes inline (PP01 unchanged) with a Manager-set **start time** at a loop boundary; the Manager names the revision (ADR 0002). The firmware's HTTP server, UDP status and fleet key go.

## Not yet specified

- **Testing 802.1X and IPv6-mostly before the event:** the real 40C3 network only exists at the event. Do we need a local stand-in (hostapd + FreeRADIUS with TTLS/PAP, an IPv6-only network with NAT64), and what must it prove? On-site checks already known: which channels 40C3 uses on 2.4 GHz, whether `outboundonly` offers IPv4, how the router advertises IPv6, whether RADIUS sends the intermediate certificate, heap headroom while a show runs, round-trip times to the Manager, each stand's crystal error, and the spread between stands filmed at 240 fps. Also: `manager.phosphor-phreak.de` needs DNS records (AAAA at minimum).
- **Moving existing projects and releases** from the GTK app's files into the **Manager**. Existing projects have no place names, and the colour-word stand names go away.
- **Stage 2:** firmware updates through the server (test on one playing stand, roll back if unconfirmed, roll out one by one), Test on device, Restore previous, brightness.
- **Retiring the GTK app, `enroll.py` and hotspot enrollment**, and rewriting README and AGENTS.md verification steps for the new flow.

## Out of scope

- User accounts or roles on the **Manager**: one operator with a shared password is enough.
- The 3-stand simulation: live stands polling the server replace it.
- ESP-NOW and any other direct stand-to-stand radio: see ADR 0001.
- A hotspot that opens automatically when a stand can't connect.
- The ESPHome hardware reference.
