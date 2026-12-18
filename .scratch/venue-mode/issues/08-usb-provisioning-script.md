# Per-stand USB provisioning script

Type: grilling
Status: resolved
Blocked by: 03, 05

## Question

How does the per-stand USB provisioning script work? It reads the stand's MAC over USB, registers it with the **Manager** (operator password) and gets back the **stand number** and the per-stand key (see [Stand ↔ Manager protocol](05-stand-manager-protocol.md) and [Manager server design](03-manager-server-design.md)), writes both to NVS, and flashes the single secret-free firmware build. Decide how it reads the MAC (esptool), how it writes NVS (generated NVS partition image vs. first-boot write over serial) without erasing a stand's stored release, the Manager registration endpoint it calls, how `--number N` re-provisions a stand that already has a sticker, and what replaces `provision.py`, `setup_credentials.py` and the fleet-wide `provision.h`.

## Answer

Decided in a grilling session on 18 Dec 2026.

### Where the identity lives

- A new **`identity` data partition, 4 KB at 0x11000**, in the unused gap between `otadata` (ends 0x11000) and `ota_0` (0x20000). It holds a raw record: magic `PPID`, version, provisioned **stand number**, the 32-byte per-stand key, CRC32. The firmware reads it with `esp_partition_read`.
- **NVS is never touched** by provisioning, so re-provisioning keeps the stored release, **test network** and brightness. `idf.py flash` during development leaves the identity partition alone.
- Number changes from the Manager are written to NVS and override the provisioned number (authority rules in [Manager server design](03-manager-server-design.md)). A stand without a valid identity record has no key and shows red (see [Stand states](06-stand-states.md)).
- Rejected: a generated NVS image (wipes the stored release and settings); a serial command in the firmware (more firmware code).

### The script: `firmware/provision.py` (rewritten)

1. Reads the MAC with `esptool read-mac`. On the ESP32-C3 that's the base MAC, the same Wi-Fi station MAC the firmware uses.
2. Calls **`POST /api/provision`** `{mac, number?}` on the Manager (operator basicauth, `application/json` + `X-Manager: 1`). Reply: `{number, key}`, with the key = `HMAC-SHA256(fleet key, MAC)`. A known MAC keeps its number; a new MAC gets the lowest free one. The stand appears in the Manager as never seen. **If the Manager can't be reached, the script stops before flashing.**
3. Flashes in **one esptool run**: bootloader, partition table and app from `firmware/build/flasher_args.json` (one build fits every stand); erase `otadata` (boot `ota_0`); write the identity record.
4. Resets the stand, which shows its number with the fill-in display, and prints "**Stand 7**: check the strip, put the sticker on".

Options:

- `--number N`: proceeds if N is free or already this MAC's. If N belongs to another MAC it **refuses** ("Stand 7 belongs to MAC …; add `--replace` to move it"). With **`--replace`** the number moves to the new MAC (for example a new board in a stickered housing). The old MAC loses it and is renumbered and flagged if it ever polls again.
- `--loop`: after one stand, wait for the next USB device and carry on, asking for the password only once.
- `--port`: needed only when more than one device is attached.
- `--manager URL`: default `https://manager.phosphor-phreak.de`.
- The password comes from `MANAGER_PASSWORD`, or is asked for once. It's never written to disk.

### The fleet key

- Generated **once on the VPS** before the first stand is provisioned: `openssl rand -hex 32` into the 0600 file mounted as the Docker secret. It never leaves the VPS except in backups.
- The README's manual backup copies the **fleet key file together with** the `sqlite3 .backup` to the operator's laptop. Losing it means re-provisioning every stand over USB.

### Removed

- `firmware/setup_credentials.py`, `firmware/setup_password.py`, `firmware/main/provision.h`.
- The `#include "provision.h"` and the `AP_SSID`/`AP_PASS`/`CHANNEL` network defaults in `node.c`. The 40C3 settings become plain constants in the firmware (they're public).
- `fleet.key` on the laptop.
- **Kept:** `secrets.example.yaml`, unchanged. The ESPHome reference (`aufsteller.yaml`) still reads `wifi_ssid`/`wifi_password` from it; only provisioning stops using it.
