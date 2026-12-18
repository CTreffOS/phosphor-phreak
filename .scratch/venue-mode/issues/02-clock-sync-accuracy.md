# Keeping stands in step by clock

Type: research
Status: resolved

## Question

Without direct stand-to-stand radio (ADR 0001), stands derive show position from a shared clock. How closely can ESP32-C3 stands on a busy event Wi-Fi agree on time using (a) SNTP over IPv6 (ESP-IDF `esp_sntp`, public NTP pools, venue NTP if any) or (b) timestamps from the **Manager** in poll responses (NTP-style round-trip correction over HTTPS)? How much does the ESP32-C3 clock drift between syncs? Compare the expected spread with what a hard color change across the room needs to look simultaneous (human perception of asynchrony, roughly tens of milliseconds). Recommend a source, a resync interval, and how a stand should correct its show position (jump vs. slew).

## Answer

Findings: `research/clock-sync-accuracy.md` on branch `research/clock-sync-accuracy` (commit `999f9f7`, pushed).

- **Source: timestamps from the Manager in poll responses**, using the standard NTP four-timestamp exchange (µs T1/T2/T3 in the JSON body, not the HTTP `Date` header). Expected spread between stands is about 1–10 ms. Stock ESP-IDF 5.5.6 SNTP has round-trip compensation off, so expect about 10–30 ms, outliers over 100 ms, and up to 72 ms/h drift between hourly syncs. Run chrony on the Manager host.
- **Interval and filter:** one sample per poll (every 10–30 s), about 4 samples at boot before playback. Use the sample with the smallest round trip out of the last 8. Drop samples over 2× the window minimum or 200 ms, and any taken over a new connection or TLS handshake. Fit the frequency error over about 10 min, capped at ±100 ppm.
- **Correction:** under 125 ms, slew the show rate by at most 1.6 %. Otherwise, or before playback starts, step using the existing 150 ms seek fade. If the Manager is unreachable, keep playing on the frequency-corrected clock. Keep SNTP and `settimeofday` out of playback.
- **Target:** spread ≤ 10 ms, hard limit 20 ms. Order judgment needs about 20 ms. Neighbouring lights can be told apart at 1–5 ms (apparent motion).
- **Separate finding:** the render loop (`vTaskDelay(25 ms)` at a 100 Hz tick, `node.c:447`) adds up to one frame of spread by itself. Frames must be scheduled on the shared clock's grid.
- **Unmeasured until on site:** Wi-Fi round-trip times to the Manager, each stand's actual crystal error, and the actual spread (film at 240 fps).
