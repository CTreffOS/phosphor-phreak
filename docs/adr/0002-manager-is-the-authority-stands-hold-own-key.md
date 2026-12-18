# The Manager is the authority; stands hold only their own key

In venue mode every **stand** polls the **Manager** over HTTPS. A stand plays exactly the **release** revision the Manager names, even a lower one than it holds, and takes its **stand number** from the Manager too. Until now stands refused any revision at or below their own, because releases spread from stand to stand and a stale copy had to be stopped. With one source over authenticated TLS, a downgrade can only come from the Manager itself, and Restore previous needs no special case. The Manager never reuses a revision number, keeping its counter above any revision a stand reports.

Each stand holds its own key, `HMAC-SHA256(fleet key, MAC)`, which the Manager hands out at USB provisioning and can derive again at any time. The fleet key stays on the VPS. A stolen stand then exposes only its own key, and the firmware image contains no secret, so one build fits every stand.

## Considered Options

- **Stands keep refusing lower revisions:** rejected. It blocks Restore previous and recovery from an older Manager backup, and the Manager is now the only source.
- **Every stand holds the fleet key (as today):** rejected. The key would sit in every stand's flash and in every firmware build, with an internet-facing server accepting it.
