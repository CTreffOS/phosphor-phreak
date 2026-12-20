# Retiring the GTK app, enroll.py and hotspot enrollment

Type: grilling
Status: resolved

## Question

The GTK app was never in use (see [Manager web app design](07-manager-web-app-design.md)), so what goes, and what do README and `AGENTS.md` say afterwards? Decide which of `editor/` goes (`editor.py`, `workbench.py`, `fleet.py`, `releases.py`, `simulation.py`, the Flatpak/bundle files) and which modules stay because the **Manager** imports them (`show.py`, `plan.py`, `stand_name.py`; see [Manager server design](03-manager-server-design.md)), and whether those move into `manager/`. Also `firmware/enroll.py`, hotspot enrollment in `wifi_setup.c` beyond the **test network** page, `rollout.sh`, `flotte.example.txt`, and the tests that cover removed code. Then how the README (German today) and the `AGENTS.md` verification steps describe the new flow: deploy the Manager, provision stands, test on the travel router, check on site.

## Answer

### Timing and evidence

Retire the old tools in a separate cleanup change after the operator signs off on Stage 2 hardware tests. Record the build and results in the cleanup implementation ticket. On the travel-router test network demonstrate a device test returning to live playback, restore with current assignments, brightness surviving reboot, and both successful signed firmware rollout and automatic rollback. Venue checks remain separate. This decision does not constitute hardware sign-off.

### Remove and preserve

- Retire all of `editor/` after moving `show.py`, `plan.py`, `stand_name.py` and the bundled fonts with their licenses into `manager/`. Use package imports; remove the `PYTHONPATH=editor` requirement. Update the firmware CMake step generating `stand_words.h` from `stand_name.py`. Keep it usable without starting the Manager.
- Move `build-engine.sh` beside `firmware/engine.rs`, the shared renderer. Update native library and WebAssembly build paths, tests, font serving, Docker inputs and ignore rules. Preserve the 40C3 palette in Manager CSS. Remove GTK UI, artwork, desktop packaging, simulation and legacy fleet and release tooling. No GTK project migration.
- Remove `firmware/enroll.py` and enrollment-only helpers such as `setup_networks()`. Keep USB provisioning including `--wifi`, the BOOT test-network page and hotspot tests. Both remaining routes in `wifi_setup.c` serve current setup.
- Retire ESPHome fleet rollout (`rollout.sh`, `flotte.example.txt` and their instructions). Keep `aufsteller.yaml` and `secrets.example.yaml` as a separate hardware reference. Document ESPHome as optional there and remove it from default requirements after checking remaining consumers. Keep esptool for USB provisioning.

### Documentation and verification

- Rewrite the German README as one checklist using exact English Manager labels: deploy and back up the Manager, provision over USB, test on the travel router, check one stand on site, then operate the show. Link existing deployment details. Cover recovery and signed firmware rollout separately, including the initial USB update and signing key backup.
- Update English `AGENTS.md` to replace GTK simulation with the relocated native engine build, full Python suite, WebAssembly build and browser checks of affected Manager controls. Verify container and firmware builds for the move. Keep a separate three-stand hardware checklist for releases, timing and outages.
- Retire tests specific to removed UI, simulation, transport and enrollment. Migrate remaining playback geometry, RGBW, looping, image limits, naming and buffer-limit coverage before deleting mixed test files.
