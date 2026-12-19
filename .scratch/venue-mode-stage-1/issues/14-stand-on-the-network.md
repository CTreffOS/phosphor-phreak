# 14: Stand on the network: 40C3, test network, IPv6, identity

Spec: [venue mode, stage 1](../../venue-mode/spec.md) (Firmware: one build, IPv6, identity record, network choice, removed). Decision tickets 01, 06, 08, 09 of the map.

**What to build:** one secret-free firmware build joins `40C3` with the built-in settings, or the stored **test network**, gets an IPv4 or global IPv6 address, reads its identity from the new partition, and no longer listens for anything inbound.

**Blocked by:** 02 (Stand logic in plain C, ESP-NOW removed).

**Status:** ready-for-agent

- [x] Partition table gains the 4 KB `identity` data partition at 0x11000; the firmware reads and checks the record (magic, version, CRC32) and passes number and key (or "none") to the core
- [x] 40C3 constants: EAP-TTLS with phase 2 PAP only, identity/username/password `outboundonly`, CA ISRG Root X1 (buffer kept in memory), domain `radius.c3noc.net`, threshold WPA2-Enterprise, all channels, no pinned BSSID
- [x] IPv6: autoconfig, RDNSS (2), DHCPv6, link-local on connect, `IP_EVENT_GOT_IP6`; online = IPv4 or global IPv6
- [x] Join 40C3 if visible, else the test network; 40C3 visible but no address after 60 s → test network, retry 40C3 every 5 minutes; switching never stops playback
- [x] Network state (none / 40C3 / test, address families, DNS source) forwarded to the core (DNS source partial: DHCPv6 isn't told apart from RA, see Comments)
- [x] Removed: the HTTP server and its endpoints, challenge/token, UDP status broadcast, automatic hotspot after 45 s, test mode and staging; rollback check kept
- [ ] Firmware builds with `idf.py build` and fits its slot (if ESP-IDF is available, see 01); host tests pass. Host tests pass; ESP-IDF isn't installed in this workspace any more, so the build is not checked (see Comments)
- [ ] Hardware check for the operator: joins the travel router's test network; 40C3 only on site

## Comments

**2026-12-19, implementation notes.**

- **Core (`stand.c`):** the network choice is `StandWifi` (`stand_wifi_*`):
  40C3 when a scan sees it, else the test network. 40C3 without an address
  for 60 s (from joining, or from losing the address) gives way to the test
  network. From there, 40C3 is scanned for every 5 minutes, also at home.
  Without a test network, the stand stays on 40C3, or scans every 10 s when it
  can't see it. `stand_addresses` adds IPv4, global IPv6 and the DNS source
  (`StandDns`: none, DHCP, RA, DHCPv6) to the poll fields, next to the network.
  Leaving the network clears them. `stand_identity` checks the identity record
  (magic, version, CRC32 as zlib computes it). Tests in
  `tests/test_stand_network.py` read records written by `provision.py`'s
  `identity_record`.
- **Shell (`node.c`):** identity from the `identity` partition (data, subtype
  0x40, 0x11000, 4 KB). 40C3 uses the built-in 802.1X settings and
  `certs/isrg_root_x1.pem`, taken from the system store and checked by its
  SHA-256 fingerprint `96:BC:EC:06:…:08:C6`. If a supplicant setter is refused,
  40C3 is never joined (logged), but the test network still is. Rejoin 2 s
  after a disconnect; one attempt gets 15 s. Link-local address on connect;
  online = IPv4 or a global IPv6 address. The key is kept in `key[]` for
  ticket 15's signatures.
- **DNS source:** lwIP doesn't record whether an IPv6 DNS server came from
  RDNSS or DHCPv6, so the shell reports `ra` for any IPv6 DNS server and
  `dhcp` for an IPv4 one. `STAND_DNS_DHCPV6` exists but the shell never sets
  it. Telling the two apart needs an lwIP hook. That is left open.
- **Removed:** the HTTP server and its endpoints, the challenge/token, the UDP
  status, staging (NVS `stage` is no longer read), test mode and the brightness
  endpoint (the stored `level` is still applied). The rollback check stays.
  The automatic hotspot was already never opened. `wifi_setup.c` is unchanged
  for ticket 16.
- **Not checked here:** `idf.py build`. `/opt/esp` and rustc are gone from this
  workspace, so the shell was written against the ESP-IDF 5.5 APIs named in
  map ticket 01 and not compiled. To check it: `. /opt/esp/idf/export.sh`,
  **delete the local `firmware/sdkconfig`** (it is gitignored and has IPv6
  autoconfig off, which overrides the new `sdkconfig.defaults`), then
  `idf.py -C firmware set-target esp32c3 && idf.py -C firmware build`.
  `esp_eap_client_set_eap_methods` is the call most likely to differ by
  version.

**2026-12-19, after review.** Fixed:
- `venue_settings()` was called before its `static` definition, which would
  have broken the build.
- If the 40C3 settings are refused, the shell now reports 40C3 as unseen
  instead of making its own choice.
- IPv4 address events count only while associated, so a stale one from the
  old network doesn't count for the new one.
- Global IPv6 is now read from the netif's addresses each tick, so an expired
  address no longer counts.
- The network constants moved to the top of `stand.c`.
- Names: `network_task`, `TRIAL_US`, and a test name that no longer calls the
  test network a fallback.

Left, for a hardware check: whether esp_netif on 5.5 calls
`dhcp6_enable_stateless`. Without it, `CONFIG_LWIP_IPV6_DHCP6` alone doesn't
make DHCPv6 run. An old network's global IPv6 address may also outlive a
switch until its lifetime ends. The GTK Fleet tab no longer sees real stands,
because the UDP status and endpoints are gone. That is expected until ticket 12
retires it.
