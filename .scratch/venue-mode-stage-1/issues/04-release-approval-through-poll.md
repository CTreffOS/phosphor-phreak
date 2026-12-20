# 04: An approved release reaches stands through the poll

Spec: [venue mode, stage 1](../../venue-mode/spec.md) (Manager server: storage, release approval, operator API).

**What to build:** the operator can edit the one **draft** through the JSON API and approve it as a **release**. Approval builds PP01 with `show.image()`, gives the next revision and a **start time**, and every polling **stand** whose stored revision differs receives the release inline.

**Blocked by:** 03 (Manager answers signed stand polls).

**Status:** resolved

- [x] Draft get/put with a version number; a stale version gets 409
- [x] Changes require JSON and `X-Manager: 1`; no CORS headers
- [x] Review endpoint: each included **place** with its stand and the stand's state (seen within 30 s / not seen / unassigned); approval blocked only by an unassigned included place or a stand assigned twice
- [x] Approval stores an immutable release (PP01, sha256, copy of places, assignments, **place names**); all releases kept
- [x] Start time = first loop end of the playing release at least 30 s after approval, or approval + 30 s if nothing plays; a newer approval before a pending start time replaces it with a recomputed start time
- [x] Revision counter kept above any revision a stand reports
- [x] Poll response includes {revision, start_time, sha256, pp01 base64} only when the stand's stored revision differs; every stand gets it, even with no place in it
- [x] Reset draft to the current release; release history endpoint
- [x] Tests through the test client cover each rule

## Comments

**2026-12-19, implementation notes.**

- **Code:** `manager/shows.py` holds the draft, review, approval, start time and history. `manager/app.py` routes them. `create_app` takes a `clock` (Unix µs) so tests can move time. Tests are in `tests/test_manager_releases.py`.
- **API:**

  | Method and path | Body | Answers |
  |---|---|---|
  | `GET /api/draft` | | `{version, places, cues}` |
  | `PUT /api/draft` | `{version, places, cues}` | 409 with the current draft when the version is stale; 400 for an invalid draft |
  | `POST /api/draft/reset` | `{}` | the new draft; 409 when there is no release yet |
  | `GET /api/release/review` | | `{version, places: [{number, name, stand, state}], problems, approvable}` |
  | `POST /api/release/approve` | `{version}` | `{revision, approved, start_time, sha256}`; 409 when the draft changed since that version; 422 with `problems` |
  | `GET /api/releases` | | newest first; each with places (including MACs), cues, sha256, start time and `replaced` |

  Every change (PUT/POST under `/api/`) needs `X-Manager: 1` (else 403) and `Content-Type: application/json` (else 415). No CORS headers are sent.
- **Draft shape:**
  - The assignment lives on the place: `{number, x, y, active, name, stand}`, with `stand` a **stand number** or `null`.
  - Place numbers run 1..n and coordinates are 0–1, both checked with `plan.decode`. A place name is printable and at most 40 characters.
  - Cues are checked with `show.preview_image`.
  - A draft may have duplicate assignments. They block approval only.
- **Review:**
  - The states are `seen` (polled within 30 s), `not seen` and `unassigned`.
  - A stand number that no stand holds counts as `unassigned` ("Place N has no stand: Stand M is not known."), because PP01 needs the stand's MAC.
  - Engine errors, such as no included place, also come back as 422 problems.
- **Releases:**
  - Each release stores revision, approval time, start time, PP01, sha256, places (including the MACs resolved at approval) and cues. Cues are stored too, so reset can bring them back.
  - A release is **replaced** when a newer one was approved before its start time. This is derived, never stored, so rows stay immutable.
  - The "playing" release is the newest one that has started and wasn't replaced. Start times are counted from its loop, never from a pending release. The loop length comes from `show.loop_ms`, next to the encoder in `editor/show.py`. It reads PP01 the way `engine.rs` adds up its cues.
  - The **current release** (the one sent to stands and used by reset) is the newest one, even before it starts.
- **Revision counter:** each poll raises it to the stand's `stored_revision` or `playing` when either is higher. Values outside 1..2⁶²−1 are ignored.

**2026-12-19, after review.**

- **Fixed:**
  - The review now reports "Include at least one place." and no longer shows a draft with no included place as approvable.
  - A version or revision outside 0..2⁶²−1 (`manager/checks.py`) no longer causes a 500. It is refused in a draft or an approval, and not saved from a poll.
  - The loop-length decoder moved from the Manager to `show.loop_ms` in `editor/show.py`.
  - Renamed `now_us_` → `manager_now` and `change` → `operator_change`.
- **For later tickets:**
  - **Ticket 10:** `GET /api/releases` doesn't give the Manager's time or which release is playing. The Release tab's countdown and "playing" need both (probably a `now` and a `playing` revision), and it shouldn't use the browser's clock.
  - **Ticket 05:** draft assignments are by **stand number**, and approval resolves them to MACs. So after `--replace` the new board takes over the old one's places in the next release. Approval doesn't re-check the number→MAC mapping between review and approval.
  - **Glossary:** consider adding "current release" (the newest one, which every stand should hold) and "replaced" (a newer one was approved before its start time).
- **Left as is:**
  - `shows.approve` returns HTTP status codes.
  - The stands table is read separately in review and in approval.
  - The module name `manager/shows.py`; the obvious alternative, `releases.py`, clashes with `editor/releases.py` on the same path.
