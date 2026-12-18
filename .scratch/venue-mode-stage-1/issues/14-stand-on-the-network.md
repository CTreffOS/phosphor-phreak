# 14: Stand on the network: 40C3, test network, IPv6, identity

Spec: [venue mode, stage 1](../../venue-mode/spec.md) (Firmware: one build, IPv6, identity record, network choice, removed). Decision tickets 01, 06, 08, 09 of the map.

**What to build:** one secret-free firmware build joins `40C3` with the built-in settings, or the stored **test network**, gets an IPv4 or global IPv6 address, reads its identity from the new partition, and no longer listens for anything inbound.

**Blocked by:** 02 (Stand logic in plain C, ESP-NOW removed).

**Status:** ready-for-agent

- [ ] Partition table gains the 4 KB `identity` data partition at 0x11000; the firmware reads and checks the record (magic, version, CRC32) and passes number and key (or "none") to the core
- [ ] 40C3 constants: EAP-TTLS with phase 2 PAP only, identity/username/password `outboundonly`, CA ISRG Root X1 (buffer kept in memory), domain `radius.c3noc.net`, threshold WPA2-Enterprise, all channels, no pinned BSSID
- [ ] IPv6: autoconfig, RDNSS (2), DHCPv6, link-local on connect, `IP_EVENT_GOT_IP6`; online = IPv4 or global IPv6
- [ ] Join 40C3 if visible, else the test network; 40C3 visible but no address after 60 s → test network, retry 40C3 every 5 minutes; switching never stops playback
- [ ] Network state (none / 40C3 / test, address families, DNS source) forwarded to the core
- [ ] Removed: the HTTP server and its endpoints, challenge/token, UDP status broadcast, automatic hotspot after 45 s, test mode and staging; rollback check kept
- [ ] Firmware builds with `idf.py build` and fits its slot (if ESP-IDF is available, see 01); host tests pass
- [ ] Hardware check for the operator: joins the travel router's test network; 40C3 only on site
