# Phosphor Phreak

- Keep playback autonomous. The Linux editor and maintenance WLAN are for setup,
  testing, and releases. A stand joining, leaving, or moving must not restart
  playback on the others.
- A place is a position in the show; a stand is hardware identified by its MAC.
  Keep assignments editable and use friendly names for display.
- Use `firmware/engine.rs` for effect rendering in both the editor and the
  ESP32-C3 firmware. When changing a cue, check encoding in `editor/show.py`
  and decoding in the engine together, and the offline animation's encoding
  in `build_offline` (`firmware/main/stand.c`). RGBW's fourth byte drives a separate
  white LED; preserve it when changing RGB.
- Keep the GTK editor usable offline, with English UI text. Follow the
  [40C3 style guide](https://events.ccc.de/congress/2026/infos/styleguide/)
  using the bundled fonts and the palette in `editor/studio.css`.

## Git workflow

- Make changes on a descriptive branch and submit a GitHub pull request targeting
  `main`. Create the branch before editing; keep each PR focused on one task.
- Include verification results in the PR. Leave merging to the user unless
  explicitly asked to merge. Never commit or push directly to `main`.
- For agent-assisted commits, use an `Assisted-by: <model>` trailer naming the
  model used, not a `Co-authored-by` trailer.

## Verification

From the repository root, rebuild the native preview engine and run the suite
with the project's virtual environment (`.venv`, from `requirements.txt`; the
Manager tests need Starlette and PyYAML):

```sh
sh editor/build-engine.sh
.venv/bin/python -m unittest discover -s tests
```

The Manager (`manager/`) runs with the editor modules on the path and one worker:
`PYTHONPATH=editor .venv/bin/uvicorn --factory manager.app:create_app --workers 1`,
with `MANAGER_DATABASE` and `MANAGER_FLEET_KEY` (a hex key file) set. Its
Timeline preview needs `sh manager/build-wasm.sh` (the engine as WebAssembly,
kept out of Git; the Docker image builds its own). Its **USB setup** panel
needs `manager/static/usb/` (the standard firmware exported by
`firmware/web_bundle.py`, plus esptool-js), which only the Docker image
builds; without it the panel says the files are unavailable. The VPS pulls
that image from GHCR (built by GitHub Actions) instead of building it.

The stand's decisions live in `firmware/main/stand.c` with no ESP-IDF calls;
`tests/test_stand.py` (the clock), `tests/test_stand_playback.py`
(releases, start times, boot) and `tests/test_stand_display.py` (offline
animation, status pixel, stand number, Identify) and `tests/test_stand_poll.py`
(poll bodies and replies against the Manager, backoff) and
`tests/test_stand_hotspot.py` (the BOOT gesture, the strip and channel of the
setup hotspot) compile it with the native engine (`tests/stand_harness.py`)
and drive it through `stand.h`. `node.c` is only the ESP-IDF shell.

For editor changes, exercise the affected controls in the GTK app.
**Fleet → Simulate 3 stands** tests assignment and show release without hardware.

For hardware work, follow the show-firmware sections of [README.md](README.md).
The ESPHome configuration is a separate hardware reference. Keep show releases
independent of firmware updates, and verify a firmware image on one playing
stand before fleet rollout. Keep fleet keys, Wi-Fi credentials, and provisioned
firmware binaries out of Git.

## Agent skills

### Issue tracker

Issues are local markdown files under `.scratch/<feature>/`. See `docs/agents/issue-tracker.md`.

### Triage labels

Default vocabulary (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`), recorded as a `Status:` line in each issue file. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: root `GLOSSARY.md` plus `docs/adr/`. See `docs/agents/domain.md`.
