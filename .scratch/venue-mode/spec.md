# Venue mode, stage 1: stands on 40C3, managed from the Manager

Status: ready-for-agent
Map: [map.md](map.md) (decisions in tickets 01–09, ADRs 0001 and 0002)
Deadline: 26 Dec 2026

## Problem Statement

At 40C3 the stands have to join the venue's WPA3 802.1X network. There, access points sit on different channels, devices may not be able to reach each other, and the venue asks for no extra airtime. Today's firmware keeps stands in step over ESP-NOW and receives releases from the GTK editor over a maintenance WLAN that each stand opens itself. Neither works at the venue. The operator also has no way to prepare a show, assign **stands** to **places**, or approve a **release** from a phone or laptop on the internet: the GTK app runs on one laptop and pushes releases over the local network.

Every **stand** also shares one fleet key that is compiled into every firmware build. If a single stand is stolen, the whole fleet is exposed, and that key can't sit on an internet-facing server.

## Solution

- **Firmware.** Each **stand** joins `40C3` with built-in settings: EAP-TTLS/PAP, login `outboundonly`, ISRG Root X1 pinned to the CN `radius.c3noc.net`, IPv6-capable. A stand stores one **test network** for use away from the venue. It polls the **Manager** at `manager.phosphor-phreak.de` over HTTPS every 5 s, signing each poll with its own key.
- **Keeping in step.** Stands keep in step by clock (ADR 0001), using timestamps from the Manager's poll responses. Each stand plays the **release** the Manager names (ADR 0002) from its **start time**. With no **release**, it plays the **offline animation**. ESP-NOW, the firmware's HTTP server, the automatic hotspot, and the fleet key in firmware are all removed.
- **The Manager.** It is a web app in a container on the existing VPS behind Traefik. It has four tabs:
  - **Room:** plan, **place names**, stand assignment, Identify, Draft/Live preview.
  - **Timeline:** cue editing with a WebAssembly preview of the shared engine.
  - **Stands:** live status, usable on a phone.
  - **Release:** review, approve, start-time countdown, history.
- **Provisioning.** A per-stand USB provisioning script registers each stand with the Manager. It gets back a **stand number** and a per-stand key, and flashes the single secret-free firmware build together with an identity record.

## User Stories

### Operator: preparing the show

1. As an operator, I want to open the Manager in a browser from anywhere, so that I can prepare the show without being next to the stands.
2. As an operator, I want the Manager behind a single long shared password, so that strangers on the internet can't change the show.
3. As an operator, I want one **draft** that every tab and device edits, so that there's never confusion about which show is being prepared.
4. As an operator, I want every edit saved automatically, so that I never lose work by forgetting a Save button.
5. As an operator, I want a stale edit from a second tab or my phone refused with a notice and the draft reloaded, so that two devices never silently overwrite each other.
6. As an operator, I want to see the room plan with a grid, so that I can lay out **places** as they are in the hall.
7. As an operator, I want to add **places**, drag them to move them, select them, and include or exclude them, so that the plan matches the room.
8. As an operator, I want to give each **place** an optional **place name**, so that I can find it in the hall by the group sitting there.
9. As an operator, I want a **place name** to stay with its **place** when the **stand** is swapped, so that a broken stand doesn't lose the group's name.
10. As an operator, I want to assign a **stand** to a **place** by picking its **stand number**, so that I never deal with MAC addresses.
11. As an operator, I want assigning a stand that already sits at another place to move it there and tell me so, so that a stand is never assigned twice by accident.
12. As an operator, I want to swap a broken stand by picking a new stand for the same place, so that the place keeps its identity and name.
13. As an operator, I want to edit the cue sequence (Solid, Fade, Pulse; duration, travel direction, width, two colours), so that I can design the show.
14. As an operator, I want each colour to have an RGB picker plus a separate white slider (0–100 %) and the hex value shown, so that I can drive the separate white LED.
15. As an operator, I want to play, pause and scrub the timeline with a preview on the room plan, so that I can see the show before releasing it.
16. As an operator, I want the preview rendered by the same engine as the stands, so that what I see is what the room shows.
17. As an operator, I want a Draft/Live switch on the room plan, so that I can compare what I'm editing with what is playing now.
18. As an operator, I want to reset the draft to the current release (after a confirm), so that I can throw away experiments.
19. As an operator, I want the Manager to load no fonts, scripts or assets from third parties, so that it works and stays private on a poor connection.
20. As an operator, I want the Manager in English and in the 40C3 style (Hack and Jersey 10, the studio palette), so that it fits the event.

