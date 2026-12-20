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
- **Hotspot:** opened only by the BOOT gesture, stores one **test network**, follows the venue's access-point rules everywhere, and shuts down after 10 minutes.
- **ADRs:** [0001: Stands keep in step by clock, not by talking to each other](../../docs/adr/0001-stands-keep-in-step-by-clock.md), [0002: The Manager is the authority; stands hold only their own key](../../docs/adr/0002-manager-is-the-authority-stands-hold-own-key.md)

## Decisions so far

- Destination, stages, venue login, built-in 40C3 settings, removing ESP-NOW and the hotspot rules: decided while charting (see Destination, Notes and ADR 0001).
- [ESP32-C3 on the 40C3 network](issues/01-esp32c3-on-40c3.md): feasible with TTLS/PAP only, pinning ISRG Root X1 and the CN `radius.c3noc.net`. IPv6 needs config and code changes; reach the Manager by host name. The app grows to 49 % of its flash slot. `node.c`'s IPv4-only online check and its inbound HTTP/UDP must go.
- [Keeping stands in step by clock](issues/02-clock-sync-accuracy.md): stands take time from the Manager's poll responses using the NTP four-timestamp exchange and filtering, and slew the show rate. Target ≤ 10 ms spread. Frames must be scheduled on the shared clock.
- [Manager server design](issues/03-manager-server-design.md): Python + Starlette reusing `editor/` modules, SQLite on a volume (one draft, all releases kept), built on the VPS behind Traefik basicauth (except stand paths), Let's Encrypt RSA cert chaining to ISRG Root X1, a fresh fleet key as a Docker secret. Stands get **stand numbers** at per-stand USB provisioning, with the Manager as the authority; places get Manager-only **place names**.
- [Offline animation look](issues/04-offline-animation-look.md): rainbow breathing (8 s per breath between 3 % and 18 %, never dark, next of 12 hues each breath) as a built-in 24-cue PP01 show through `pp_color`, independent per stand; one blinking status pixel (pixel 12) hints the situation. Stand number at boot fills in from pixel 1 (ones), green 1, dim white 0, 6 bits for < 50 stands. Identify = blink, number, blink, number.
- [Stand ↔ Manager protocol](issues/05-stand-manager-protocol.md): HTTPS short polling every 5 s (JSON, kept-alive, `/stand/v1/`), stands embed ISRG Root X1 + YR. Per-stand keys derived from the fleet key and handed out at provisioning sign each poll. The release goes inline (PP01 unchanged) with a Manager-set **start time** at a loop boundary; the Manager names the revision (ADR 0002). The firmware's HTTP server, UDP status and fleet key go.
- [Stand states](issues/06-stand-states.md): stand number at power-on while joining; up to 30 s of offline animation waiting for sync, then play unsynced and step in later. Keep playing through any outage with no hint; status pixel (lilac no Wi-Fi, amber no Manager, red refused) only in the offline animation. Releases switch at their **start time**. The offline animation ignores brightness. BOOT hotspot stays, for one stored **test network** (40C3 preferred). Group wait, standalone start, leader/follower, test mode and staging go.
- [Testing before and at the event](issues/09-pre-event-testing.md): no 802.1X or IPv6-only bench (accepted risk, proven on site). A travel router with venue-legal settings carries the test network for release, clock-spread, outage and soak tests at home and is the on-site fallback (LTE uplink, or joining 40C3). Stands fall back to it after 60 s without an address on 40C3. Manager readiness checklist first; one stand over USB first on site.
- [Manager web app design](issues/07-manager-web-app-design.md): vanilla JS modules and canvas with no build step; `engine.rs` compiled to wasm in a two-stage Docker build; the server encodes previews with `show.image`. Four tabs: Room (plan, place names, assignment, Identify, Draft/Live), Timeline, Stands (live status, phone-friendly), Release (review, start-time countdown, history). Autosave with a version check; JSON plus a custom header against CSRF; no forget stand.
- [Per-stand USB provisioning script](issues/08-usb-provisioning-script.md): rewritten `provision.py` reads the MAC with esptool, gets number + key from `POST /api/provision`, flashes the one build and a raw 4 KB `identity` partition at 0x11000 (NVS untouched). `--number`/`--replace`/`--loop`. Fleet key generated once on the VPS and backed up with the database; `provision.h`, `setup_*.py` and the laptop's `fleet.key` go.

- [Firmware updates through the Manager](issues/10-firmware-updates-through-manager.md): one USB update enables independently signed application updates ([ADR 0005](../../docs/adr/0005-sign-firmware-in-a-protected-github-environment.md)). Check one playing stand visually, then update a fixed selection one at a time with playback confirmation and local rollback. Show approvals take priority.
- [Test on device, Restore previous and brightness](issues/11-test-restore-brightness.md): test a draft snapshot on one stand for two minutes; restore any release with current live assignments under a new revision while preserving the draft; adjust fleet brightness and dim individual stands independently of releases.

- [Retiring the GTK app, enroll.py and hotspot enrollment](issues/12-retire-gtk-app.md): after recorded Stage 2 hardware sign-off, move shared modules and fonts to the Manager and the engine build script to firmware. Retire GTK, old enrollment and ESPHome fleet rollout. Keep BOOT setup and the hardware reference. Rewrite the German operator checklist and English verification instructions.

## Not yet specified

_Empty: every remaining question is a ticket._

## Out of scope

- User accounts or roles on the **Manager**: one operator with a shared password is enough.
- The 3-stand simulation: live stands polling the server replace it.
- ESP-NOW and any other direct stand-to-stand radio: see ADR 0001.
- A hotspot that opens automatically when a stand can't connect.
- The ESPHome hardware reference stays. The narrow exception is retiring its fleet rollout script and inventory example and making ESPHome optional, as agreed in [Retiring the GTK app, enroll.py and hotspot enrollment](issues/12-retire-gtk-app.md).
- Moving projects and releases from the GTK app into the **Manager**: the GTK app wasn't in use yet, so there is nothing to move (ruled out in [Manager web app design](issues/07-manager-web-app-design.md)).
