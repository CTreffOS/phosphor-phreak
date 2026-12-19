# 03: Restore previous

Spec: [Stage 2](../spec.md), stories 10–15, 19. ADRs 0001 and 0002.

**What to build:** From Release history, recover any past show using the hardware currently in the room. Repair assignments in review and approve a fresh synchronized release while preserving work in progress.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] Keep history browsable during a pending release but wait for its start time before restoring. Copy historical coordinates, places, names, inclusion and cues. Match live assignments by place number only.
- [ ] Highlight renamed, removed and unmatched places. Allow review-only repairs. Require normal validation including at least one included place and a unique known stand for each included place.
- [ ] Recheck the live revision and absence of pending approval at commit time. Reject stale review and require a fresh one. Use the normal protected approval path and create a new immutable revision with a fresh shared start time.
- [ ] Preserve prior history, draft contents and version, and independent brightness settings. Show Draft/Live differences when applicable.
- [ ] Exercise browser review and Manager-to-stand playback with a replacement stand, changed names, missing and duplicate assignments, overlapping approvals and a late join. Confirm existing Stage 1 history works and cancel leaves everything unchanged.