### Operator: releasing

21. As an operator, I want a review that lists every included place with its stand and that stand's state (seen within 30 s, not seen, unassigned), so that I know what will happen before I approve.
22. As an operator, I want approval blocked only by unassigned places or a stand assigned twice, so that a stand that's briefly offline doesn't stop a release.
23. As an operator, I want an approved release to start at a **start time** at least 30 s later, on a loop boundary of what is playing, so that every stand switches at the same moment without a visible cut.
24. As an operator, I want to see "Release N starts in 0:25" and then "playing", so that I know when the room will change.
25. As an operator, I want to see how many stands have picked up the new release, so that I know whether the room is ready.
26. As an operator, I want a newer approval to replace a pending one, so that I can fix a mistake before the start time.
27. As an operator, I want every release kept with its own copy of places, assignments and place names, so that history is complete (and stage 2 can restore one).
28. As an operator, I want to see the release history, so that I know what played when.
29. As an operator, I want reassignments to reach stands only when I approve a release, so that editing the draft never changes the room by itself.

### Operator: watching and finding stands

30. As an operator, I want a Stands tab that works on my phone, so that I can walk the hall and check stands.
31. As an operator, I want each stand listed by **stand number**, with its place number and place name, so that I can find it.
32. As an operator, I want to see what each stand plays (release N, the offline animation, or waiting for the start time), so that I can spot one that's out of step.
33. As an operator, I want to see last seen, network (`40C3` or the test network), address families, signal, free heap, clock offset and ppm, and firmware version, so that I can diagnose a stand without USB.
34. As an operator, I want MAC and boot ID in an expandable details row, so that the list stays readable.
35. As an operator, I want problem stands (not seen, refused, renumbered) sorted first, so that I see them without scrolling.
36. As an operator, I want the list to refresh about every 2 s, so that it reflects the room.
37. As an operator, I want an Identify button per stand (Stands tab and Room side panel), so that the stand blinks and shows its number and I can find it in the hall.
38. As an operator, I want Identify to reach the stand within one poll (about 5 s), so that I'm not left waiting.
39. As an operator, I want stands flagged "renumbered" when the Manager had to give them a new number, so that I can fix the sticker.
40. As an operator, I want a dead stand to stay in the list as not seen, with its number reserved, so that a sticker never points at two stands.

### Operator: provisioning

41. As an operator, I want to plug a stand in over USB and run one script that registers it, flashes it and tells me its number, so that provisioning is one step per stand.
42. As an operator, I want the script to stop before flashing if the Manager can't be reached, so that I never get a stand without a key.
43. As an operator, I want a known stand to keep its number when re-provisioned, so that stickers stay valid.
44. As an operator, I want `--number N` to give a stand a specific number, and to refuse if another stand holds it unless I add `--replace`, so that I can move a number to a new board in a stickered housing without accidents.
45. As an operator, I want `--loop` to wait for the next stand and ask for the password only once, so that I can provision a whole box quickly.
46. As an operator, I want the password taken from an environment variable or asked for once and never written to disk, so that it doesn't leak.
47. As an operator, I want re-provisioning to keep the stand's stored release, test network and brightness, so that I can re-provision safely at any time.
48. As an operator, I want the stand to show its number after flashing and the script to print "Stand 7: check the strip, put the sticker on", so that sticker and stand match.
49. As an operator, I want one firmware build for every stand, with no secret inside, so that builds can be shared and a stolen stand exposes only its own key.

### Operator: deploying and backing up

