# 03: Manager answers signed stand polls

Spec: [venue mode, stage 1](../../venue-mode/spec.md) (Stand ↔ Manager protocol; Manager server; Testing seam 1). ADR 0002.

**What to build:** the **Manager** exists as a Starlette app on SQLite and answers `POST /stand/v1/poll`. A **stand** signed with its per-stand key (HMAC of the fleet key and its MAC) gets Manager time (t2, t3), its **stand number** and an Identify counter back. Bad signatures and replayed counters are refused. Unknown stands get numbers by the authority rules and are flagged "renumbered" when needed. Each stand's status is stored.

**Blocked by:** 01 (Toolchains and a green baseline).

**Status:** ready-for-agent

- [ ] New Manager package importing `show`, `plan` and `stand_name` from the editor in place; one worker; SQLite in WAL mode at a configurable path; fleet key read from a configurable secret file
- [ ] Poll signature checked over the raw body; bad signature and a counter already seen for that boot ID are refused with a status the stand can read as "refused"; a new boot ID starts a new counter
- [ ] Stand-number rules: known MAC → Manager's number; unknown MAC with a free number → adopted; unknown MAC with a taken number or none → lowest free number, flagged renumbered
- [ ] Response carries t2/t3 (Unix µs), the stand number and the Identify counter; unknown fields ignored both ways
- [ ] Last seen, firmware, boot ID, stored and playing revision saved; the full latest poll kept in memory
- [ ] Tests through Starlette's test client cover all of the above
