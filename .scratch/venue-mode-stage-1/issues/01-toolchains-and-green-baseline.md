# 01: Toolchains and a green baseline

Spec: [venue mode, stage 1](../../venue-mode/spec.md)

**What to build:** a workspace where every later ticket can build and test its work: the native preview engine builds, the existing test suite passes, the Manager's Python dependencies are installed and pinned, `rustc` can target WebAssembly, and ESP-IDF 5.5.6 can build the firmware.

**Blocked by:** None (can start immediately).

**Status:** resolved

- [x] `rustc` installed (stable), with the `wasm32-unknown-unknown` target
- [x] The native engine builds and the full existing test suite passes
- [x] Starlette, uvicorn, httpx (for the test client) and esptool pinned in the Python requirements and installed
- [x] ESP-IDF 5.5.6 installed for the ESP32-C3, and the current firmware builds with `idf.py build`
- [x] A short note in the ticket's Comments records how each tool was installed and how to activate ESP-IDF in a fresh shell, so later tickets can repeat it
- [ ] (N/A) If ESP-IDF can't be installed here, record why in Comments and continue: later firmware tickets then stop at host tests (they say so). Not needed: ESP-IDF works here.

## Comments

**2026-12-19, setup notes for later tickets.** Every item above was checked in this workspace.

- **Rust:** rustup, stable (1.100.1), minimal profile, with the
  `wasm32-unknown-unknown` and `riscv32imc-unknown-none-elf` targets (the second
  one is for the firmware's `libshow.a`):
  `curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal --target wasm32-unknown-unknown --target riscv32imc-unknown-none-elf`.
  Activate with `. ~/.cargo/env` (already in `~/.zshenv`; agent shells may still
  need it). Wasm check: `rustc --edition=2021 --crate-type=cdylib --target=wasm32-unknown-unknown -C opt-level=s -C panic=abort -C strip=symbols firmware/engine.rs -o /tmp/engine.wasm`
  (keep the output out of the repo; `engine.wasm` is not gitignored)
  exports `pp_color` and `pp_length`.
- **Python:** `/usr/bin/python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`
  (Python 3.14 here; the container uses 3.12, and every pin declares support for 3.12, but they were only installed and tested on 3.14). Pinned: starlette 1.11.1,
  uvicorn 0.58.0, httpx 0.29.0, esptool 5.6.0, which is the version esphome
  2026.11.0 pins. `pip check` is clean. Starlette 1.11 shows a
  `StarletteDeprecationWarning` that recommends `httpx2` over `httpx` for
  `TestClient`. It still works.
- **Tests:** `sh editor/build-engine.sh && .venv/bin/python -m unittest discover -s tests`
  ran 21 tests, all OK. Run Manager tests with `.venv/bin/python`. After the
  ESP-IDF export, a bare `python3` is the IDF venv, which has no Starlette.
  Don't activate `.venv` in the same shell as ESP-IDF, because `idf.py` would
  then run under the wrong Python.
- **ESP-IDF:** v5.5.6 was already installed at `/opt/esp/idf` (tools in
  `/opt/esp/tools`, Python env in `/opt/esp/python_env`). In a fresh shell:
  `. /opt/esp/idf/export.sh` (interactive zsh does this from `~/.zshrc`), then
  `. ~/.cargo/env`.
- **Firmware build:** `firmware/main/provision.h` is gitignored and must exist.
  For a build check, generate it from throwaway values outside the repo:
  `mkdir -p /tmp/x`, write `wifi_ssid`/`wifi_password` to `/tmp/x/secrets.yaml`, then run
  `.venv/bin/python firmware/provision.py --channel 6 --secrets /tmp/x/secrets.yaml --key /tmp/x/fleet.key`.
  After that, `idf.py -C firmware set-target esp32c3 && idf.py -C firmware build`
  succeeds: `phosphor_phreak.bin` is 0xca440 bytes, with 58 % of the app
  partition free. Never commit `provision.h`, `fleet.key` or the build output.
