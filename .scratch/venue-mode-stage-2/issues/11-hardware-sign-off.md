# 11: Hardware sign-off

Spec: [Stage 2](../spec.md), stories 1–39, 43; Testing Decisions, hardware gate.

**What to build:** Provide a reproducible acceptance record for the combined Stage 2 build on real ESP32-C3 stands. This ticket requires an operator with hardware. Automated results alone cannot complete it or authorize cleanup.

**Blocked by:** 02 (Stand adjustments), 03 (Restore previous), 10 (Recover interrupted rollouts)

**Status:** ready-for-agent

**Deferred — do later:** All remaining verification and sign-off items below are deferred. They remain open, and ticket 12 cleanup stays blocked until the required hardware checks pass and the operator approves the tested build.

- [ ] Record build identities, date, operator, stand numbers, setup, results and any failures. Rebuild the native engine, run the full Python suite, build WebAssembly and firmware, and check affected browser controls including phone-sized Stands.
- [ ] On the travel-router test network use at least three real stands. Verify the USB upgrade, preserved identity, stored playback, test network and BOOT recovery. Check synchronized releases, late joining, outages, 240 fps clock spread (target ≤10 ms, hard limit 20 ms) and a two-hour soak with stable free heap.
- [ ] Demonstrate device test and synchronized return, restore after hardware replacement with draft intact, fleet and individual brightness after offline reboot, and unaffected peers. Verify a restored release also takes priority during maintenance.
- [ ] Demonstrate a signed update on one playing stand, in-person visual approval before proceeding, sequential rollout and real local rollback of an unconfirmed update. Record what the Manager and stand actually reported.
- [ ] Before rollout confirm the running stand reports updater 4 with `restore_rescue: 1`, the target image declares `PP-RECOVERY-PROTOCOL-4`, and the verified fallback is the selected valid slot. Verify compatible older signed targets use the same safeguards; verify incompatible targets and incompatible PPR4 USB images are refused before any write. Do not attempt a legacy USB downgrade without a separately designed and hardware-verified procedure.
- [ ] On expendable hardware under operator control, independently verify bootloader selector initialization, interrupted USB marker consumption and selector-restoration power cuts in both `ota_0`/`ota_1` directions, including a trial boot with no previous selector. Record actual flash, boot and recovery results; the native selector model is not hardware evidence and does not cover permanent flash/NVS faults.
- [ ] Obtain explicit operator approval for this tested build and record the evidence and decision in ticket 12 before completion. If hardware, approval or a passing result is missing, keep cleanup blocked. Venue network checks remain separate.

## Comments

- 2026-12-20: The approved OTA downgrade restriction and selector-restoration fixes have automated coverage, including IDF-source-backed flash models, but no real stand was flashed, power-cycled or signed off. The legacy incompatible-image USB path remains unspecified and is not supported by the supplied upgrader. This ticket and cleanup remain blocked on hardware evidence and operator approval.

- 2026-12-20: Power-failure recovery is not guaranteed. An affected stand can require USB recovery; do not assume identity, network or show data survives until verified on hardware. Unaffected stands must continue playback. Record ordinary rollback and preservation evidence separately; no hardware sign-off is implied by software tests.
