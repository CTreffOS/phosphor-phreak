# 03: Manager answers signed stand polls

Spec: [venue mode, stage 1](../../venue-mode/spec.md) (Stand ↔ Manager protocol; Manager server; Testing seam 1). ADR 0002.

**What to build:** the **Manager** exists as a Starlette app on SQLite and answers `POST /stand/v1/poll`. A **stand** signed with its per-stand key (HMAC of the fleet key and its MAC) gets Manager time (t2, t3), its **stand number** and an Identify counter back. Bad signatures and replayed counters are refused. Unknown stands get numbers by the authority rules and are flagged "renumbered" when needed. Each stand's status is stored.

**Blocked by:** 01 (Toolchains and a green baseline).

**Status:** resolved

- [x] New Manager package importing `show`, `plan` and `stand_name` from the editor in place; one worker; SQLite in WAL mode at a configurable path; fleet key read from a configurable secret file
- [x] Poll signature checked over the raw body; bad signature and a counter already seen for that boot ID are refused with a status the stand can read as "refused"; a new boot ID starts a new counter
- [x] Stand-number rules: known MAC → Manager's number; unknown MAC with a free number → adopted; unknown MAC with a taken number or none → lowest free number, flagged renumbered
- [x] Response carries t2/t3 (Unix µs), the stand number and the Identify counter; unknown fields ignored both ways
- [x] Last seen, firmware, boot ID, stored and playing revision saved; the full latest poll kept in memory
- [x] Tests through Starlette's test client cover all of the above

## Comments

**2026-12-19, implementation notes.**

- **Package:** `manager/app.py`, built by `create_app(database, fleet_key_file)`. Either path can come from `MANAGER_DATABASE` (default `/data/manager.sqlite3`) or `MANAGER_FLEET_KEY` (default `/run/secrets/fleet_key`). The fleet key file holds 32 bytes as hex, as `openssl rand -hex 32` writes them. Run it with `PYTHONPATH=editor uvicorn --factory manager.app:create_app --workers 1`. It imports `show` in place, which brings `plan` with it. `stand_name` comes with the stand list (ticket 07) and `show.image()` with approval (ticket 04). I didn't add imports that nothing uses yet.
- **Protocol details fixed here, for the firmware (ticket 15) and provisioning (ticket 05):**
  - The MAC is 12 lowercase hex digits with no separators (`show.MAC`). The per-stand key is `HMAC-SHA256(fleet key, the MAC's 12 ASCII characters)`.
  - `boot_id` is a string and `counter` an integer.
  - A poll is refused when its counter is at or below the highest counter seen for that MAC and boot ID. Every boot ID is remembered, so an earlier boot's polls can't be replayed after a reboot. The memory is cleared when the Manager restarts.
  - Status fields: `firmware` and `build` are strings. `stored_revision` and `playing` are integers, or `null` when the stand has no release or plays the offline animation.
  - Responses: **403** `{"error": "refused"}` for a missing or bad signature or a replayed counter. **400** for a body that isn't a JSON object with a valid MAC, boot ID and counter. Neither changes any stored state.
- **Storage:** a `stands` table with the MAC, number (unique), renumbered flag, Identify counter, last seen (Unix µs), firmware, build, boot ID, and stored and playing revision. The latest full poll per MAC is in `app.state.polls`. Draft and release tables come with ticket 04.
- **Numbers:** a known MAC with a number keeps it. A known MAC without a number (left that way by ticket 05's `replace`) follows the rules for an unknown MAC, so the flag gets set. The renumbered flag is never cleared here.
- **Verification:** the Manager tests need Starlette, so `AGENTS.md` now runs the suite with `.venv/bin/python`.
