# 03: Restore previous

Spec: [Stage 2](../spec.md), stories 10–15, 19. ADRs 0001 and 0002.

**What to build:** From Release history, recover any past show using the hardware currently in the room. Repair assignments in review and approve a fresh synchronized release while preserving work in progress.

**Blocked by:** None (can start immediately)

**Status:** resolved

- [x] Keep history browsable during a pending release but wait for its start time before restoring. Copy historical coordinates, places, names, inclusion and cues. Match live assignments by place number only.
- [x] Highlight renamed, removed and unmatched places. Allow review-only repairs. Require normal validation including at least one included place and a unique known stand for each included place.
- [x] Recheck the live revision and absence of pending approval at commit time. Reject stale review and require a fresh one. Use the normal protected approval path and create a new immutable revision with a fresh shared start time.
- [x] Preserve prior history, draft contents and version, and independent brightness settings. Show Draft/Live differences when applicable.
- [x] Exercise browser review and Manager-to-stand playback with a replacement stand, changed names, missing and duplicate assignments, overlapping approvals and a late join. Confirm existing Stage 1 history works and cancel leaves everything unchanged.

## Comments

Verification on `s2-03` after integrating `c65aa8f`: rebuilt the native engine, passed all 293 Python tests
and `node --check manager/static/release.js`. Manager tests reopen Stage 1-format
history, abandon a review without writes, reject invalid assignments and stale
reviews, and check draft and history preservation. Signed native polls verify
replacement and late-joining stands play the same restored white cue at the
preserved 50% fleet brightness.

Integrated verification on `1f84d09`: headless Chromium and a localhost Manager
opened a database seeded by the Stage 1 Manager at `5a5a8f8`. Release → History
remained browsable while restore was disabled during a pending release. Restore
previous kept the replacement by place number, showed the rename, removal and
missing assignment, and disabled approval for missing and duplicate assignments.
Cancel discarded repairs without changing the draft, release history or stand
settings. Approval from a second browser tab blocked an open restore review
both while the new release was pending and after it became live.

A fresh review approved a new revision with the historical coordinates, names
and cues, leaving prior history and the draft version and contents intact.
Release showed Draft/Live differences. Signed polls delivered the same start
time to the replacement and late-joining stands. The native renderer showed
both in the restored white cue at the same show time: 40% on the replacement
(50% fleet × 80% adjustment), 50% on the late joiner. The removed stand did not
play the restored cue.

Native and WebAssembly builds, `node --check manager/static/release.js` and all
453 Python tests passed. Browser and playback verification used synthetic stands
only; no hardware was tested.
