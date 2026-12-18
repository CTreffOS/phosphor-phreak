# 05: Provisioning a stand over USB

Spec: [venue mode, stage 1](../../venue-mode/spec.md) (Provisioning script; identity record; `/api/provision`; Testing seam 3).

**What to build:** the operator plugs a **stand** in and runs the provisioning script: it reads the MAC, registers it with the **Manager**, gets a **stand number** and per-stand key, and flashes the single firmware build plus an identity record without touching NVS.

**Blocked by:** 03 (Manager answers signed stand polls).

**Status:** ready-for-agent

- [ ] `POST /api/provision` {mac, number?, replace?} → {number, key}: known MAC keeps its number; new MAC gets the lowest free one; a requested number held by another MAC is refused unless replace; with replace the old MAC loses it (renumbered and flagged if it polls again). New stands appear as never seen
- [ ] Script rewritten: esptool read-mac → provision call (basicauth, JSON, `X-Manager: 1`) → one esptool run writing bootloader, partition table and app from the build's flasher args, erasing otadata, writing the identity record at 0x11000; NVS untouched → reset → "Stand N: check the strip, put the sticker on"
- [ ] Identity record: magic `PPID`, version, stand number, 32-byte key, CRC32
- [ ] Stops before flashing if the Manager can't be reached
- [ ] Options `--number`, `--replace`, `--loop` (password asked once), `--port`, `--manager` (default `https://manager.phosphor-phreak.de`); password from `MANAGER_PASSWORD` or one prompt, never written to disk
- [ ] Old credential/password setup scripts and `provision.h` removed (the firmware must still build: drop the include and network defaults it used, leaving the network for 14)
- [ ] Tests with esptool and the Manager faked; Manager endpoint tested through the test client
