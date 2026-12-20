# 16: BOOT hotspot for the test network

Spec: [venue mode, stage 1](../../venue-mode/spec.md) (Firmware: BOOT hotspot; user story 85). Decision ticket 06 of the map.

**What to build:** holding BOOT about 4 s opens a setup hotspot that follows the venue's access-point rules and stores one **test network**; the strip holds the **stand number** meanwhile, and the stand reboots after 10 minutes.

**Blocked by:** 14 (Stand on the network).

**Status:** ready-for-human

- [x] Only the BOOT gesture opens the hotspot
- [x] Channel 1, 5 or 9 at 20 MHz, no 802.11b, at least 12 Mbit/s, about 6 dBm, SSID not starting with "40C3"; the setup page drops the channel 1–11 picker
- [x] Stores one test network (WPA2 SSID and password)
- [x] Show stops, strip holds the stand number steady; reboot after at most 10 minutes
- [ ] Firmware builds with `idf.py build` (if available; not here); [x] host tests for any logic in the core
- [ ] Hardware check for the operator: the hotspot appears, saving a test network makes the stand join it

## Comments

**2026-12-19, implementation notes.**

- **Core (`stand.c`):** `stand_button` is the gesture: true once, on the
  release that ends a hold of at least 4 s (read every 250 ms by the network
  task). `stand_hotspot` stops the show; the strip then holds the full stand
  number with no fill-in, status pixel or Identify, dark without a number.
  `stand_hotspot_channel` picks 1, 5 or 9, whichever the fewest access points
  heard overlap (primary channels fewer than 4 apart), the lowest of a tie.
  Tests: `tests/test_stand_hotspot.py`.
- **Shell:** the gesture writes the NVS flag and restarts (not while firmware
  is on trial, since that reboot would roll it back). At boot the flag opens
  the hotspot only with a valid identity record: its WPA2 password is the
  first 8 bytes of HMAC-SHA256(stand key, "hotspot") in hex, so a stand
  without a key has none anyone could know. Before the AP starts, a blocking
  STA scan feeds the channel choice. AP: 11g/n only, HT20, 11b rates off,
  TX rate fixed at 12 Mbit/s, beacon 100 ms, CCMP, 2 clients, max TX power
  24 × 0.25 dBm = 6 dBm, SSID = device name (`Phosphor-…`). Reboot after
  10 min stays. The stored test network keeps its old NVS layout; `channel`
  is ignored, so networks stored by older firmware still load. The page lost
  its channel field.
- **Manager:** `/api/stands` lists each stand's `hotspot` {ssid, password};
  the Stands tab shows them under Details. The test pins the password as a
  literal.
- **README:** the BOOT hotspot section is rewritten; the old setup and
  `enroll.py` moved under "Ältere Firmware". `enroll.py` uses the old
  fleet-key password and doesn't work with this firmware.

**Not checked here (operator):** `idf.py build` (no ESP-IDF or rustc in this
workspace). On hardware: that the hotspot appears with the password from the
Manager, on 1/5/9 at 20 MHz, and that saving a test network makes the stand
join it. ESP-IDF calls that might be refused or differ on 5.5.6:
`esp_wifi_set_bandwidth` before `esp_wifi_start`, `esp_wifi_config_11b_rate`,
`esp_wifi_config_80211_tx_rate` (each fails closed through
`ESP_ERROR_CHECK`: the stand reboots instead of running a non-compliant
hotspot). Beacons may still go out at 6 Mbit/s: ESP-IDF has no setting for
the AP's basic rates that I know of; check with a sniffer.

**2026-12-19, after review.** Fixed:
- The gesture does nothing on a stand without a key, instead of rebooting it
  for a hotspot it then won't open.
- A setup request left by older firmware doesn't open the hotspot on an image
  on trial (its 10-minute reboot would roll the image back): the rollback
  check now runs before the hotspot decision.
- The AP protocol is 11b/g/n, a set ESP-IDF lists; "no 802.11b" comes from
  `esp_wifi_config_11b_rate(WIFI_IF_AP, true)`. 11g/n alone might be refused.
- Comments name `wifi_setup.c` as where the firmware derives the password;
  `sizeof` idiom in `stand_hotspot_channel`.

Left open, for the operator:
- Beacons may still go out at 6 Mbit/s, so "at least 12 Mbit/s" is only
  met for data frames until a sniffer says otherwise.
- `esp_wifi_config_80211_tx_rate` may be deprecated in 5.5 (a warning).
- If any AP setting is refused, the stand reboots into normal playback with
  no hint; check the serial log.
- `enroll.py` no longer works with this firmware (old fleet-key password);
  ticket 12 retires it.
- A test network saved while 40C3 is visible is only kept if the stand gets
  an address on it before the next reboot (the old trial-then-confirm rule).
- The C and Python password derivations share only the pinned test value.
