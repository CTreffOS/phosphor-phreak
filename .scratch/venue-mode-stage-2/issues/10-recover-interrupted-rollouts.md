# 10: Recover interrupted rollouts

Spec: [Stage 2](../spec.md), stories 33–37.

**What to build:** An operator can recover a paused rollout after failure or Manager restart without accidentally authorizing a second stand while the first outcome is unknown.

**Blocked by:** 09 (Sequential rollout)

**Status:** ready-for-agent

- [ ] Reopen durable progress and visual approval for this rollout only. Reconcile outstanding work with stand reports and continue safety checks. Require manual resume and fresh eligibility checks before any new start.
- [ ] Display unknown outcomes explicitly. Require definitive device status or recorded operator verification of power-off or isolation. Withdraw an unresolved attempt before proceeding; late messages cannot reactivate it.
- [ ] Once accounted for, offer Retry, Skip or Stop. Keep skipped targets visibly incomplete. Never bypass first-stand approval or silently repeat a failed attempt.
- [ ] Exercise browser recovery and restart the Manager in tests during transfer, reboot, missing final acknowledgement and visual approval. Verify late reports, manual isolation, retry, skip, stop and unchanged history after image deletion.