50. As an operator, I want to deploy the Manager with `git pull && docker compose up -d --build` on the VPS, so that there's no registry or CI to maintain.
51. As an operator, I want the Manager behind the existing Traefik on `proxy-net` with basicauth on everything except the stand path, so that it fits the existing server.
52. As an operator, I want the fleet key kept as a read-only Docker secret, generated once on the VPS, so that it's never in Git, the image, or the database.
53. As an operator, I want a one-line README instruction to back up the database and the fleet key to my laptop, so that I can recover from losing the VPS.
54. As an operator, I want the show to keep playing if the Manager goes down, so that a server problem doesn't darken the room.

### Stand: joining and polling

55. As a stand, I want to join `40C3` with EAP-TTLS/PAP and the `outboundonly` login, checking the server against ISRG Root X1 and `radius.c3noc.net`, so that I get on the venue network securely.
56. As a stand, I want to work with IPv4 or IPv6 only, including NAT64, and to reach the Manager by host name, so that the IPv6-mostly venue network doesn't break me.
57. As a stand, I want to prefer `40C3` when I can see it and fall back to my test network otherwise, so that I can be tested at home and at the venue with the same build.
58. As a stand, I want to fall back to the test network if I see `40C3` but have no address after 60 s, and retry `40C3` every 5 minutes, so that the travel router covers a venue failure.
59. As a stand, I want to poll the Manager every 5 s over one kept-alive TLS connection, so that releases, time and Identify reach me quickly.
60. As a stand, I want to check the Manager's certificate against embedded ISRG Root X1 and Root YR and its host name, so that certificate renewal never needs a firmware change.
61. As a stand, I want to sign each poll with my own key, a boot ID and a rising counter, so that the Manager knows I'm genuine and replays are refused.
62. As a stand, I want to back off from 5 s to 60 s with jitter when the Manager can't be reached, so that I don't flood a struggling server.
63. As a stand, I want to report my status in each poll (stand number, firmware, revisions, signal, heap, clock estimate, network, address families, DNS source), so that the operator can diagnose me remotely.

### Stand: time and playback

64. As a stand, I want to take time from the Manager's poll responses using the four-timestamp exchange, keeping the sample with the smallest round trip of the last 8 and dropping outliers and samples taken over a new connection, so that my clock agrees with other stands to within about 10 ms.
65. As a stand, I want to fit my crystal's frequency error (capped at ±100 ppm), so that I stay in step between polls and through outages.
66. As a stand, I want to slew the show rate (at most 1.6 %) for errors under 125 ms and step with the 150 ms seek fade otherwise, so that corrections are invisible.
67. As a stand, I want to schedule frames on the shared clock's grid, so that my render loop doesn't add a frame of spread.
68. As a stand, I want to play position = (Manager time − start time) mod length, so that a stand that joins late lands at the matching position.
69. As a stand, I want to keep playing the old release until a new release's start time, then switch with the fade, so that the room changes together.
70. As a stand, I want to fade in at the matching position immediately when a release's start time has already passed, so that a late or fresh stand catches up.
71. As a stand, I want to play exactly the revision the Manager names, even a lower one, so that the Manager stays the authority.
72. As a stand, I want to show the offline animation when the current release gives me no place, so that I don't play someone else's part.
73. As a stand, I want to store the release with its start time, so that after a reboot I resume at the right position once I have time.
74. As a stand, I want to keep playing on my corrected clock through any Wi-Fi or Manager outage, with no visible hint, so that the audience never sees a problem.

### Stand: boot, offline animation, identity

75. As a stand, I want to show my stand number at power-on (fill-in from pixel 1, green 1, dim white 0) while I join Wi-Fi, so that the operator can read it without a sticker.
76. As a stand with a stored release, I want to show the offline animation for up to 30 s while collecting time samples, then fade in at the matching position, so that I start in step.
77. As a stand without time sync after 30 s, I want to play my release from the beginning on my own clock and step into place once synced, so that the room isn't dark during an outage.
78. As a stand without a release, I want to play the offline animation (rainbow breathing, 3–18 %, 8 s per breath, 12 hues, ignoring brightness), so that I look calm and alive.
79. As a stand in the offline animation, I want pixel 12 to blink lilac (no Wi-Fi), amber (no Manager) or red (refused), and nothing when all is well, so that the operator can read my situation at a glance.
80. As a stand, I want to run Identify (blink, number, blink, number, about 14 s) once each time the Manager's Identify counter rises, then return to what I was showing, so that I can be found.
81. As a stand, I want to take over the Identify counter silently on my first poll after boot, so that a reboot never blinks.
82. As a stand, I want to adopt the stand number the Manager sends and show it once when it changes, so that a renumbered sticker can be fixed.
83. As a stand, I want to read my provisioned number and key from the identity partition, so that provisioning never touches my stored release or settings.
84. As a stand without a valid identity record, I want to show red in the offline animation and keep polling at the 60 s backoff, so that the operator knows to provision me.
85. As a stand, I want the BOOT gesture (hold about 4 s) to open a setup hotspot that stores one test network, follows the venue's access-point rules, holds my stand number steady and reboots after 10 minutes, so that I can be set up away from the venue without disturbing it.

