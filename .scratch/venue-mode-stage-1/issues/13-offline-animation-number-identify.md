# 13: Offline animation, status pixel, stand number and Identify

Spec: [venue mode, stage 1](../../venue-mode/spec.md) (Firmware: offline animation, stand-number display). Decision tickets 04 and 06 of the map.

**What to build:** a **stand** without a **release** breathes through the rainbow, with pixel 12 telling its situation; it shows its **stand number** at boot, runs Identify when asked, and shows a changed number once.

**Blocked by:** 02 (Stand logic in plain C, ESP-NOW removed).

**Status:** ready-for-agent

- [ ] Built-in PP01 show of 24 Fade cues: floor 8/255 → peak 46/255 of hue n over 4 s, peak of n → floor of n+1 over 4 s, 30° hue steps; rendered by `pp_color` at x = y = 0; absolute levels (brightness ignored)
- [ ] Status pixel 12 blinks 1 s in every 3 s at about 35 %: lilac (no Wi-Fi), amber (Manager unreachable), red (refused or no identity); none when all is well; only during the offline animation
- [ ] Boot display: fill-in from pixel 1 (ones bit), 120 ms per bit, 1 = `#75B54B` at about 90 %, 0 = white LED 20/255, pixels above the highest 1 dark, then hold (about 5.5 s); skipped without a number
- [ ] Identify: full-strip blink at 55, 200 ms on/off 1.5 s → number → blink → number (about 14 s), then back; runs once per counter rise, never on the first poll after boot
- [ ] Stand-number authority: identity record number, overridden by a Manager number stored in NVS; a changed number shown once
- [ ] Host tests: levels and hue order, each status colour and its absence during a release, number bits, Identify trigger rules, number change shown once
- [ ] Hardware check for the operator (not the agent): fade steps near the floor, status pixel readable against the breathing
