# 04: An approved release reaches stands through the poll

Spec: [venue mode, stage 1](../../venue-mode/spec.md) (Manager server: storage, release approval, operator API).

**What to build:** the operator can edit the one **draft** through the JSON API and approve it as a **release**. Approval builds PP01 with `show.image()`, gives the next revision and a **start time**, and every polling **stand** whose stored revision differs receives the release inline.

**Blocked by:** 03 (Manager answers signed stand polls).

**Status:** ready-for-agent

- [ ] Draft get/put with a version number; a stale version gets 409
- [ ] Changes require JSON and `X-Manager: 1`; no CORS headers
- [ ] Review endpoint: each included **place** with its stand and the stand's state (seen within 30 s / not seen / unassigned); approval blocked only by an unassigned included place or a stand assigned twice
- [ ] Approval stores an immutable release (PP01, sha256, copy of places, assignments, **place names**); all releases kept
- [ ] Start time = first loop end of the playing release at least 30 s after approval, or approval + 30 s if nothing plays; a newer approval before a pending start time replaces it with a recomputed start time
- [ ] Revision counter kept above any revision a stand reports
- [ ] Poll response includes {revision, start_time, sha256, pp01 base64} only when the stand's stored revision differs; every stand gets it, even with no place in it
- [ ] Reset draft to the current release; release history endpoint
- [ ] Tests through the test client cover each rule