## Implementation Decisions

### Firmware (stand)

- **One build, no secret.** The 40C3 settings are plain constants: SSID `40C3`, EAP-TTLS with phase 2 PAP only (no PEAP), identity and username `outboundonly`, CA ISRG Root X1, domain `radius.c3noc.net`, auth threshold WPA2-Enterprise (not WPA2/WPA3-Enterprise), scan all channels, no pinned BSSID. The fleet-wide `provision.h`, the `AP_SSID`/`AP_PASS`/`CHANNEL` defaults and the fleet key go.
- **IPv6.** Turn on autoconfig, RDNSS (2 servers) and DHCPv6. Create the link-local address on connect, and count a stand as online when it has an IPv4 address *or* a global IPv6 address. The HTTP client prefers IPv6 when there is no IPv4 address. The Manager is reached by host name only.
- **Identity record.** A new 4 KB `identity` data partition sits at 0x11000, in the gap before `ota_0`. It holds a raw record: magic `PPID`, version, provisioned **stand number**, the 32-byte per-stand key, and a CRC32. The firmware reads it at boot. A stand number the Manager sends later goes to NVS and overrides the provisioned one. A missing or invalid record means no key: the stand shows red.
- **Removed:**
  - ESP-NOW and the group protocol: beacons, leader/follower clock, the 2 s group wait, standalone start.
  - The HTTP server and all its endpoints, and the challenge/token scheme.
  - The UDP status broadcast.
  - The automatic hotspot after 45 s without a network.
  - Test mode and staging.
- **Kept:** the firmware rollback check, which does nothing in stage 1.
- **Stand logic core.** Restructure `node.c` so that the stand's decisions are plain C with no ESP-IDF calls, compiled both into the firmware and into a host test library. The core takes in:
  - poll responses (parsed),
  - poll outcomes (ok, unreachable, refused),
  - the network state (no Wi-Fi, address on `40C3` or on the test network),
  - Identify, and the passage of time.

  It produces the frame for any time `t` (12 GRBW pixels) and the next poll's body fields. The core owns:
  - the clock filter and frequency fit;
  - slew vs. step;
  - the start-time arithmetic and release switching;
  - the 30 s sync wait at boot;
  - the offline animation and its status pixel;
  - the boot stand-number display, Identify, and showing a changed stand number once;
  - the stand-number authority (NVS vs. identity record vs. Manager).

  The ESP-IDF shell handles Wi-Fi, TLS/HTTP, NVS, the RMT LED driver and the FreeRTOS tasks, and only forwards events into the core.
- **Clock.** Timestamps are µs. T1 and T4 come from `esp_timer`; T2 and T3 are Manager time (Unix µs).
  - Keep the minimum-round-trip sample of the last 8.
  - Drop a sample whose round trip is more than 2× the window minimum or more than 200 ms, and drop the first sample over a new connection.
  - Fit the frequency over about 10 min, capped at ±100 ppm.
  - Errors under 125 ms are slewed at no more than 1.6 %. Otherwise, or before playback, step with the existing 150 ms seek fade.
  - No SNTP or `settimeofday` during playback.
  - Frames are scheduled on the shared clock's grid, not with a fixed delay.
