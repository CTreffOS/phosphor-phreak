# Stand states

Type: grilling
Status: resolved
Blocked by: 02, 04

## Question

What does a **stand** do in each situation? Cover: boot, joining Wi-Fi, reaching the **Manager**, playing; Wi-Fi lost, Manager unreachable, Manager reachable again; a new **release** arriving while the **offline animation** or an older release plays; playing before the first time sync (start at the beginning, or wait?); the stand being removed from a release (every stand receives the current release; a stand with no **place** in it shows the offline animation); waiting for a release's **start time**; the Manager rejecting the stand's signature. When does the stand show its **stand number** at boot (before or while joining Wi-Fi), and what does it show if it has none yet? When does the BOOT hotspot run, and what does the show do meanwhile? Which situations does the **offline animation**'s status pixel tell apart, and in which colours (see [Offline animation look](04-offline-animation-look.md); prototype: lilac = no Wi-Fi, amber = no **Manager**)? Which of today's behaviours in `node.c` (two-second group wait, standalone start, leader/follower clock) go away?

## Answer

Decided in a grilling session on 18 Dec 2026. New glossary term: **test network**.

### Boot

- At power-on the stand shows its **stand number** (fill-in, about 5.5 s) while it joins Wi-Fi in the background. A stand with no stand number skips the display.
- **Before the first time sync** with a stored release: show the **offline animation** for up to 30 s while collecting samples (about 4 polls). Once synced, fade in at the matching position. With no sync after 30 s (Wi-Fi or Manager down), play the release **from the beginning on the stand's own clock**. When sync arrives, step into place with the 150 ms seek fade.

### Losing and regaining the connection

- While a release plays: on Wi-Fi loss or Manager loss, **keep playing on the corrected clock, indefinitely, with no visible hint**. The Manager shows "last seen". When the connection returns, the clock rules from [Keeping stands in step by clock](02-clock-sync-accuracy.md) apply: slew under 125 ms off, otherwise step with the fade.
- **Status pixel**, only while the offline animation plays (pixel 12, blinking, see [Offline animation look](04-offline-animation-look.md)):
  - **lilac:** no Wi-Fi (not joined, or no IP address);
  - **amber:** Wi-Fi, but the Manager can't be reached (DNS, TLS, timeout);
  - **red:** the Manager refuses the stand (bad signature, or no key in NVS). Needs USB provisioning. The stand keeps polling at the 60 s backoff;
  - **none:** the Manager is reachable and there's no release, or the stand has no **place** in it.

### New releases

- **Start time in the future:** keep showing what plays now (offline animation or the old release). At the start time, switch with the 150 ms fade, on the loop boundary the Manager picked.
- **Start time already past** (missed switch, fresh stand): once synced, fade in at the matching position immediately.
- **No place in the new release:** at the start time, fade out the old release and show the offline animation, with no status pixel.

### Brightness

- The offline animation's 3–18 % levels are **absolute**: it ignores the brightness setting. Scaling by the default 25 % would leave it under 5 %.
- Releases keep the stored level (NVS `level`, default 25 %) until stage 2 adds brightness.

### Stand number changes

- When a poll changes the stand's **stand number** (renumbered by the Manager), the stand shows the new number once, so whoever fixes the sticker can read it.
- **Identify** works in any state, then returns to what was showing.

### BOOT hotspot and test network

- The gesture stays: hold BOOT about 4 s, release. The stand reboots into a setup hotspot that stores **one test network** (WPA2: SSID, password). The stand joins **40C3 if it can see it, otherwise the test network**, so stands can poll the Manager before the event. A stand that sees 40C3 but has no address after 60 s falls back to the test network and retries 40C3 every 5 minutes (amended by [Testing before and at the event](09-pre-event-testing.md)).
- The hotspot obeys the venue rules everywhere: channel 1, 5 or 9 at 20 MHz, no 802.11b, at least 12 Mbit/s, about 6 dBm, SSID not starting with "40C3". Today's setup page offers channels 1–11 and opens the hotspot on the stored channel; both change.
- While the hotspot runs (at most 10 minutes, then reboot), the show stops and the strip holds the **stand number** steady.

### Removed from `node.c`

- The 2 s group wait, standalone start (`solo_start_at`, `solo_clock`), the leader/follower clock and beacons.
- The automatic hotspot after 45 s without a network.
- Test mode (`trial`, back as a poll field in stage 2) and staging (`stage`).
- **Stays:** the firmware rollback check (`pending_firmware`, invalid after 120 s). Firmware flashed over USB never enters the pending state, so in stage 1 it does nothing. Stage 2 builds on it.
