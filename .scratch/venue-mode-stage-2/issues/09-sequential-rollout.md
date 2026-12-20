# 09: Sequential rollout

Spec: [Stage 2](../spec.md), stories 25–27, 31–34, 37–39.

**What to build:** After visual approval, an operator can update a fixed selection of remaining stands one at a time and see exactly where work pauses. Show approval always takes priority.

**Blocked by:** 08 (Confirm or roll back)

**Status:** resolved

- [x] Require visual approval for this rollout and image. Offer individual selection and Select all eligible. Freeze the selection; returning or newly eligible stands never join automatically. Recheck each target before starting.
- [x] Show queue position, transfer, reboot, confirmation, rollback and error details on phone-sized Stands. Persist selection, progress, approval and history. Prevent deletion of active images and retain history when unused images are deleted.
- [x] Start only after the previous target reports successful confirmation. Pause on the first failure, missing confirmation or newly ineligible target. Pause prevents another start. Stop also withdraws offers and cancels unswitched work. Preserve authorized reboot safety checks.
- [x] Normal show approval pauses firmware work without delaying the release. Cancel unswitched downloads; allow an authorized reboot to prove the same release or roll back. Recheck before resuming.
- [x] Exercise browser controls and signed polls from several stands. Verify no overlapping updates, no automatic arrivals, no reused approval between rollouts and correct behavior during show changes at download and reboot.

## Comments

- Rebuilt the native preview engine and ran the Python suite with `/workspace/.venv/bin/python` (383 tests passed). Signed Manager poll tests cover three stands, confirmation gating, frozen selection, visual approval across restart, image protection and retained history, pause/stop, failure, missing confirmation, target rechecks, and show approval during transfer and reboot.
- A synthetic 390 × 844 browser fixture exercised individual selection, Select all eligible, progress, visual rejection and separate approval, sequential offers, pause and stop. No deployment, hardware flash or real credentials were used. Firmware sources were unchanged.
- Recovery of failed or unknown attempts, including retry, skip and recorded isolation, remains ticket 10; this slice keeps those cases paused and will not resume past them.
- Stage 2 review follow-up: the phone-sized Chromium regression checks that
  Stands exposes a pending visual decision and a running rollout on reload
  with Firmware images still closed. Pause messages identify the affected
  stand by number.