- **Offline animation.** A built-in PP01 show of 24 Fade cues (floor of hue n → peak of hue n over 4 s; peak of hue n → floor of hue n+1 over 4 s). The floor is 8/255 and the peak 46/255, and the hues step by 30° each breath. It is rendered by `pp_color` at x = y = 0, at absolute levels (brightness ignored), and independently per stand. The status pixel is pixel 12: it blinks 1 s in every 3 s at about 35 %, lilac / amber / red, and only while the offline animation shows.
- **Stand-number display.** Fill-in from pixel 1 (the ones bit), 120 ms per bit, then hold: about 5.5 s in all. 1 = leaf green `#75B54B` at about 90 %; 0 = white LED at 20/255. Pixels above the highest 1 stay dark; at most 6 bits. Identify = full-strip blink at 55, 200 ms on/off for 1.5 s → number → blink → number, about 14 s, then back to what was showing.
- **Network choice.** Join `40C3` if it is visible, otherwise the stored **test network**. If `40C3` is visible but there is no address after 60 s, use the test network and retry `40C3` every 5 minutes. Switching networks pauses polling only; playback continues.
- **BOOT hotspot.** It opens only through the existing gesture. It stores one test network (WPA2 SSID and password), runs on channel 1, 5 or 9 at 20 MHz with no 802.11b, at least 12 Mbit/s and about 6 dBm, with an SSID that doesn't start with "40C3". It runs for at most 10 minutes and then reboots. While it runs, the show stops and the strip holds the stand number. The setup page drops its channel 1–11 picker.
- **Components and size.** Add `wpa_supplicant`, `esp_http_client`, `esp-tls` and cJSON. The app is expected to be about 967 KB, which fits the existing 1.9 MB slots.

### Stand ↔ Manager protocol (`/stand/v1/`)

- `POST /stand/v1/poll` uses a JSON body and the header `X-Stand-Signature` = hex HMAC-SHA256 over the raw body with the per-stand key, where the per-stand key = `HMAC-SHA256(fleet key, MAC)`. Both sides ignore unknown fields.
- **Poll body:**
  - mac, stand_number (or null), firmware version and build hash, boot_id, counter, uptime;
  - stored_revision, playing (a revision, or the offline animation);
  - rssi, bssid, channel, free_heap;
  - clock {offset, ppm, rtt};
  - t1;
  - network (`40C3` or test), ipv4 (bool), ipv6_global (bool), dns_source (ra or dhcpv6).
- **The Manager rejects** a bad signature and a counter it has already seen for the same boot ID, with a status the stand reads as "refused". The replay memory is held in memory only.
- **Poll response:**
  - t2, t3 (Manager time, Unix µs);
  - stand_number;
  - identify (a counter);
  - release {revision, start_time, sha256, pp01 (base64)}, included only when the stand's stored revision differs from the current release.
- **Stand-number authority:**
  1. A known MAC gets the Manager's number.
  2. An unknown MAC reporting a free number has that number adopted.
  3. An unknown MAC reporting a taken number, or none, gets the lowest free number and is flagged **renumbered**.

  An unknown MAC with a valid signature is genuine by construction.
- **Every stand receives the current release**, including stands with no place in it.
- **Stage 2** adds response fields only (firmware, test, level), so stage 1 must tolerate unknown fields.

### Manager (server)

- **Stack.** Python 3.12, Starlette + uvicorn, **one worker**. A new top-level `manager` package imports `show`, `plan` and `stand_name` from the editor in place (via PYTHONPATH) and does not reuse `releases` or `fleet`.
- **Storage.** One SQLite file in WAL mode, on a named volume. Tables (shapes, not names):
  - the **draft**: one row with a version number, holding places (number, coordinates, active, place name), assignments (place → stand) and cues;
  - **releases**: immutable and all kept, with revision, approval time, start time, the PP01 bytes, sha256, and a copy of places, assignments and place names;
  - **stands**: MAC, stand number, renumbered flag, last seen, firmware, boot ID, playing revision, stored revision;
  - a revision counter that is always kept above any revision a stand reports.

  The latest full poll per stand lives in memory.
