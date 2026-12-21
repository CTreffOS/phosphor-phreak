# Phosphor Phreak

- Keep playback autonomous. Stands poll the Manager for time and releases
  and continue playing when disconnected. A stand joining, leaving, or moving
  must not restart playback on the others.
- A place is a position in the show; a stand is hardware identified by its MAC.
  Keep assignments editable and use friendly names for display.
- Use `firmware/engine.rs` for effect rendering in both the Manager preview and
  ESP32-C3 firmware. When changing a cue, check encoding in `manager/show.py`
  and decoding in the engine together, and the offline animation's encoding
  in `build_offline` (`firmware/main/stand.c`). RGBW's fourth byte drives a separate
  white LED; preserve it when changing RGB.
- Keep Manager assets self-hosted and UI text in English. Follow the
  [40C3 style guide](https://events.ccc.de/congress/2026/infos/styleguide/)
  using the bundled fonts and the palette in `manager/frontend/src/manager.css`.

## Git workflow

- Make changes on a descriptive branch and submit a GitHub pull request targeting
  `main`. Create the branch before editing; keep each PR focused on one task.
- Include verification results in the PR. Leave merging to the user unless
  explicitly asked to merge. Never commit or push directly to `main`.
- For agent-assisted commits, use an `Assisted-by: <model>` trailer naming the
  model used, not a `Co-authored-by` trailer.

## Verification

From the repository root, rebuild the preview engines and run the Python checks
with uv:

```sh
sh firmware/build-engine.sh
sh manager/build-wasm.sh
uv run --locked ruff check
uv run --locked ty check manager
uv run --locked python -m unittest discover -s tests
```

Run the Manager from the repository root with one worker:
`uv run --locked uvicorn --factory manager.app:create_app --workers 1`,
with `MANAGER_DATABASE` and `MANAGER_FLEET_KEY` (a hex key file) set. Its
Timeline preview needs `sh manager/build-wasm.sh` (the engine as WebAssembly,
kept out of Git; the Docker image builds its own). Its **USB setup** panel
needs the self-hosted `manager/static/usb/esptool.js` and an imported signed
firmware bundle (see [local setup](docs/entwicklung.md#manager-lokal-starten)).
The VPS pulls the Manager image from GHCR. The image includes the flashing
library and verifier. Preserve the `manager-data` volume across replacements
to retain imported bundles.
When adding firmware build inputs outside `firmware/`, update the
[PR check](docs/firmware.md#firmware-im-pull-request-prüfen) and `tests/test_ci.py`.

The stand's decisions live in `firmware/main/stand.c` with no ESP-IDF calls;
`tests/test_stand.py` (the clock), `tests/test_stand_playback.py`
(releases, start times, boot) and `tests/test_stand_display.py` (offline
animation, status pixel, stand number, Identify) and `tests/test_stand_poll.py`
(poll bodies and replies against the Manager, backoff) and
`tests/test_stand_hotspot.py` (the BOOT gesture, the strip and channel of the
setup hotspot) compile it with the native engine (`tests/stand_harness.py`)
and drive it through `stand.h`. `node.c` is only the ESP-IDF shell.

For Manager changes, exercise affected controls in the browser. Check Room
assignments and Timeline playback after show changes. The browser tests in
`tests/browser_*.py` run a temporary Manager with synthetic stands (see
[browser tests](docs/entwicklung.md#browser-tests)).
`manager/stand_name.py` must also run standalone to generate the firmware's
word tables without installing Manager dependencies.

For hardware work, follow the show-firmware sections of [README.md](README.md).
Keep show releases independent of firmware updates, and verify a firmware
image on one playing stand before fleet rollout. Keep fleet keys, Wi-Fi
credentials, and provisioned firmware binaries out of Git.

## Agent skills

### Issue tracker

Issues are local markdown files under `.scratch/<feature>/`. See `docs/agents/issue-tracker.md`.

### Triage labels

Default vocabulary (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`), recorded as a `Status:` line in each issue file. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: root `GLOSSARY.md` plus `docs/adr/`. See `docs/agents/domain.md`.
