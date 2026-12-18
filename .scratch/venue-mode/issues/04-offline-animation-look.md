# Offline animation look

Type: prototype
Status: resolved

## Question

What should the **offline animation** look like on a 12-pixel GRBW strip? It should look good, with no setup, while a **stand** has no **release** to play. Should every stand show it independently (no shared clock assumed), and should it be built from existing engine cues (Solid/Fade/Pulse via `engine.rs`) or be separate firmware code? Does it hint at the stand's state (e.g. no Wi-Fi vs. no **Manager**) subtly, or not at all?

Also design the **boot-up stand-number display**: a stand shows its **stand number** in binary on the 12 LEDs (see [Manager server design](03-manager-server-design.md)). Decide the bit order (which end is 1), colours for 1 and 0 that read well in a bright hall (the white LED is separate), how long it shows, and whether Identify reuses it.

## Answer

Decided with the prototype on 18 Dec 2026. Prototype: `firmware/prototype-offline-animation.html` on branch `prototype/offline-animation` (variant F, number 3, Identify "blink, number, blink, number", Hint "one status pixel"). The other variants stay on that branch only.

### Offline animation

- **Rainbow breathing:** all 12 pixels breathe together, 8 s per breath (4 s up, 4 s down), between a floor of 3 % (8/255) and a peak of 18 % (46/255). It never goes dark. Each breath takes the next of 12 hues round the colour wheel (30° steps, red → orange → yellow → … → magenta), so a full turn takes 96 s.
- **Built from engine cues, no new render code:** a built-in PP01 show of 24 Fade cues (floor of hue n → peak of hue n, 4 s; peak of hue n → floor of hue n+1, 4 s), 334 bytes, so the colour changes while the strip is dim, compiled into the firmware and rendered by `pp_color`. The firmware calls `pp_color` with fixed x = y = 0 rather than looking up its MAC, because the built-in show addresses no **stand**. Fades are linear (the engine has no easing), which looked fine. At these low levels a fade steps about every 110 ms, and the steps near the floor are the most likely to be visible; check on hardware that the steps don't show. Slowed down and given a floor after a first review (6 s breaths fading to black felt too fast and too dark), then set to 3–18 %.
- **Independent per stand:** no shared clock assumed. Stands that are out of step just breathe and change colour at different moments, which reads as calm, not broken.
- Rejected: comet and today's white chase (out of step across stands they look busy and broken), phosphor afterglow (fine but needs per-pixel code), the engine wave (feeds the engine per-pixel positions it never gets during a show).

### Situation hint

- **One status pixel:** pixel 12 (the far end from the ones bit) blinks 1 s in every 3 s at about 35 %, on top of the breathing, in a colour that names the situation. Prototype values: lilac = no Wi-Fi, amber = Wi-Fi but no **Manager**. No status pixel when the Manager is reachable and there is just no **release**.
- [Stand states](06-stand-states.md) decides the exact set of situations it distinguishes. Because the breathing passes through every hue, the status pixel is told apart by its blink rhythm, not its colour alone. Check this on real hardware.

### Stand number display

- **Fill-in from pixel 1:** pixel 1 is the ones bit. Bits light up one by one, 120 ms apart, so the animation itself shows the reading direction. Pixels above the highest 1 stay dark. Then hold. Total about 5.5 s.
- **Colours:** 1 = leaf green (`#75B54B`, about 90 %), 0 = dim white LED (W = 20/255), so a 0 never looks like a dead pixel.
- **Range:** fewer than 50 stands, so at most 6 bits (pixels 1–6). Pixels 7–12 stay dark.
- **Mounting:** strips are mounted horizontally. Which end is pixel 1 is read from the fill-in direction, so mounting either way round works.

### Identify

- **Reuses the number display:** blink (today's full-strip blink at 55, 200 ms on/off) 1.5 s → stand number about 5.5 s → blink 1.5 s → stand number about 5.5 s, about 14 s total, then back to whatever was showing. Timings are tunable on site.