- **Release approval.**
  - Validate: no unassigned included place, and no stand assigned twice.
  - Build PP01 with `show.image()`.
  - The next revision is the counter + 1.
  - Start time = the first loop end of the playing release at least 30 s after approval, or approval + 30 s if nothing is playing.
  - A newer approval made before a pending start time replaces the pending release, with its start time computed again.
- **Operator API (JSON).** Every change requires `Content-Type: application/json` and `X-Manager: 1`, and the API sends no CORS headers. It covers:
  - get and put the draft, with the version (409 on a stale version);
  - preview image: the draft in, PP01 out with `show.image(preview=True)`;
  - reset the draft to the current release;
  - the release review, approve, and history;
  - the stand list;
  - Identify (increments that stand's counter);
  - the current Manager time, for the Live preview;
  - `POST /api/provision` {mac, number?, replace?} → {number, key}. A known MAC keeps its number and a new MAC gets the lowest free one. A requested number is refused if another MAC holds it, unless replace is set. With replace, the old MAC loses the number and is renumbered and flagged if it ever polls again.
- **Auth.** The operator password is enforced only by Traefik basicauth (bcrypt htpasswd, outside Git) on every path except `/stand/`. The Manager has no auth code of its own for operators.
- **Deploy.**
  - A two-stage Dockerfile: a Rust stage compiles `engine.rs` to `wasm32-unknown-unknown` with the same flags as the native build; the Python stage copies only `engine.wasm`.
  - Compose: `restart: unless-stopped`, the external `proxy-net` network, no host ports, and Traefik labels for `Host(manager.phosphor-phreak.de)` with two routers (one for `/stand/` without basicauth). The entrypoint and cert resolver names are copied from a working neighbour.
  - The fleet key is a Docker secret at `/run/secrets/fleet_key`.
  - The Let's Encrypt certificate uses an RSA key.

### Manager (web app)

- Plain HTML, CSS and ES modules, with no framework, no build step and no CDN. Static files are served by Starlette. Fonts are served from the editor's fonts, and the studio palette (ink, paper, leaf, rule, lilac) becomes CSS variables.
- One page with four tabs: Room, Timeline, Stands, Release, as described in the user stories. Stage 2 controls are absent, not greyed out. The Stands tab and Identify are designed for a phone.
- The room plan, cue strip and preview are drawn on canvas. The preview gets PP01 from the server and renders it with the wasm `pp_color`; JavaScript never encodes shows.
- Edits autosave, debounced by about 500 ms. A 409 reloads the draft with a notice. The Stands tab polls every 2 s with a plain fetch.

### Provisioning script (rewrite of the existing one)

1. `esptool read-mac` reads the base MAC.
2. `POST /api/provision` with basicauth, JSON and `X-Manager: 1`. If the Manager can't be reached, stop.
3. One esptool run writes the bootloader, partition table and app from the build's flasher args, erases `otadata`, and writes the identity record at 0x11000. NVS is untouched.
4. Reset the stand and print "Stand N: check the strip, put the sticker on".

Options: `--number`, `--replace`, `--loop`, `--port`, `--manager` (default `https://manager.phosphor-phreak.de`). The password comes from `MANAGER_PASSWORD` or a single prompt, and is never stored. `setup_credentials.py`, `setup_password.py` and `provision.h` are removed, and the laptop's `fleet.key` goes. `secrets.example.yaml` stays for the ESPHome reference.

### Docs

- README: deploying the Manager, generating the fleet key, the backup line (database plus fleet key), provisioning, and the Manager readiness checklist (A and AAAA records, RSA chain to ISRG Root X1, chrony, basicauth everywhere except `/stand/`, one backup run).
- `AGENTS.md`'s verification steps name the new tests. A full rewrite of the README and `AGENTS.md` belongs to the GTK retirement work (ticket 12).

## Testing Decisions

- **What makes a good test here:** it drives a module through its public seam and checks behaviour someone can observe: HTTP responses and stored state for the Manager, rendered pixel colours and poll fields for a stand, bytes written and requests made for the provisioning script. No test reaches into private helpers.
- **Seam 1: Manager HTTP API**, through Starlette's test client, with a temporary SQLite file and a test fleet key. Cover:
  - signed polls: a good signature, a bad signature, replay of a counter, a new boot ID resetting the counter;
  - the three stand-number authority rules and the renumbered flag;
  - a release delivered inline only when the stored revision differs, with sha256 and base64 PP01 matching `show.image()`;
  - start-time computation (nothing playing; on a loop boundary at least 30 s out) and a newer approval replacing a pending one;
  - the revision counter staying above a revision a stand reports;
  - approval blocked by an unassigned place or a stand assigned twice;
  - a stale draft version returning 409;
  - reset to the current release;
  - the Identify counter rising;
  - `/api/provision`: a known MAC, a new MAC, `number` refused, `number` + replace;
  - changes without `X-Manager: 1` or JSON rejected.
- **Seam 2: stand logic core**, compiled for the host as a shared library and loaded with ctypes, the way the ESP-NOW simulation is today (it links the native engine and OpenSSL). Tests feed poll responses, outcomes, network state and time, and read frames and poll fields. Cover:
  - the clock filter (minimum round trip, outlier and new-connection drops, the ppm fit and its cap);
  - slew under 125 ms vs. step;
  - switching at the start time;
  - joining late at the matching position;
  - a past start time fading in immediately;
  - playing a lower revision;
  - no place → the offline animation;
  - the 30 s sync wait, then playing from the beginning on the stand's own clock, then stepping into place;
  - the offline animation's levels and hue order, and the status pixel's colour per situation and its absence while a release plays;
  - the boot number display bits;
  - Identify after a counter rise but not on the first poll after boot;
  - a changed stand number shown once;
  - no identity → refused/red.

  Several cores in one process can simulate a few stands with different clock offsets and crystal errors and check that their frames agree within 10 ms.
- **Seam 3: provisioning script**, with esptool and the Manager faked. Cover:
  - the identity record's bytes (magic, version, number, key, CRC32);
  - the esptool arguments (offsets, `otadata` erased, NVS untouched);
  - stopping before flashing when the Manager can't be reached;
  - the `--number` refuse/`--replace` flow;
  - the password never written to disk.
- **Prior art:** the existing ctypes harness that compiles `node.c` with an in-memory radio and flash (to be replaced by the stand logic core harness, since ESP-NOW goes), the enrollment script's tests with fakes, and the fleet tests.
- **Proven by hand, not unit-tested:** Wi-Fi, 802.1X, IPv6/NAT64, TLS, the LED driver, the browser UI and the wasm preview. The pre-event plan in ticket 09 covers them: travel router with at least 3 stands for releases, clock spread at 240 fps, outages and a 2 h soak, then the on-site checklist.
- The ESP-NOW simulation and its test are deleted together with ESP-NOW. The full suite (native engine build, then unittest discovery) must stay green.

## Out of Scope

- Stage 2: firmware updates through the Manager, Test on device, Restore previous, brightness control (tickets 10 and 11).
- Retiring the GTK app, `enroll.py`, hotspot enrollment, `rollout.sh`, and the full README/`AGENTS.md` rewrite (ticket 12). Stage 1 may leave the GTK app in place as long as the test suite stays green.
- User accounts or roles; operator auth inside the Manager.
- Forgetting a stand.
- Importing projects or releases from the GTK app.
- ESP-NOW or any other stand-to-stand radio (ADR 0001); a hotspot that opens automatically.
- A local 802.1X or IPv6-only test bench (an accepted risk, ticket 09).
- Scheduled backups, a registry or CI for the Manager.
- The ESPHome hardware reference.

## Further Notes

- **Deadline: 26 Dec 2026.** Anything that doesn't fit stage 1 must not block the event. Order the work so that a stand can poll a working Manager over the test network as early as possible.
- **Verify on hardware:** the offline animation's fade steps near the floor, whether the status pixel can be told apart from the breathing, and heap headroom with one TLS connection open during a show.
- **Must be ready before any stand test:** the DNS record for `manager.phosphor-phreak.de` (A and AAAA).
- Keep `engine.rs` as the single renderer: native for tests, wasm in the browser, and firmware on the stands. Preserve the RGBW fourth byte.
- Hardware: ESP32-C3, ESP-IDF 5.5.6, 4 MB flash, 12× SK6812 GRBW on GPIO3.
