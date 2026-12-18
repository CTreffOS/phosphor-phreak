# Manager server design

Type: grilling
Status: resolved

## Question

How is the **Manager** built and deployed? Decide the server language and stack (Python, so `editor/show.py`, `releases.py`, `plan.py` and `stand_name.py` can be reused, or something else), storage (e.g. SQLite on a Docker volume) for **drafts**, **releases**, **stand** assignments and status, the container layout and Traefik labels on the existing `proxy-net` network for `manager.phosphor-phreak.de`, and how the single operator password is configured and checked. Also decide where the fleet key lives on the server.

## Answer

Decided in a grilling session on 18 Dec 2026.

### Stack and code

- Python 3.12 with Starlette + uvicorn, **one worker** (in-memory state such as the latest poll per **stand** needs no cross-process locking).
- New `manager/` folder. It imports `show.py` (`image()` builds the release image), `plan.py` and `stand_name.py` from `editor/` in place (PYTHONPATH) until the GTK app is retired.
- `releases.py` and `fleet.py` are **not** reused: they're built around pushing to stands over the maintenance WLAN.
- The server never renders: the preview is `engine.rs` compiled to WebAssembly in the browser, so the container needs no Rust.
- Rejected: Rust/axum, because the image encoder would have to be rewritten with a risk of byte mismatch against `show.py` 8 days before the event; Flask, because a sync framework ties up a thread per stand if the protocol picks long polling; FastAPI, because we don't need pydantic.

### Storage

- One SQLite file, WAL mode, on a named Docker volume.
- Exactly **one draft** (one show, one fleet, one operator).
- **Releases** are immutable and **all kept**, unlike `releases.py`, which trims to the last two. Stage 2's Restore previous builds on this.
- Place ↔ stand assignments and **place names** live in the draft. Each release keeps its own copy. Reassigning only reaches stands when a release is approved.
- The stand record holds identity (MAC, **stand number**) and live status: last seen, firmware version, boot ID, release playing, signal.

### Deploy

- `manager/Dockerfile` and `compose.yaml` in the repo, built on the VPS (`git pull && docker compose up -d --build`), with no registry or CI. `restart: unless-stopped`.
- The container joins the external `proxy-net` network and exposes no host ports. Traefik labels: `Host(\`manager.phosphor-phreak.de\`)`; the TLS entrypoint and cert resolver names are copied from a working neighbour service.
- The Let's Encrypt certificate uses an **RSA key**, so its chain ends at **ISRG Root X1**, the same root the firmware pins for RADIUS. That keeps a single embedded CA possible for [Stand ↔ Manager protocol](05-stand-manager-protocol.md). Check the resolver's key type when deploying.

### Operator password

- Traefik `basicauth` middleware (bcrypt htpasswd, kept outside Git) on every path **except the stand path prefix**, which gets its own router without basicauth. Stands authenticate on their own; how is decided in the protocol ticket.
- The password is long and random (≥ 20 characters). There's no auth code in the Manager for stage 1.

### Fleet key

- A **fresh fleet key** for venue mode, generated at provisioning. Every stand is USB-provisioned anyway (see below), so rotating costs nothing, and the key on the internet-facing VPS is not the one in old hotspot passwords.
- On the VPS: a file with mode 0600 outside the repo, mounted read-only as a Docker secret at `/run/secrets/fleet_key`. Not in an environment variable or the database.

### Backup

- Manual `sqlite3 .backup` to the operator's laptop before and during the event, as one line in the README. No scheduled job.
- Losing the Manager doesn't stop the show: stands keep playing their stored release. Stand numbers survive it too (rule 2 below).

### Stand numbers

- Each stand gets a **stand number** (see `GLOSSARY.md`). It replaces the colour-word names ("Ruby Comet") everywhere in the Manager; the MAC appears only in a stand's details.
- **Provisioning is per stand over USB.** One script reads the stand's MAC, registers it with the Manager over the internet (operator password), gets the stand number, and flashes the firmware plus the number into NVS. The operator puts a matching sticker on the stand. `--number N` re-provisions a stand that already has a sticker.
- Stage-1 firmware only knows the 40C3 network, so the laptop, not the stand, talks to the Manager before the event.
- **The Manager is the authority**; the stand's NVS copy is a backup. A poll reports the stored number, and the response carries the Manager's number:
  1. Known MAC (in the database or a restored backup): the Manager's number wins, and the stand updates its copy.
  2. Unknown MAC reporting a free number: the Manager adopts it.
  3. Unknown MAC reporting a taken number, or none: the Manager gives the lowest free number and marks the stand **"renumbered"** so the sticker gets fixed.
- A stand that has never reached the Manager and wasn't provisioned through it shows no number at boot.

### Place names

- Each **place** has an optional free-text **place name** (the group that sits there; a group only ever has one place). It lives in the draft and each release's copy, **on the Manager only**: `show.image()` never encodes it.

### Follow-ups recorded on other tickets

- [Offline animation look](04-offline-animation-look.md): design the boot-up binary stand-number display.
- [Stand ↔ Manager protocol](05-stand-manager-protocol.md): the stand number is in the poll and its response.
- [Stand states](06-stand-states.md): the stand shows its stand number at boot.
