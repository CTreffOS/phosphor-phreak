# 05: Provisioning a stand over USB

Spec: [venue mode, stage 1](../../venue-mode/spec.md) (Provisioning script; identity record; `/api/provision`; Testing seam 3).

**What to build:** the operator plugs a **stand** in and runs the provisioning script: it reads the MAC, registers it with the **Manager**, gets a **stand number** and per-stand key, and flashes the single firmware build plus an identity record without touching NVS.

**Blocked by:** 03 (Manager answers signed stand polls).

**Status:** resolved

- [x] `POST /api/provision` {mac, number?, replace?} → {number, key}: known MAC keeps its number; new MAC gets the lowest free one; a requested number held by another MAC is refused unless replace; with replace the old MAC loses it (renumbered and flagged if it polls again). New stands appear as never seen
- [x] Script rewritten: esptool read-mac → provision call (basicauth, JSON, `X-Manager: 1`) → one esptool run writing bootloader, partition table and app from the build's flasher args, erasing otadata, writing the identity record at 0x11000; NVS untouched → reset → "Stand N: check the strip, put the sticker on"
- [x] Identity record: magic `PPID`, version, stand number, 32-byte key, CRC32
- [x] Stops before flashing if the Manager can't be reached
- [x] Options `--number`, `--replace`, `--loop` (password asked once), `--port`, `--manager` (default `https://manager.phosphor-phreak.de`); password from `MANAGER_PASSWORD` or one prompt, never written to disk
- [x] Old credential/password setup scripts and `provision.h` removed (the firmware must still build: drop the include and network defaults it used, leaving the network for 14)
- [x] Tests with esptool and the Manager faked; Manager endpoint tested through the test client

## Comments

**2026-12-19, implementation notes.**

- **Manager:** `POST /api/provision` lives in `manager/stands.py`, which now holds the stand-number code moved out of `app.py`.
  - It answers `{number, key}`, with the key as hex.
  - It refuses with 409 when a requested number is held (unless `replace`) or all 63 are taken, and with 400 for a bad MAC, a number outside 1–63 or a non-boolean `replace`.
  - Provisioning clears the renumbered flag, because the stand will show the number it just got.
  - With `replace`, the old MAC's number becomes NULL. Ticket 03's poll rules then give it the lowest free number and the flag.
  - Tests are in `tests/test_manager_provision.py`.
- **Script:** `firmware/provision.py` reads `build/flasher_args.json`, which `idf.py build` writes. It then runs:
  1. `esptool --chip esp32c3 [--port P] --before default-reset --after no-reset read-mac`, preferring the `BASE MAC` line.
  2. `POST /api/provision` with basicauth user **`operator`** (ticket 06's htpasswd must use that user), JSON and `X-Manager: 1`.
  3. One `write-flash` run with the build's files, including `ota_data_initial.bin` at 0xf000, which erases otadata. It also writes the identity record at 0x11000 and ends with `--after hard-reset`.

  The script refuses to run if any file would overlap NVS (0x9000–0xF000) or the identity record. I checked that the real esptool 5.6 parses both commands. Tests are in `tests/test_provision.py`; they fake esptool and run a local HTTP server as the Manager.
- **Identity record:** 4096 bytes: `PPID`, version `1` (u8), stand number (u8), 32-byte key, then CRC32 (little-endian, `zlib.crc32` of the first 38 bytes), then 0xFF. For ticket 14: the partition table doesn't have the `identity` entry yet. The script writes into the unused gap at 0x11000 now.
- **The per-stand key** briefly sits in a 0600 temporary file for esptool, and the file is deleted after flashing. The password never touches the disk; a test checks the working directory, HOME and TMPDIR.
- **`--loop`** waits for Enter between stands, and Ctrl+C stops it. It can't be combined with `--number`, and `--replace` needs `--number`.
- **Removed:** `setup_credentials.py`, `setup_password.py` and the old `provision.py`. `enroll.py` (retired in a later ticket) keeps its own copies of the two helpers it used.
- **Firmware:** without `provision.h` there is no built-in network, and scanning waits for a network stored through the setup page. Until tickets 14 and 16 remove them, the HTTP endpoints, the signed UDP status and the old setup hotspot use a random key per boot, so nothing can authenticate to them. It builds with `idf.py -C firmware build` with the local `provision.h` moved aside and no warnings. The `.gitignore` entry stays because existing checkouts may still have the file with Wi-Fi credentials.
- **README:** the USB setup section describes the new script, and the hotspot-password helper is gone.
