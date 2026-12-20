# 03: Lightweight Manager images with focused firmware PR checks

Status: ready-for-agent

**Spec:** [Firmware bundles independent of Manager image builds](../spec.md)

**What to build:** A Manager-only change builds its Docker image without ESP-IDF
or firmware compilation. Firmware-related PRs still compile real ESP32 firmware
in a separate, secret-free check, and browser USB operations continue using
persisted uploaded bundles.

**Blocked by:**
- 01: Signed firmware bundles end to end.
- 02: Publish and deliver firmware bundles from protected tags.

- [ ] Remove the ESP-IDF firmware build/export stage and firmware-version
      coupling from Manager image builds and associated build arguments.
- [ ] Remove runner disk-reclamation steps needed only by that stage from
      Manager-image jobs; keep any required resource handling scoped to the
      separate firmware job.
- [ ] Keep WebAssembly compilation for Timeline previews, frontend checks,
      bundled fonts and the self-hosted browser flashing library.
- [ ] Build and start the Manager image without local firmware build outputs
      or a pre-existing uploaded bundle.
- [ ] Add a separate secret-free ESP-IDF PR compile check covering actual ESP32
      shell code, selected only when firmware or effective build dependencies
      change. It must not sign, publish or deliver anything.
- [ ] Cover firmware sources, the shared renderer and stand-name generator,
      SDK/build settings, toolchain inputs and relevant workflow changes in
      path selection; prove unrelated Manager changes skip compilation.
- [ ] Keep required-check behavior usable when the expensive compile is skipped.
- [ ] Verify uploaded bundles remain available after container replacement and
      an empty-library Manager gives useful USB guidance.
- [ ] Update deployment, USB, firmware and agent instructions to stop claiming
      the Docker image supplies standard firmware.
- [ ] Run native and WebAssembly engine builds, Python lint and unit tests,
      frontend checks, the image build and affected browser controls.
- [ ] Exercise Room assignments and Timeline playback, and record verification
      results in the implementation PR. Do not claim real-device verification
      from simulated or browser tests.
