# 12: Stand plays releases at their start time

Spec: [venue mode, stage 1](../../venue-mode/spec.md) (Firmware: stand logic core; user stories 68–77). ADR 0002.

**What to build:** a **stand** plays exactly the **release** the Manager names, switching at its **start time** and joining late at the matching position, and behaves sensibly at boot before it has time.

**Blocked by:** 11 (Stand clock from Manager time).

**Status:** ready-for-agent

- [ ] Before a future start time the current show keeps playing; at the start time it switches with the 150 ms fade
- [ ] A past start time: once synced, fade in at (Manager time − start time) mod length immediately
- [ ] The named revision plays even if lower than the stored one
- [ ] No **place** in the release → the old show fades out and the **offline animation** shows, with no status pixel
- [ ] The release and its start time are stored (NVS via the shell) and resume at the right place after a reboot once synced
- [ ] Boot with a stored release: offline animation up to 30 s while syncing, then fade in; no sync after 30 s → play from the beginning on the stand's own clock, step into place when sync arrives
- [ ] Playback continues indefinitely through Wi-Fi or Manager loss with no hint
- [ ] Host tests for every rule above
