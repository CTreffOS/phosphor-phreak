# Test on device, Restore previous and brightness

Type: grilling
Status: resolved
Blocked by: 05, 07

## Question

How do the remaining stage-2 controls work? **Test on device:** the protocol reserves `test` {revision, until} (see [Stand ↔ Manager protocol](05-stand-manager-protocol.md)). What is tested (the **draft**, as an unapproved image?), on which **stand**, for how long, whether the clock still applies, and how a test ends (End test, timeout, new **release**). **Restore previous:** every release is kept, and the Manager names the revision a stand plays (ADR 0002). Is restoring a new approval of an old release's content under a new revision, with its own **start time**, and what happens to the draft? **Brightness:** the protocol reserves `level`. Is it per stand or for the whole fleet, does it belong to a release or stand apart from it, and does the offline animation stay absolute (see [Stand states](06-stand-states.md))? Where each control sits in the four tabs (see [Manager web app design](07-manager-web-app-design.md)).

## Answer

### Test on device

- In Timeline, pick any draft place (even excluded or unassigned) and one reachable, compatible stand. Default to the assigned stand when possible; allow a spare. Confirm before interrupting live playback.
- Test captures the draft at that moment. Play the chosen place from the beginning on receipt, looping for two minutes on a local timer even without Wi-Fi. Later edits require another Test, which takes a fresh snapshot and restarts the timer. Never approve the snapshot or replace the stored release. Other stands continue uninterrupted.
- Show target, countdown, pending/confirmed/unreachable status and End test across tabs. End test takes effect on the next successful poll. Expiry, reboot or a new release taking effect also ends the test. Resume normal playback at the current show position, including the offline animation when there is no applicable release. Identify and setup displays retain priority while the timer runs.
- One active device test across the fleet. Accept a request only once, within 15 seconds of issue. Never restart it on repeated polls or reboot. Expire unacknowledged requests after 15 seconds, but account for a lost acknowledgement: before switching stands, require confirmation the test stopped or wait until the latest possible expiry (up to 135 seconds from issue).

### Restore previous

- Browse any past release in Release history. Wait for any pending release to start before restoring. In a separate review, use the historical plan, place names, inclusion and cues. Match current live assignments by place number, never by name. Highlight changed names, removed places and missing assignments. Repair assignments in review; require a unique known stand for each included place and normal release validation.
- Require fresh review if the live release changes. Approval creates a new revision with a fresh synchronized start time. Preserve all history and the editable draft; show Draft/Live differences. Brightness stays unchanged.

### Brightness

- In Stands, save sliders on release: fleet brightness 0–100% (default 25%) and a dim-only adjustment per physical stand 0–100% (default 100%). Show the effective level (25% × 80% = 20%), distinguish saved from confirmed settings and label unsupported firmware.
- Apply independently of releases on the next successful poll. Remember the last received effective level across reboots. Scale all RGBW channels for releases and device tests. Explain that 0% darkens only shows and tests: the offline animation, status, stand number, Identify and setup displays retain their own levels.
