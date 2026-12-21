# 03: Lightweight Manager images with focused firmware PR checks

Status: resolved

**Spec:** [Firmware bundles independent of Manager image builds](../spec.md)

**What to build:** A Manager-only change builds its Docker image without ESP-IDF
or firmware compilation. Firmware-related PRs still compile real ESP32 firmware
in a separate, secret-free check, and browser USB operations continue using
persisted uploaded bundles.

**Blocked by:**
- 01: Signed firmware bundles end to end.
- 02: Publish and deliver firmware bundles from protected tags.

- [x] Remove the ESP-IDF firmware build/export stage and firmware-version
      coupling from Manager image builds and associated build arguments.
- [x] Remove runner disk-reclamation steps needed only by that stage from
      Manager-image jobs; keep any required resource handling scoped to the
      separate firmware job.
- [x] Keep WebAssembly compilation for Timeline previews, frontend checks,
      bundled fonts and the self-hosted browser flashing library.
- [ ] Build and start the Manager image without local firmware build outputs
      or a pre-existing uploaded bundle.
- [x] Add a separate secret-free ESP-IDF PR compile check covering actual ESP32
      shell code, selected only when firmware or effective build dependencies
      change. It must not sign, publish or deliver anything.
- [x] Cover firmware sources, the shared renderer and stand-name generator,
      SDK/build settings, toolchain inputs and relevant workflow changes in
      path selection; prove unrelated Manager changes skip compilation.
- [x] Keep required-check behavior usable when the expensive compile is skipped.
- [ ] Verify uploaded bundles remain available after container replacement and
      an empty-library Manager gives useful USB guidance.
- [x] Update deployment, USB, firmware and agent instructions to stop claiming
      the Docker image supplies standard firmware.
- [ ] Run native and WebAssembly engine builds, Python lint and unit tests,
      frontend checks, the image build and affected browser controls.
- [ ] Exercise Room assignments and Timeline playback, and record verification
      results in the implementation PR. Do not claim real-device verification
      from simulated or browser tests.

## Answer

Implemented on `feature/firmware-bundles-03-lightweight-image` from integration
`773c9be`. The Manager builds its browser assets and includes the Python verifier.
`firmware-check` compares the PR merge to its first parent and skips just the
ESP-IDF step for unrelated changes. The PR and release share the unsigned build
script. Select `firmware-check` in branch protection; no repository settings
were changed.

Verification for the integration PR:

- Red → green: obsolete image stage/version outputs, missing firmware check,
  missing `justfile` selection and unloaded PR image. Workflow tests execute
  the filter against real Git history, including a missing base and unrelated
  Manager changes. Actionlint and shell syntax checks passed.
- ESP-IDF 5.5.6 and Rust 1.100.1 compiled the ESP32-C3 update configuration
  locally with version `0.0.0`, including `node.c`, `libshow.a` and generated
  `stand_words.h`. The unsigned application was 1 MiB (47% slot space free).
- Native and WASM builds, locked Ruff, 518 Python tests with local Traefik,
  frontend design lint, lint, typecheck, six tests and Vite build passed.
  Three synthetic Chromium checks passed, including empty-library guidance,
  matching bundle files, Room assignment and Timeline playback.
- Docker CLI/daemon unavailable. `manager-image-check` now builds, loads and
  starts the PR image with a fresh volume, checks assets, imports a disposable
  test-key bundle and compares all four files after container replacement.
  Its HTTP assertions passed locally with two successive Uvicorn processes
  sharing one database. Actual Docker build/start/replacement, containerized
  toolchain setup and hosted Actions execution remain unverified.
- Unchecked items above require Docker or posting the integration PR. No
  push, tag, publication, external delivery, deployment or PR was authorized.
  Real USB setup/upgrade, playback and one-stand network acceptance remain open.
