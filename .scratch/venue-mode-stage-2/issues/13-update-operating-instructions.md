# 13: Update operating instructions

Spec: [Stage 2](../spec.md), stories 21–22, 40–44.

**What to build:** Give operators one German checklist with the Manager’s exact English labels and give contributors English verification instructions using the final build and launch commands.

**Blocked by:** 12 (Retire legacy tools)

**Status:** ready-for-agent

- [ ] Rewrite the README in order: deploy and back up the Manager, provision over USB, test on the travel router, check one stand on site, then operate the show. Link deployment detail and cover Test on device, Restore previous and both brightness controls.
- [ ] Separate recovery and signed firmware maintenance from show approval. Cover initial USB upgrade, BOOT test network, private signing key backup off the VPS, first-stand visual check, rollout interruption, rollback and unknown outcomes.
- [ ] Document optional ESPHome installation only in the hardware reference. Remove instructions for GTK, simulation, obsolete enrollment and ESPHome fleet rollout.
- [ ] Update English agent instructions with the relocated native build, full Python suite, WebAssembly build, browser checks and separate three-stand hardware checklist. Preserve playback, RGBW, design, credential and rollout safeguards.
- [ ] Verify the documented local commands in the final layout, check links and English labels against the Manager, and ensure the guide distinguishes manual hardware and venue steps from automated verification.
