# 03: Restore previous

Spec: [Stage 2](../spec.md), stories 10–15, 19. ADRs 0001 and 0002.

**What to build:** From Release history, recover any past show using the hardware currently in the room. Repair assignments in review and approve a fresh synchronized release while preserving work in progress.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [x] Keep history browsable during a pending release but wait for its start time before restoring. Copy historical coordinates, places, names, inclusion and cues. Match live assignments by place number only.
- [x] Highlight renamed, removed and unmatched places. Allow review-only repairs. Require normal validation including at least one included place and a unique known stand for each included place.
- [x] Recheck the live revision and absence of pending approval at commit time. Reject stale review and require a fresh one. Use the normal protected approval path and create a new immutable revision with a fresh shared start time.
- [x] Preserve prior history, draft contents and version, and independent brightness settings. Show Draft/Live differences when applicable.
- [ ] Exercise browser review and Manager-to-stand playback with a replacement stand, changed names, missing and duplicate assignments, overlapping approvals and a late join. Confirm existing Stage 1 history works and cancel leaves everything unchanged.

Verification on `s2-03` after integrating `c65aa8f`: rebuilt the native engine, passed all 293 Python tests
and `node --check manager/static/release.js`. Manager tests reopen Stage 1-format
history, abandon a review without writes, reject invalid assignments and stale
reviews, and check draft and history preservation. Signed native polls verify
replacement and late-joining stands play the same restored white cue at the
preserved 50% fleet brightness.

Central verification pending: exercise Release → History → Restore previous,
including Cancel, in the browser. Check per-stand adjustments after their
integration. No hardware tested.
