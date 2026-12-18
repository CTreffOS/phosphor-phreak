# Stand states

Type: grilling
Status: open
Blocked by: 02, 04

## Question

What does a **stand** do in each situation? Cover: boot, joining Wi-Fi, reaching the **Manager**, playing; Wi-Fi lost, Manager unreachable, Manager reachable again; a new **release** arriving while the **offline animation** or an older release plays; playing before the first time sync (start at the beginning, or wait?); the stand being removed from a release (every stand receives the current release; a stand with no **place** in it shows the offline animation); waiting for a release's **start time**; the Manager rejecting the stand's signature. When does the stand show its **stand number** at boot (before or while joining Wi-Fi), and what does it show if it has none yet? When does the BOOT hotspot run, and what does the show do meanwhile? Which situations does the **offline animation**'s status pixel tell apart, and in which colours (see [Offline animation look](04-offline-animation-look.md); prototype: lilac = no Wi-Fi, amber = no **Manager**)? Which of today's behaviours in `node.c` (two-second group wait, standalone start, leader/follower clock) go away?
