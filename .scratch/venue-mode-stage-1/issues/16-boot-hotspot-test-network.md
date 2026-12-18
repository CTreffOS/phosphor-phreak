# 16: BOOT hotspot for the test network

Spec: [venue mode, stage 1](../../venue-mode/spec.md) (Firmware: BOOT hotspot; user story 85). Decision ticket 06 of the map.

**What to build:** holding BOOT about 4 s opens a setup hotspot that follows the venue's access-point rules and stores one **test network**; the strip holds the **stand number** meanwhile, and the stand reboots after 10 minutes.

**Blocked by:** 14 (Stand on the network).

**Status:** ready-for-agent

- [ ] Only the BOOT gesture opens the hotspot
- [ ] Channel 1, 5 or 9 at 20 MHz, no 802.11b, at least 12 Mbit/s, about 6 dBm, SSID not starting with "40C3"; the setup page drops the channel 1–11 picker
- [ ] Stores one test network (WPA2 SSID and password)
- [ ] Show stops, strip holds the stand number steady; reboot after at most 10 minutes
- [ ] Firmware builds with `idf.py build` (if available); host tests for any logic in the core
- [ ] Hardware check for the operator: the hotspot appears, saving a test network makes the stand join it
