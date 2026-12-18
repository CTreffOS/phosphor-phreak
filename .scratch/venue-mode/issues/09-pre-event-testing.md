# Testing before and at the event

Type: grilling
Status: resolved

## Question

What must be proven before 26 Dec, and how? Stands can already poll the **Manager** over a home **test network** (see [Stand states](06-stand-states.md)), but the 40C3 network itself (WPA3 802.1X with EAP-TTLS/PAP, IPv6-mostly with NAT64) only exists at the event. Decide whether to build a local stand-in (hostapd + FreeRADIUS with TTLS/PAP and a Let's Encrypt-style chain to ISRG Root X1, an IPv6-only network with NAT64/DNS64) or rely on on-site checks, and what each must prove. Also decide the on-site checklist and its order: which channels 40C3 uses on 2.4 GHz, whether `outboundonly` offers IPv4, how the router advertises IPv6, whether RADIUS sends the intermediate certificate, heap headroom while a show runs, round-trip times to the Manager, each stand's crystal error, the spread between stands filmed at 240 fps. And the Manager's own readiness: DNS records for `manager.phosphor-phreak.de` (AAAA at minimum), the Let's Encrypt RSA chain, chrony on the host.

## Answer

Decided in a grilling session on 18 Dec 2026.

### No bench stand-in: an accepted risk

- **No local 802.1X stand-in and no IPv6-only bench.** WPA3-Enterprise with EAP-TTLS/PAP, the ISRG Root X1 + `radius.c3noc.net` check, and IPv6-only/NAT64 are **proven only on site**. The cost (about half a day, plus a test build) was judged not worth it 8 days out. The **travel-router fallback** below is what covers a failure.

### Before leaving: on the travel router

The travel router carries the **test network** with exactly the venue's access-point settings (channel 1, 5 or 9; 20 MHz; no 802.11b; about 6 dBm; SSID not starting with "40C3"). So the on-site fallback is the setup already tested at home. On it, with at least 3 stands:

1. **Releases:** a release arrives, all stands switch at the **start time**, and a late stand joins at the matching position.
2. **Clock spread:** a hard colour change filmed at 240 fps is ≤ 10 ms apart (hard limit 20 ms).
3. **Outages:** unplug the router's uplink: the stand keeps playing, then shows amber in the offline animation. Stop the Manager: same. Wrong key: red.
4. **Soak:** 2 hours with a show running, free heap read from the poll, no downward trend.

Configure and try both uplinks at home: **LTE tethering** (default) and **the router joining 40C3 as a WPA-Enterprise client** with the login `dualstack` (OpenWrt; backup if mobile signal in the hall is poor; untestable at home beyond the config).

### Manager readiness, before any stand test

- DNS **A and AAAA** records for `manager.phosphor-phreak.de`.
- Let's Encrypt RSA certificate: `openssl s_client` shows the chain ending at ISRG Root X1.
- chrony synchronised on the VPS.
- basicauth on everything except `/stand/`.
- `sqlite3 .backup` run once.

### Fallback rule (amends [Stand states](06-stand-states.md))

A stand that **sees 40C3 but has no address after 60 s** falls back to the test network and retries 40C3 every 5 minutes. Switching networks only pauses polling; the show keeps running.

### On-site facts visible without USB (amends [Stand ↔ Manager protocol](05-stand-manager-protocol.md))

The poll also reports **which network** the stand is on (`40C3` or test network), **whether it has IPv4 and/or a global IPv6 address**, and **where its DNS server came from** (router advertisement or DHCPv6). Only whether RADIUS sends the intermediate certificate still needs a USB serial log.

### On site, in order

1. **One stand over USB serial**, logging: channel, IPv4 present, router-advertisement flags, RADIUS chain, round-trip time to the Manager. If it fails, switch on the travel router before going further.
2. **All stands:** in the Manager's stand list, every stand seen, none red, free heap reasonable.
3. **After 10 minutes:** read each stand's ppm estimate (crystal error).
4. **Film a hard colour change** at 240 fps across the farthest places.

### Automated tests

- **Host-compiled C tests** for the clock filter, start-time arithmetic and release-switch rules, compiled from `node.c` the way `radio_sim.c` is today.
- **Python tests for the Manager** sending signed polls to `/stand/v1/poll`: bad signature, replay, renumbering, release delivered inline.
- `tests/radio_sim.c` and `tests/test_radio.py` go with ESP-NOW. Hardware behaviour is proven on the travel router, not in unit tests.
