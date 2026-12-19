# 02: Stand adjustments

Spec: [Stage 2](../spec.md), stories 17–20.

**What to build:** An operator can dim an individual stand and see its effective output. The adjustment travels with the hardware when assignments change.

**Blocked by:** 01 (Fleet brightness)

**Status:** ready-for-agent

- [ ] On Stands, save a 0–100% adjustment on slider release, default 100%. Persist by hardware identity. Display the product of fleet brightness and adjustment: 25% × 80% gives 20%.
- [ ] Recompute on either change, confirm the effective level through polls and preserve it on offline reboot. Reassignment never transfers a correction to replacement hardware.
- [ ] Check phone-sized controls and test two stands through the Manager: independent levels, changing the fleet slider, zero, persistence, reassignment, a new release and delayed confirmation. Preserve the dedicated white channel and fixed indicator levels.
