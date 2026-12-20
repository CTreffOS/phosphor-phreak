# 10: Recover interrupted rollouts

Spec: [Stage 2](../spec.md), stories 33–37.

**What to build:** An operator can recover a paused rollout after failure or Manager restart without accidentally authorizing a second stand while the first outcome is unknown.

**Blocked by:** 09 (Sequential rollout)

**Status:** resolved

- [x] Reopen durable progress and visual approval for this rollout only. Reconcile outstanding work with stand reports and continue safety checks. Require manual resume and fresh eligibility checks before any new start.
- [x] Display unknown outcomes explicitly. Require definitive device status or recorded operator verification of power-off or isolation. Withdraw an unresolved attempt before proceeding; late messages cannot reactivate it.
- [x] Once accounted for, offer Retry, Skip or Stop. Keep skipped targets visibly incomplete. Never bypass first-stand approval or silently repeat a failed attempt.
- [x] Exercise browser recovery and restart the Manager in tests during transfer, reboot, missing final acknowledgement and visual approval. Verify late reports, manual isolation, retry, skip, stop and unchanged history after image deletion.

## Comments

- Rebuilt the native preview engine and ran the full suite with `/workspace/.venv/bin/python`: 398 tests passed. Signed synthetic polls cover restarts during transfer, reboot, missing final report and visual approval; late reports, isolation and withdrawal; retry, skip, stop, eligibility rechecks, approval gating and retained history after image deletion.
- The synthetic 390 × 844 browser fixture restarted the Manager and exercised recovery, retry, skip, unknown status, recorded power-off and stop. No deployment, hardware flash or real credentials were used. Firmware sources were unchanged.
- Stage 2 review follow-up: the same localhost browser fixture verifies that
  retry is visible after Manager restart and page reload, with the image
  library still closed. It also checks the unknown outcome message for
  Stand 3 and the stored skip and isolation history.
