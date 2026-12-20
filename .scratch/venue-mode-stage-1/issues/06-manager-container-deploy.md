# 06: Manager container and deploy

Spec: [venue mode, stage 1](../../venue-mode/spec.md) (Manager server: auth, deploy; Docs).

**What to build:** the operator can deploy the **Manager** on the VPS with `git pull && docker compose up -d --build`, behind the existing Traefik on `proxy-net`, with basicauth on everything except `/stand/`, and knows from the README how to generate the fleet key, back up, and check readiness.

**Blocked by:** 03 (Manager answers signed stand polls).

**Status:** ready-for-human

- [x] Dockerfile (Python stage; leave room for the wasm stage added in 09) and Compose file: `restart: unless-stopped`, external `proxy-net`, no host ports, named volume for SQLite, fleet key as a read-only Docker secret
- [x] Traefik labels for `Host(manager.phosphor-phreak.de)`: one router with basicauth (htpasswd outside Git), one for the `/stand/` prefix without it; placeholders and a note for copying the entrypoint and cert resolver names from a neighbour service; RSA key noted
- [x] README: generate the fleet key once (`openssl rand -hex 32`, mode 0600), deploy, the one-line backup of database plus fleet key, and the readiness checklist (A and AAAA records, RSA chain to ISRG Root X1, chrony, basicauth except `/stand/`, one backup run)
- [ ] If Docker is available, the image builds and the app answers a poll in the container; otherwise say so in Comments
- [ ] Human step (not for the agent): deploy on the VPS and run the readiness checklist

## Comments

Docker isn't installed in the agent's workspace (`docker: not found`), so the image was neither built nor run. As a stand-in, the image's file layout (`/app/manager/*.py`, `/app/editor/show.py` and `plan.py`, `PYTHONPATH=/app/editor`, no `libphosphor.so`) was copied to a temporary folder and started with the Dockerfile's `uvicorn` command. A signed poll got `200` with `t2`/`t3` and stand number 1, and `python -m manager.backup` wrote a tar holding `manager.sqlite3` and `fleet_key`. On the VPS, run `docker compose build` and send one poll before running the readiness checklist.

Decisions taken here:
- The container runs as UID 10001. A Compose file secret is a bind mount that keeps the host file's owner and mode, so the fleet key on the VPS is `chown 10001:10001`, mode 0600.
- The htpasswd line, the entrypoint name and the cert resolver name live in `.env` next to `compose.yaml` (gitignored; `.env.example` shows the keys). Compose refuses to start while any of them is missing.
- The backup is `python -m manager.backup` run through `docker compose exec`. It writes SQLite's online backup and the fleet key as a tar to stdout, so the README line needs neither `sqlite3` nor root on the VPS.
- Restoring onto a fresh VPS is in the README. It writes the database through `docker compose run` as UID 10001; it hasn't been tried with Docker, so rehearse it once before the event.
