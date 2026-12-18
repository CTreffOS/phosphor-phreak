# Per-stand USB provisioning script

Type: grilling
Status: open
Blocked by: 03, 05

## Question

How does the per-stand USB provisioning script work? It reads the stand's MAC over USB, registers it with the **Manager** (operator password) and gets back the **stand number** and the per-stand key (see [Stand ↔ Manager protocol](05-stand-manager-protocol.md) and [Manager server design](03-manager-server-design.md)), writes both to NVS, and flashes the single secret-free firmware build. Decide how it reads the MAC (esptool), how it writes NVS (generated NVS partition image vs. first-boot write over serial) without erasing a stand's stored release, the Manager registration endpoint it calls, how `--number N` re-provisions a stand that already has a sticker, and what replaces `provision.py`, `setup_credentials.py` and the fleet-wide `provision.h`.
