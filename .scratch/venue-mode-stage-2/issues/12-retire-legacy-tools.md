# 12: Retire legacy tools

Spec: [Stage 2](../spec.md), stories 41–44.

**What to build:** In a separate change after hardware approval, make the Manager and firmware independently buildable without the desktop editor. Preserve the current setup, recovery and hardware reference workflows.

**Blocked by:** 11 (Hardware sign-off)

**Status:** ready-for-agent

- [ ] Before removal, verify the recorded tested build, results and explicit operator approval below. Missing evidence blocks this ticket.
- [ ] Move show encoding, plan handling, stand naming, Timeline presets, the Manager favicon and licensed fonts into the Manager package. Remove the editor search-path requirement. Preserve independent firmware word generation, font serving and the 40C3 palette.
- [ ] Move the native build script beside the shared renderer. Update WebAssembly, native tests, container inputs and ignore rules. Preserve geometry, looping, RGBW, image-limit, naming and buffer-limit coverage before removing mixed legacy tests.
- [ ] Remove the editor directory, GTK UI, artwork, desktop packaging, simulation, legacy fleet and release tooling, old enrollment and its exclusive helpers and tests. Retain USB test-network provisioning, esptool, both BOOT setup routes and hotspot tests.
- [ ] Remove ESPHome fleet rollout tooling and inventory example. Keep the hardware YAML and secrets example. Verify remaining consumers before making ESPHome optional.
- [ ] Verify native and WebAssembly builds, full Python suite, Manager launch and browser preview, container and firmware builds without editor dependencies.

## Hardware evidence from ticket 11

Pending. Record build identities, operator, date, stands, results and explicit approval here before cleanup.
