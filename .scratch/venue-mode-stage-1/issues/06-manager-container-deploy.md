# 06: Manager container and deploy

Spec: [venue mode, stage 1](../../venue-mode/spec.md) (Manager server: auth, deploy; Docs).

**What to build:** the operator can deploy the **Manager** on the VPS with `git pull && docker compose up -d --build`, behind the existing Traefik on `proxy-net`, with basicauth on everything except `/stand/`, and knows from the README how to generate the fleet key, back up, and check readiness.

**Blocked by:** 03 (Manager answers signed stand polls).

**Status:** ready-for-agent

- [ ] Dockerfile (Python stage; leave room for the wasm stage added in 09) and Compose file: `restart: unless-stopped`, external `proxy-net`, no host ports, named volume for SQLite, fleet key as a read-only Docker secret
- [ ] Traefik labels for `Host(manager.phosphor-phreak.de)`: one router with basicauth (htpasswd outside Git), one for the `/stand/` prefix without it; placeholders and a note for copying the entrypoint and cert resolver names from a neighbour service; RSA key noted
- [ ] README: generate the fleet key once (`openssl rand -hex 32`, mode 0600), deploy, the one-line backup of database plus fleet key, and the readiness checklist (A and AAAA records, RSA chain to ISRG Root X1, chrony, basicauth except `/stand/`, one backup run)
- [ ] If Docker is available, the image builds and the app answers a poll in the container; otherwise say so in Comments
- [ ] Human step (not for the agent): deploy on the VPS and run the readiness checklist
