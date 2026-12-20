# Phosphor Phreak

Phosphor Phreak spielt synchrone Lichtshows auf bis zu 255 Aufstellern
(**Stands**) mit ESP32-C3. Die Teile:

- **Manager**: Web-App auf dem VPS (`manager.phosphor-phreak.de`) und die
  einzige Quelle für Shows. Hier werden Raumplan, Timeline und
  Standzuordnung bearbeitet, Freigaben erteilt und Firmware verteilt.
- **Stands**: Jeder Stand fragt alle 5 s per HTTPS beim Manager an
  (Zertifikat gegen ISRG Root X1 und Root YR geprüft) und erhält dort Zeit,
  **Standnummer**, Identify und die **Freigabe** mit ihrer **Startzeit**. Die
  Stände tauschen untereinander nichts aus (kein ESP-NOW, siehe ADR 0001) und
  bleiben über die gemeinsame Uhr im Takt. Ist der Manager nicht erreichbar,
  wartet ein Stand zwischen 5 s und 60 s bis zur nächsten Anfrage und spielt
  weiter.
- **Linux-Editor**: GTK-App zum Entwerfen von Raumplan und Timeline ohne Netz.
  Er spricht nur mit Ständen, deren Firmware älter als 0.4.0 ist (siehe
  [Ältere Firmware](#ältere-firmware-vor-040)).

Editor, Manager-Vorschau (als WebAssembly) und Firmware verwenden denselben
Rust-Effektcode (`firmware/engine.rs`). Begriffe stehen in `GLOSSARY.md`,
Entscheidungen in `docs/adr/`.

## Linux-Editor

Flatpak bauen: `sh editor/build-bundle.sh PhosphorPhreak.flatpak` (Rust und
`org.gnome.Platform//51` erforderlich). Auf dem Wartungslaptop:
`flatpak install --user ./PhosphorPhreak.flatpak`, danach
`flatpak run de.aufsteller.PhosphorPhreak`.

Für den Start aus dem Checkout benötigt der Editor GTK ab 4.10,
libadwaita ab 1.5, PyGObject, Pycairo und
OpenSSL 3. Zuerst `sh editor/build-engine.sh` ausführen, dann
`/usr/bin/python3 editor/editor.py`.

Mit dem Plus neben **Room map** die Gesamtzahl der Plätze festlegen und
mit **Set plan size** bestätigen. Der Raumplan lässt sich auf bis zu 255 Plätze
erweitern. Die nummerierten Plätze lassen sich im Raumplan verschieben.
Um einen Platz aus der Show zu nehmen, **In this show** abwählen.
Nummer und Position bleiben erhalten. **↑ Set room reference** oben im
Raumplan benennt, wohin die obere Kante zeigt, etwa zur Bühne.
Im Reiter **Timeline** bis zu 32 Abschnitte mit **Solid**, **Fade** oder
**Pulse** anlegen, Dauer, Laufrichtung, Breite und die zwei Farben ändern.
Farben sind vier Hex-Bytes `RRGGBBWW`; `000000b8` verwendet nur den
Weißkanal. **Apply cue** übernimmt eine Bearbeitung in den Entwurf.
**Preview timeline** spielt den Entwurf lokal ab. Unter **Presets** lässt
sich eine Vorlage im Raumplan ausprobieren. **Append** hängt die Vorlage
an die Timeline an. **Replace timeline** ersetzt die bisherigen Abschnitte.
**Save plan…** im Hauptmenü speichert Raumplan, Gerätezuordnung, Bezugspunkt
und Timeline gemeinsam. Frühere Raumpläne lassen sich als Projekt mit dem lila
Standardpuls öffnen. Der Manager kann diese Dateien nicht einlesen; eine im
Editor entworfene Show dort im Reiter **Room** und **Timeline** nachbauen.

**Fleet → Simulate 3 stands** übt Zuordnung und Freigabe ohne Hardware, WLAN
oder Flottenschlüssel: Stand A, B und C je einem Platz zuweisen, **Review
release…** wählen und bestätigen. **Identify**, **Take offline** und
**Bring online** simulieren Blinken, Ausfall und Wiedereinstieg. **End
simulation** stellt den ursprünglichen Entwurf wieder her.

## Kurzbefehle mit just

Die häufigsten Abläufe stehen in `justfile` (setzt [just](https://just.systems/)
voraus). `just --list` zeigt alle Rezepte:

- `just engine` / `just wasm` baut den nativen Vorschau-Engine bzw. die
  WebAssembly-Version; `just test` baut den nativen Engine und startet die
  Python-Testsuite.
- `just firmware` baut die ESP32-C3-Firmware, `just firmware-signed` baut,
   signiert und prüft das signierte Image mit den Schlüsseln unter
   `~/.config/phosphor-phreak` und gibt den SHA-256 aus.
   Der Standardpfad `~/code/esp/scripts/v5.5.7/idf.sh` ist ein lokaler Wrapper.
   Bei einem anderen Setup `just idf=idf.py firmware` im aktivierten
   ESP-IDF-Environment verwenden oder `IDF` auf den eigenen Wrapper setzen.
- `just flash` richtet einen Stand per USB ein und flasht ihn. `just flash-loop`
  macht dasselbe nacheinander für mehrere Stände; `just flash-wifi` bzw.
  `just flash-loop-wifi` ersetzen zusätzlich einmalig das gespeicherte
  Testnetz. Zusätzliche Optionen wie `--port`, `--number` oder `--replace`
  werden durchgereicht, z. B. `just flash-loop --port /dev/ttyACM0`.
- `just upgrade /dev/ttyACM0` spielt den signierten Build per USB auf einen
  bereits eingerichteten Stand.

Variablen lassen sich beim Aufruf überschreiben:
`just version=0.4.1 firmware`, `just idf=/pfad/zu/idf.sh firmware` oder
`just keys=/pfad/zu/schluesseln firmware-signed`. Der IDF-Befehl ist
standardmäßig `~/code/esp/scripts/v5.5.7/idf.sh` und kann alternativ über die
Umgebungsvariable `IDF` gesetzt werden, z. B.
`IDF=/pfad/zu/idf.sh just firmware`.

## Manager auf dem VPS

Der **Manager** läuft als Container hinter dem vorhandenen Traefik im
externen Netz `proxy-net`, ohne eigene Host-Ports. Die Datenbank liegt im
benannten Volume `manager-data`. Basicauth schützt jeden Pfad außer
`/stand/`. Die Stände signieren ihre Abfragen selbst.

Die Vorschau im Reiter **Timeline** rendert mit `firmware/engine.rs` als
WebAssembly. Das Image baut `engine.wasm` selbst. Für den Manager aus dem
Checkout einmal `rustup target add wasm32-unknown-unknown`, dann
`sh manager/build-wasm.sh`; die Datei bleibt außerhalb von Git.

Einmalig auf dem VPS:

1. Flottenschlüssel erzeugen. Er liegt außerhalb des Repositorys, gehört dem
   Container-Benutzer (UID 10001, auf dem VPS sonst unbenutzt) und wird nie
   überschrieben:
   `sudo install -d -m 0700 /etc/phosphor-phreak`, dann
   `sudo sh -c 'umask 077; set -C; openssl rand -hex 32 > /etc/phosphor-phreak/fleet.key'`
   und `sudo chown 10001:10001 /etc/phosphor-phreak/fleet.key`. Der Container
   liest ihn als Docker-Secret `/run/secrets/fleet_key`, schreibgeschützt.
   Ohne diesen Schlüssel können sich die vorhandenen Stände nicht mehr
   anmelden. Deshalb in jede Sicherung aufnehmen (siehe unten).
2. `.env.example` nach `.env` neben `compose.yaml` kopieren (nicht in Git).
   Den TLS-Entrypoint und den Cert-Resolver aus den Traefik-Labels eines
   funktionierenden Nachbardienstes übernehmen. Der Resolver muss
   RSA-Zertifikate ausstellen (`keyType`, Standard `RSA4096`), damit die
   Kette bei ISRG Root X1 endet. Die Passwortzeile mit
   `htpasswd -nB operator` (Paket `apache2-utils`) erzeugen und in einfachen
   Anführungszeichen als `MANAGER_HTPASSWD` eintragen.
3. DNS: A- und AAAA-Eintrag für `manager.phosphor-phreak.de` auf den VPS.

Der VPS baut nichts selbst, sondern zieht das Manager-Image aus der GitHub
Container Registry (GHCR): `ghcr.io/ctreffos/phosphor-phreak`.
GitHub Actions führt auf Pull Requests (auch aus Forks) die Tests aus und
baut das Image samt Standard-Firmware für das USB-Setup nur zur Probe,
ohne Registry-Login oder Signaturschlüssel. Der Default-Branch `main`
veröffentlicht `latest` und den vollen Commit-SHA; Git-Tags veröffentlichen
`git-<tag-slug>` und den Commit-SHA. Bei Tags wie `v0.4.0` trägt die
Standard-Firmware im Image die Version `0.4.0`. Die Slugs bleiben wie bisher
kleingeschrieben, mit Bindestrichen statt Sonderzeichen und auf 63 Zeichen
begrenzt; `v0.4.0` wird also `git-v0-4-0`. Der Image-Job veröffentlicht erst
nach erfolgreichen Tests. Er nutzt Docker Buildx auf frischen
GitHub-gehosteten Ubuntu-Runnern, keine eigenen Runner. Der Image-Build
entfernt vor dem Start von BuildKit die unbenutzten vorinstallierten
Android-, .NET- und Swift-SDKs, damit das große ESP-IDF-Image Platz zum
Entpacken hat; der freie Speicher steht davor und danach im Job-Log.
Der Image-Build benötigt keine Flotten- oder Signaturschlüssel.

Im GitHub-Repository Actions aktivieren; die Organisation muss das
Veröffentlichen von Packages mit dem `GITHUB_TOKEN` erlauben. Der Workflow
fordert `packages: write` nur für den Veröffentlichungsjob an. Nach dem
ersten Push das Package in den GitHub-Package-Einstellungen auf **Public**
setzen, wenn das Image ohne Anmeldung verfügbar sein soll. Ein öffentliches
Repository macht sein Package nicht automatisch öffentlich. Bei öffentlichen
Images braucht der VPS keinen Registry-Login. Für private Images einen
klassischen Personal Access Token nur mit `read:packages` und Zugriff auf
das Package verwenden und auf dem VPS mit `docker login ghcr.io -u USERNAME`
anmelden (Token am Passwort-Prompt, nicht in der Befehlszeile).
In `.env` `MANAGER_IMAGE` auf das Image setzen, für die Veranstaltung auf
einen Tag oder Commit-SHA statt `latest`.

Bereitstellen und aktualisieren, im Checkout auf dem VPS (gegebenenfalls
vorher `MANAGER_IMAGE` anpassen):
`git pull && docker compose pull && docker compose up -d`. Eine laufende
Show auf den Ständen bemerkt einen Neustart des Managers nicht. Ein neues
Image kann auch eine neue Standard-Firmware für das USB-Setup enthalten;
sie vor weiteren Einrichtungen an einem Stand prüfen.

### Von GitLab zu GitHub wechseln

1. Vor dem ersten Firmware-Tag die Schutzregeln und die Signierumgebung
   [unten](#github-für-firmware-signaturen-einrichten) anlegen. Es ist kein
   neuer Signaturschlüssel nötig. GitLab-Runner nicht als GitHub-PR-Runner
   wiederverwenden.
2. Die Workflows nach `main` übernehmen. In GitHub Actions die Jobs
   `tests` und `manager-image` erfolgreich abwarten; nach dem ersten Build
   die gewünschte Package-Sichtbarkeit setzen. Auf dem VPS den neuen
   vollständigen Image-Namen mit Commit-SHA explizit per `docker pull` prüfen.
3. Den bisherigen `MANAGER_IMAGE`-Wert für den Rückweg festhalten. In der
   vorhandenen `.env` nur `MANAGER_IMAGE` auf
   `ghcr.io/ctreffos/phosphor-phreak:<commit-sha>` ändern, dann
   `docker compose pull && docker compose up -d`. Datenvolume,
   Flottenschlüssel, öffentlicher Firmware-Schlüssel und Traefik bleiben
   unverändert. Manager und USB-Setup prüfen; neue Firmware zuerst an einem
   spielenden Teststand prüfen, nicht gleich in der Flotte.
4. Einen Firmware-Tag erst nach erfolgreichen Tests des Commits setzen.
   Den Lauf **Firmware release** einschließlich manueller Freigabe und
   Signaturprüfung erproben, bevor die alten CI-Zugangsdaten entfernt werden.

Bei Fehlern den notierten alten `MANAGER_IMAGE`-Wert wieder einsetzen und
`docker compose pull && docker compose up -d` ausführen. Alte Registry-Images
und deren Lesezugang bis zum erfolgreichen Cutover behalten; diese Migration
löscht weder Registry noch Repository oder Schlüssel auf GitLab. Für einen
CI-Rückweg lässt sich die bisherige `.gitlab-ci.yml` aus der Git-Historie
wiederherstellen; ihre alten Schutzregeln und Runner müssen noch bestehen.
Lokal bauen und signieren bleibt ebenfalls möglich. Erst nach erfolgreicher
Prüfung die alten GitLab-CI-Secrets und Runner-Zuordnungen entfernen.

### Sicherung und Bereitschaft

Sichern auf den Laptop, vor und während der Veranstaltung (Datenbank und
Flottenschlüssel in einem tar, auch bei laufendem Manager):

```sh
f=manager-$(date +%F-%H%M).tar; (umask 077; ssh vps 'cd phosphor-phreak && docker compose exec -T manager python -m manager.backup' > "$f") || rm -f "$f"
```

`vps` und den Pfad zum Checkout anpassen; der SSH-Benutzer braucht
Docker-Rechte. Schlägt der Lauf fehl, bleibt keine Datei zurück. Die Datei
enthält den Flottenschlüssel und gehört nicht in Git oder eine Cloud.

Wiederherstellen auf einem neuen VPS (leeres Volume, vor dem ersten
`docker compose up`; noch nicht mit Docker erprobt): Schritte 2 und 3 oben
wie beschrieben, Schritt 1 ersetzen durch
`tar xOf manager-….tar fleet_key | ssh vps "sudo sh -c 'umask 077; set -C; cat > /etc/phosphor-phreak/fleet.key' && sudo chown 10001:10001 /etc/phosphor-phreak/fleet.key"`
(vorher `/etc/phosphor-phreak` wie in Schritt 1 anlegen), dann
`tar xOf manager-….tar manager.sqlite3 | ssh vps 'cd phosphor-phreak && docker compose pull && docker compose run --rm -T manager sh -c "cat > /data/manager.sqlite3"'`
und `git pull && docker compose pull && docker compose up -d` wie gewohnt
(Registry-Login und `MANAGER_IMAGE` wie oben). Der Container
schreibt die Datenbank als UID 10001, sodass der Manager sie öffnen kann.

Bereitschaft prüfen, bevor Stände den Manager nutzen:

- [ ] `dig +short A manager.phosphor-phreak.de` und `… AAAA …` zeigen beide
      auf den VPS. Die Stände laufen im Veranstaltungsnetz oft nur mit IPv6.
- [ ] RSA-Zertifikat mit Kette bis ISRG Root X1:
      `openssl s_client -connect manager.phosphor-phreak.de:443 -servername manager.phosphor-phreak.de -showcerts </dev/null`
      zeigt einen RSA-Schlüssel (`Server public key is 2048 bit` oder
      `4096 bit`, kein `ECDSA`), und das letzte `i:` der Kette lautet
      `ISRG Root X1`. Steht dort eine neuere Let's-Encrypt-Wurzel, prüfen, ob
      die Firmware sie eingebettet hat (Root YR).
- [ ] chrony läuft auf dem VPS und ist synchron (`chronyc tracking`,
      `Leap status : Normal`). Die Uhr des Managers ist die Uhr der Show.
- [ ] Basicauth überall außer `/stand/`:
      `curl -s -o /dev/null -w '%{http_code}\n' https://manager.phosphor-phreak.de/api/draft`
      ergibt `401`, und
      `curl -s -X POST -d '{}' https://manager.phosphor-phreak.de/stand/v1/poll`
      ergibt `{"error":"malformed poll"}` vom Manager, nicht `401`.
- [ ] Ein Sicherungslauf wie oben, dann
      `tar tvf manager-….tar` listet `manager.sqlite3` und `fleet_key`.

## Show im Manager vorbereiten und freigeben

Der Manager hat die Reiter **Room**, **Timeline**, **Stands** und
**Release**. Alle bearbeiten denselben **Entwurf**; er wird etwa 0,5 s nach
der letzten Änderung gespeichert. Ändert ein anderes Gerät den Entwurf
gleichzeitig, lädt die Seite ihn neu, und die ungespeicherten Änderungen
gehen verloren. Änderungen am Entwurf unterbrechen die laufende Show nicht.

1. **Room**: **Add place** oder **Total places** mit **Set plan size** legt
   Plätze an (bis 255). Plätze im Plan ziehen; die Pfeiltasten verschieben den
   gewählten Platz, mit Umschalt fünfmal so weit. **Top edge faces** benennt,
   wohin die obere Kante des Plans zeigt, etwa `Stage`; der Plan zeigt es als
   `↑ Stage`. Für den gewählten Platz **Place name** (etwa die Gruppe, die dort
   sitzt), **Included in the show** und **Stand** festlegen. Wer einen Stand
   wählt, der schon an einem anderen Platz steht, verschiebt ihn hierher; der
   andere Platz hat dann keinen Stand. **Identify this stand** lässt ihn
   blinken. **Reset draft to current release** verwirft den Entwurf.
2. **Timeline**: bis zu 32 Cues mit **Solid**, **Fade** oder **Pulse**, Dauer,
   Laufrichtung, Pulsbreite und zwei Farben (RGB und weiße LED). Änderungen
   gelten sofort. **Timeline presets** spielt eine Vorlage zur Probe;
   **Append** oder **Replace timeline** übernimmt sie. **Draft** und **Live**
   schalten die Vorschau zwischen Entwurf und laufender Freigabe um. **Test on
   device** spielt einen Platz des Entwurfs 120 s lang auf einem gewählten
   Stand, auch auf einem Ersatzstand; **End test** beendet den Test früher.
3. **Stands**: Liste aller Stände mit Standnummer, Platz, Wiedergabe,
   Netz und Firmware. **Identify** lässt einen Stand blinken, **Details**
   zeigt Adressen und den Einrichtungs-Hotspot. **Fleet brightness** gilt für
   die Showwiedergabe aller Stände und wird beim Loslassen gespeichert. Die
   **Adjustment** je Stand (Prozent der Flottenhelligkeit) bleibt beim Stand,
   wenn er den Platz wechselt.
4. **Release**: Die Prüfung listet jeden enthaltenen Platz mit seinem Stand
   und dessen Erreichbarkeit. **Approve release** ist gesperrt, solange ein
   enthaltener Platz keinen bekannten Stand hat, ein Stand an zwei Plätzen
   steht oder kein Platz enthalten ist. Die **Startzeit** liegt mindestens
   30 s in der Zukunft, bei laufender Show am Ende ihrer Schleife. Ein Stand,
   der die Freigabe später erhält, steigt an der passenden Stelle ein.
   Unter **History** lässt sich eine frühere Freigabe mit **Approve restore**
   unter einer neuen Revision erneut freigeben.

Ein Stand speichert die Freigabe und spielt ohne Manager weiter, auch nach
einem Neustart. Ohne Zeit vom Netz startet er die gespeicherte Show nach
30 s am Anfang und rückt an die richtige Stelle, sobald die Zeit eintrifft.
Ohne Platz in der Freigabe zeigt er die Offline-Animation. Nach dem Start
zeigt der Streifen kurz die Standnummer. Das Statuspixel leuchtet lila ohne
WLAN, bernsteinfarben, solange der Manager nicht antwortet, und rot, wenn der Manager
den Stand ablehnt. Bei laufender Show bleibt es aus.

## Firmware im Manager verteilen

Signierte Images liegen unter **Stands → Firmware images** (siehe
[unten](#signierte-firmware-für-die-bildbibliothek)). Ein Firmware-Rollout ist
unabhängig von den Show-Freigaben.

1. **Update one playing stand**: Image und einen Stand wählen, der die
   freigegebene Show spielt, dann **Start update**. Der Stand lädt das Image
   bei laufender Show, startet nach der Prüfung neu und wartet auf die
   Bestätigung. Seine Farben prüfen und **Approve lights** oder **Reject
   lights** wählen. Ohne Bestätigung kehrt er nach 120 s zur vorherigen
   Firmware zurück, sofern das möglich ist.
2. **Firmware rollout**: Nach der Freigabe der Lichter die übrigen Stände
   wählen (**Select all eligible**) und **Start selected stands** drücken,
   oder **Finish with first stand only**. Die Auswahl steht beim Start fest;
   später auftauchende Stände kommen nicht hinzu. Die Stände werden
   nacheinander aktualisiert. Beim ersten Fehler pausiert der Rollout, ebenso
   bei einer Show-Freigabe. **Pause**, **Resume** und **Stop** steuern ihn.
3. Ein Versuch mit unbekanntem Ausgang sperrt weitere Updates. Erst nachdem
   der Stand nachweislich ausgeschaltet oder isoliert ist, diesen Nachweis
   eintragen und **Record verification and withdraw** wählen.

USB bleibt der Rückweg für einen nicht mehr per WLAN erreichbaren Stand.

## Signierte Firmware für die Bildbibliothek

**Risiko:** Ein Stromausfall während eines Firmware-Updates kann den betroffenen
Stand unbrauchbar machen; eine Rettung per USB kann nötig sein. Automatische
Wiederherstellung nach Stromausfall ist nicht garantiert. Andere Stände spielen
unabhängig weiter. Die Erhaltung von Identität, Netz und Showdaten bei einer
USB-Rettung ist erst nach Hardwareprüfung belegt, nicht vorausgesetzt. Bei
gewöhnlichen Fehlern bleibt der lokale Rollback nach 120 Sekunden vorgesehen,
sofern er möglich ist.

Falls noch kein Firmware-Signaturschlüssel existiert, einmal auf dem
Build-Rechner im Projektverzeichnis (Python-Umgebung aus `requirements.txt`,
esptool 5.6.0) einen eigenen RSA-3072-Schlüssel für ESP-IDF-Signaturen v2
erzeugen. Der Flottenschlüssel bleibt ausschließlich für die Anmeldung der
Stände zuständig.

```sh
umask 077
keys="$HOME/.config/phosphor-phreak"
mkdir -p "$keys"
.venv/bin/python -m espsecure generate-signing-key --version 2 "$keys/firmware-signing.pem"
.venv/bin/python -m espsecure extract-public-key --version 2 \
  --keyfile "$keys/firmware-signing.pem" "$keys/firmware_public.pem"
```

`firmware-signing.pem` separat auf einem verschlüsselten Offline-Datenträger
sichern und die Wiederherstellung prüfen. Den privaten Schlüssel nur lokal
oder im unten beschriebenen geschützten GitHub-Environment verwenden. Nie auf den
VPS, ins Repository, in Build-Artefakte oder Logs kopieren. Verwenden die
Stände schon signierte Firmware, den bestehenden Schlüssel übernehmen:
Ein Wechsel erfordert eine erneute USB-Installation.

Nur `firmware_public.pem` auf dem VPS unter
`/etc/phosphor-phreak/firmware_public.pem` ablegen (für UID 10001 lesbar).
In `.env` `COMPOSE_FILE=compose.yaml:compose.firmware.yaml` ergänzen und den
Manager wie oben neu bereitstellen. Bei Wiederherstellung auch diesen
öffentlichen Schlüssel erneut installieren. Ohne Docker den Dateipfad mit
`MANAGER_FIRMWARE_PUBLIC_KEY` setzen. Fehlt der Schlüssel, bleiben Uploads
gesperrt. Die Datenbank enthält die hochgeladenen Anwendungen.

### GitHub für Firmware-Signaturen einrichten

Der Signaturschlüssel liegt ausschließlich im Environment `firmware-signing`;
ein erforderlicher Reviewer gibt den Signierjob nach dem Build frei
([ADR 0005](docs/adr/0005-sign-firmware-in-a-protected-github-environment.md)).
**Diese Einstellungen vor dem Hinterlegen des Schlüssels vornehmen.**
Ein im Workflow genanntes, noch nicht vorhandenes Environment wird von
GitHub sonst ohne Schutzregeln angelegt. Required Reviewers müssen im
GitHub-Tarif für dieses Repository verfügbar sein (bei öffentlichen
Repositories auch in Free); ohne diese Funktion nur lokal signieren.

1. Unter **Settings → Rules → Rulesets** zwei aktive Tag-Rulesets für `v*`
   anlegen: eines sperrt das Erstellen mit einer eng begrenzten Bypass-Liste
   für Firmware-Verantwortliche; das andere sperrt Ändern und Löschen ohne
   Bypass-Liste. So erlaubt das Recht zum Erstellen nicht auch das Verschieben
   vorhandener Tags. Der
   Firmware-Workflow läuft nur, wenn GitHub den Tag als geschützt meldet
   (`github.ref_protected`), akzeptiert ausschließlich `vMAJOR.MINOR.PATCH`
   und prüft, dass der Commit im Default-Branch liegt.
2. `main` durch erforderliche PR-Reviews und den Statuscheck `tests` schützen,
   direkte und erzwungene Pushes sowie Löschen sperren. Workflow-Änderungen
   unter `.github/workflows/` besonders prüfen. Schreibrechte allein dürfen
   weder zum Erstellen von Firmware-Tags noch zum Umgehen der Freigabe reichen.
3. Unter **Settings → Environments** `firmware-signing` anlegen. Unter
   **Required reviewers** Firmware-Verantwortliche eintragen, Administrator-
   Bypass deaktivieren; bei mehreren Verantwortlichen **Prevent self-review**
   aktivieren. Unter **Deployment branches and tags → Selected branches and
   tags** ausschließlich eine **Tag**-Regel `v*` anlegen, keine Branch-Regel.
4. Nur in diesem Environment hinterlegen, nicht als Repository- oder
   Organization-Secret:
   - **Environment secret** `FIRMWARE_SIGNING_KEY_B64`: der bestehende private
     Schlüssel als eine Base64-Zeile, erzeugt mit
     `base64 -w0 "$keys/firmware-signing.pem"` (unter macOS `base64 -i …`).
   - **Environment variable** `FIRMWARE_PUBLIC_KEY`: der vollständige PEM-Inhalt
     des bereits für Manager und Stände verwendeten `firmware_public.pem`,
     kein Dateipfad.

   Schlüsselwerte nie in die Shell-History, Logs oder Build-Artefakte schreiben
   und keine Actions-Debug-Logs aktivieren. Kein anderer Job darf auf das
   Signier-Environment zugreifen.

Build und Signierung laufen auf getrennten, frischen GitHub-gehosteten
Runnern mit demselben ESP-IDF-Image; keine eigenen, wiederverwendeten Runner
einsetzen. GitHub und seine Runner-Infrastruktur gehören damit zum
Vertrauensbereich. Wer die Schutzregeln ändern oder einen manipulierten
Workflow freigeben kann, kann den Schlüssel auslesen. Ein öffentlicher
Schlüssel auf dem Manager ersetzt diese Schutzregeln nicht.

Für einen Firmware-Release nach erfolgreicher CI einen geschützten Tag wie
`v0.4.0` auf einem geprüften Commit von `main` erstellen. Im Lauf **Firmware
release** baut `firmware-build` zuerst ohne Schlüssel; anschließend unter
**Review deployments** den Job `firmware-sign` freigeben. Vor der Freigabe
Tag, Commit, Workflow und Build prüfen. Die Firmware-Version entspricht dem
Tag ohne `v`. Das Artefakt `firmware-signed` enthält `signed.bin` und
`SHA256SUMS`; für USB zusätzlich `phosphor_phreak.bin` und
`config/sdkconfig.json` aus `firmware-build` **desselben Workflow-Laufs**
herunterladen und zusammen aufbewahren. Nicht die Artefakte des separaten
CI-/Container-Laufs verwenden. Die Aufbewahrungsfrist beträgt 30 Tage.
Bei öffentlichen Repositories können angemeldete Leser auch diese
Artefakte herunterladen; sie enthalten nur unprovisionierte Firmware und
keine Flotten-, WLAN- oder Signaturschlüssel.
Nur `signed.bin` ist für den Upload bestimmt. Den SHA-256-Wert vor dem
Upload prüfen (`sha256sum -c SHA256SUMS`). GitHub Actions veröffentlicht keine
Firmware auf den Ständen; der Firmware-Rollout bleibt manuell im Manager.

### Alternativ lokal bauen und signieren

Die zusätzliche Build-Konfiguration aktiviert die Signaturprüfung bei
Updates ohne Hardware Secure Boot. ESP-IDF verwendet dafür den öffentlichen
Schlüssel im Signaturblock der laufenden, ursprünglich per USB installierten
Anwendung. ESP-IDF und Rust wie unten einrichten, ein frisches
Build-Verzeichnis verwenden und die Versionsnummer anpassen.

```sh
keys="$HOME/.config/phosphor-phreak"
out="$PWD/firmware/build/signed"
idf.py -C firmware -B "$out" -DSDKCONFIG="$out/sdkconfig" \
  -DSDKCONFIG_DEFAULTS="sdkconfig.defaults;sdkconfig.signed" \
  -DIDF_TARGET=esp32c3 -DPROJECT_VER=0.4.0 build
.venv/bin/python -m espsecure sign-data --version 2 \
  --keyfile "$keys/firmware-signing.pem" -o "$out/signed.bin" "$out/phosphor_phreak.bin"
.venv/bin/python -m espsecure verify-signature --version 2 \
  --keyfile "$keys/firmware_public.pem" "$out/signed.bin"
sha256sum "$out/signed.bin"
```

Nur nach erfolgreicher Prüfung **Stands → Firmware images** öffnen,
`signed.bin` wählen und **Validate and upload** drücken. Version und volle
SHA-256 mit dem lokalen Ergebnis vergleichen. Die Grenze von 1.966.080 Bytes
schließt den Signatursektor ein. Dieselbe Datei für alle Stände aufbewahren:
erneutes Signieren ändert den Hash. Auch ein älteres signiertes Netzwerkziel
muss die Wiederherstellungskennung `PP-RECOVERY-PROTOCOL-4` tragen; ohne sie
lehnt der Manager den Upload beziehungsweise ein bereits gespeichertes Ziel ab.
Der Manager prüft sie in einem Anwendungssegment, der Stand im signierten
Image. Die Kennung ist eine Zusicherung des Build-Verantwortlichen, kein
Beweis für korrektes Verhalten.
Ein Upload startet kein Update. **Delete image** entfernt
ungenutzte Dateien; die Identität bleibt für die Historie erhalten.
Der Build allein rüstet vorhandene Stände nicht nach.

### Jeden Stand vor Netzwerk-Updates per USB aufrüsten oder retten

Nur für bereits eingerichtete ESP32-C3 mit der unveränderten
Stage-1-Partitionstabelle (`firmware/partitions.csv`) und Rollback-Bootloader.
**Auch ein bereits über USB installierter älterer Updater muss einmalig auf
diesen recovery-fähigen Build aufgerüstet werden.** Die Wiederherstellung nach
einem Rollback läuft in der bisherigen Firmware; alte Builds können den neuen
Zustand nicht nachträglich verstehen. Der Manager benötigt auf dem laufenden
Stand Updater-Protokoll 4 **und** die Meldung `restore_rescue: 1`; frühere
Updater-4-Builds ohne diese Erweiterung benötigen ebenfalls den USB-Schritt.
Dies ist eine Standfähigkeit und nicht die Image-Kennung oben. Vor der Aufrüstung den Manager mit
dieser Prüfung bereitstellen und alte Manager abschalten: Ein alter Manager
kann die neue Sperre nicht durchsetzen. Erst nach dieser Aufrüstung und einer
erfolgreichen Prüfung eines einzelnen Teststands Netzwerk-Updates einsetzen.
Vor der Bestätigung muss auch das gestartete Ziel Updater 4 und
`restore_rescue: 1` melden. Meldet es das nicht, wird es nicht bestätigt.
Zuerst einen einzelnen Teststand wählen. MAC, Standnummer, laufende Release
und Helligkeit festhalten. Einen bekannten funktionierenden signierten
Build samt `config/sdkconfig.json`, `phosphor_phreak.bin`, `signed.bin`,
SHA-256 und zugehörigem öffentlichen Schlüssel zur Rettung aufbewahren.

1. Wie oben frisch bauen, signieren und prüfen oder die geprüften Dateien
   aus demselben GitHub-Workflow-Lauf in einem Verzeichnis (`$out`) zusammenführen.
   Den öffentlichen Schlüssel aus der eigenen gesicherten Quelle nehmen.
   Nur den gewünschten Stand anschließen, Port prüfen und aus dem
   Projektverzeichnis ausführen:

   ```sh
   .venv/bin/python -m firmware.upgrade --build "$out" \
     --public-key "$keys/firmware_public.pem" --port /dev/ttyACM0
   ```

   Das Skript prüft Profil, Build und Signatur vor dem ersten USB-Zugriff. Es
   verlangt zusätzlich die gesonderte Image-Kennung
   `PP-USB-RECOVERY-PROTOCOL-4` für den USB-Marker; sie ist weder die OTA-
   Image-Kennung noch die gemeldete Updater-Fähigkeit des laufenden Stands.
   Es schreibt zuerst einen an den signierten Image-Hash und eine einmalige
   Installationskennung gebundenen
   Wiederherstellungsmarker in den freien Sektor 0x12000, dann die signierte
   Anwendung einschließlich öffentlichem Schlüssel
   nach `ota_0` (0x20000) und setzt die Bootauswahl zurück (0xf000–0x10fff).
    Bootloader, Partitionstabelle, Identität, Testnetz, Release und Einstellungen
    sowie `ota_1` werden nicht gezielt überschrieben; ihre Erhaltung ist ohne
    Hardwareprüfung nicht garantiert. Nach erfolgreichem USB-Start und Prüfung von
   Hash und initialer Bootauswahl (leer oder vom Bootloader als gültiges `ota_0`
   eingetragen) löscht die Firmware ausschließlich `fw_trial` und `ota_seed`
   aus NVS und speichert eine Installationsquittung `usb_done`, bevor sie den
   Marker verbraucht. Ein unterbrochener Marker-Schreibvorgang wird anhand der
   Quittung fortgesetzt, ohne einen späteren Trial erneut zu löschen. Bereits
   teilweise verbrauchte Marker des vorigen Installers werden ebenfalls ohne
   erneutes Löschen zu Ende verarbeitet. Ein zuvor unbekannter Manager-Rollout muss weiterhin
   ausdrücklich behandelt werden. Keine Manager-Anmeldung,
   keine eFuses, kein Hardware Secure Boot. Kein `erase-flash`, `idf.py flash`
   oder `provision.py` verwenden: das Zwischenprodukt ist unsigniert.
2. Version und SHA-256 abgleichen. Nach Reset im USB-Log bei 115200 Baud
   `Running application signature verified` prüfen. Ohne Netz gespeicherte
   Show und Helligkeit prüfen, dann am Reiserouter in **Stands** dieselbe MAC,
   Standnummer, Release, Testnetz und neue Version bestätigen. BOOT-Hotspot
   separat testen. Ergebnisse für Ticket 11 festhalten. Der signierte Build
   unterstützt anschließend Firmware-Rollouts über den Manager; sie sind
   unabhängig von diesem USB-Rettungsvorgang.
3. Bei Abbruch, falschem Build oder fehlgeschlagener Prüfung den Stand
   isolieren. BOOT halten, Reset kurz drücken, BOOT loslassen, Port erneut
   prüfen und denselben Befehl mit einem gesicherten recovery-fähigen Build und
   passendem öffentlichen Schlüssel wiederholen. Ein älteres inkompatibles Image
   kann nicht per OTA installiert werden; der mitgelieferte USB-Upgrader lehnt
   es ebenfalls ab. Ein anderer USB-Rettungsweg müsste vor einem solchen
   Downgrade gesondert entwickelt und auf Hardware geprüft werden; für ihn gibt
   es hier keine Zusage zur Erhaltung von Identität oder gespeicherten Daten.
   Danach normal zurücksetzen und
   Schritt 2 wiederholen. USB setzt die Bootauswahl zurück; für diesen
   Vorgang gibt es keinen automatischen Rücksprung zur vorigen Anwendung.
   Lässt sich die bisherige Anwendung bei einem unterbrochenen Rollback nicht
   verifizieren, bleibt das Update gesperrt; den Stand isoliert per USB retten.
    Ein Reset während der noch nicht dauerhaft gespeicherten Bestätigung soll
    vorsichtshalber ebenfalls einen Rollback auslösen, sofern möglich, auch wenn
    der neue Slot schon als gültig markiert wurde. Der Erfolg ist nicht garantiert.
   Nach einer fehlgeschlagenen oder abgelaufenen Schaltfreigabe versucht der
   Stand, die bisherige Bootauswahl wiederherzustellen, und startet nicht
   selbständig in das Versuchsziel neu. Bootet bei einem Stromausfall während
   der Wiederherstellung dennoch das Versuchsziel, soll es den verifizierten
   bisherigen Slot erneut auswählen; bootet der bisherige Slot ohne gültigen
   Selektor, soll er diesen neu anlegen. Diese Abläufe sind bislang nur mit
   einem IDF-Quellcode-gestützten Flash-Modell für Unterbrechungen an
   Schreibpräfixen getestet, nicht an Hardware oder bei beliebiger Flash-Korruption.
   Wenn NVS oder Flash diese Wiederherstellung dauerhaft
   verweigert, kann die Bootauswahl ungewiss bleiben: Stand isolieren und per
   USB retten; ein Stromausfall in diesem Zustand ist nicht softwareseitig
   auszuschließen.

## Show-Firmware per USB einrichten

### Im Manager

Im Manager aus dem Container-Image **Stands → USB setup** in Chrome oder Edge
über HTTPS öffnen (lokal geht auch `localhost`). Ein Image wählen: die
Standard-Firmware des Images (unsigniert) oder ein signiertes Image aus der
Bibliothek mit USB-Wiederherstellung. Eine lokale `signed.bin` lädt das Feld
darunter zuerst in die Bibliothek, wo der Manager sie prüft. Einen
ESP32-C3-Stand mit 4 MB Flash anschließen und **Choose USB port and write**
wählen. Der Browser liest den Stand und zeigt vor dem Schreiben, was er tut:

- **USB upgrade**: Ein eingerichteter Stand erhält ein signiertes Image und
  behält Standnummer, Testnetz und gespeicherte Show (wie
  `python -m firmware.upgrade`). Der Manager muss für diese MAC dieselbe
  Standnummer führen.
- **USB setup** in allen anderen Fällen, auch mit eingetragener Nummer: Der
  Stand wird beim Manager registriert und erhält einen neuen
  Identitätsdatensatz. Ohne Nummer behält ein bekannter Stand seine
  Standnummer, ein neuer erhält die kleinste freie. Für einen Ersatzstand die
  Nummer des defekten Stands eintragen und **Take this number from the stand
  that has it** ankreuzen (wie `--number` und `--replace`).

Ein Stand mit signierter Firmware erhält nie die unsignierte Standard-Firmware.
Hardwaregesicherte Stände und fremde Partitionslayouts werden abgelehnt.
Gehört der Stand zu einem laufenden Firmware-Rollout, warnt der Browser.
Danach den Streifen kontrollieren und nach einem USB setup den Aufkleber mit
der angezeigten Standnummer anbringen. Falls der Browser beim Verbinden
scheitert, BOOT halten, Reset kurz drücken und den Port erneut auswählen.

Optional SSID und WPA2-Passwort des Testnetzes angeben; nur ein USB setup
schreibt sie. Leer gelassen bleibt das gespeicherte Testnetz erhalten.

Der Browser schreibt, was der Manager liefert, und prüft Signaturen nicht
selbst (ADR 0004). Wer ein Image unabhängig vom Manager gegen den eigenen
öffentlichen Schlüssel prüfen will, nutzt den USB-Upgrader auf der
Kommandozeile.

Signierte Images über den Browser erst bei der Veranstaltung verwenden, wenn
alle Punkte je an einem Stand geprüft sind. Bis dahin bleibt der USB-Upgrader
der Weg für signierte Stände:

- [ ] USB setup mit signiertem Image an einem leeren Stand: startet, meldet
      sich beim Manager, zeigt seine Nummer; ein späteres Netzwerk-Update wird
      geprüft.
- [ ] USB upgrade unsigniert → signiert: Standnummer, Testnetz und
      gespeicherte Show bleiben, die Wiederherstellungsmarke wird verbraucht.
- [ ] USB upgrade signiert → signiert, auch auf ein älteres Image mit
      USB-Wiederherstellung.
- [ ] Ablehnungen: signiert → unsigniert, eine Standnummer, die der Manager
      anders führt, und ein fremdes Layout.

### Auf der Kommandozeile

Voraussetzung: aktiviertes ESP-IDF-Build-Environment für ESP32-C3 (zuletzt
geprüft mit ESP-IDF 5.5.6; `idf.py --version` zeigt die aktive Version),
Rust mit `rustup target add riscv32imc-unknown-none-elf` sowie die
Python-Umgebung aus `requirements.txt` (`.venv`, mit esptool). Der Build geht
von 4 MB Flash und einem SK6812-Streifen mit zwölf GRBW-Pixeln an GPIO3 aus.
Diese Annahmen am ersten Board prüfen.

1. `idf.py -C firmware set-target esp32c3`, dann
   `idf.py -C firmware -DPROJECT_VER=0.4.0 build`. Ein Build passt für alle
   Stände und enthält kein Geheimnis.
2. Stand per USB anschließen und
   `.venv/bin/python firmware/provision.py` starten. Das Skript liest die MAC,
   meldet den Stand beim **Manager** an (Basicauth-Benutzer `operator`,
   Passwort aus `MANAGER_PASSWORD` oder einmalig abgefragt und nie
   gespeichert), erhält **Standnummer** und Standschlüssel und schreibt
   Firmware und Identitätsdatensatz (0x11000) in einem esptool-Lauf. NVS mit
   Show, Testnetz und Helligkeit bleibt erhalten. Ist der Manager nicht
   erreichbar, wird nichts geflasht.
3. Das Skript meldet „Stand N: check the strip, put the sticker on“. Den
   Aufkleber mit der Standnummer anbringen.

Optionen: `--loop` für mehrere Stände nacheinander (Passwort nur einmal),
`--number N` für eine bestimmte Standnummer, `--replace` zusammen mit
`--number`, um die Standnummer von einem anderen Stand zu übernehmen,
`--port` und `--manager` (Standard `https://manager.phosphor-phreak.de`).
Ein bekannter Stand behält seine Standnummer.

### Testnetz per USB einstellen

Mit `.venv/bin/python firmware/provision.py --wifi` fragt das Skript einmal
nach SSID (1–32 UTF-8-Bytes) und verdeckt nach dem WPA2-Passwort (8–63
UTF-8-Bytes). Mit `--loop` gelten beide Angaben für alle Stände des Laufs.
Die Zugangsdaten gehen nur per USB an den Stand. Beim ersten Start ersetzt
er das gespeicherte Testnetz **ohne Verbindungsprüfung**, auch wenn nur
`40C3` erreichbar ist. Ohne `--wifi` bleibt das Testnetz erhalten.
`40C3` hat weiterhin Vorrang. Das Testnetz lässt sich später per BOOT-Hotspot
ändern.

### Testnetz einstellen (BOOT-Hotspot)

Ein Stand verbindet sich mit `40C3`, wenn er es sieht, sonst mit seinem
gespeicherten **Testnetz** (WPA2-Personal), etwa dem Reiserouter. So stellt
man das Testnetz ein:

1. Nach normalem Start **BOOT** etwa vier Sekunden halten und loslassen,
   ohne RESET zu drücken. Nur diese Geste öffnet den Hotspot. Während eine
   Firmware zur Probe läuft, wirkt sie nicht.
2. Der Stand startet neu und öffnet den Einrichtungs-Hotspot. Die Show
   stoppt, der Streifen zeigt dauerhaft die **Standnummer**.
3. Name und Passwort des Hotspots stehen im **Manager** im Reiter **Stands**
   unter **Details** (*Setup hotspot*, *Hotspot password*). Das Passwort
   leitet der Stand aus seinem Standschlüssel ab; ohne gültigen
   Identitätsdatensatz öffnet er keinen Hotspot.
4. Mit dem Hotspot verbinden, **http://192.168.4.1/** öffnen, Netzname und
   Passwort des Testnetzes eingeben und speichern. Der Stand startet neu.
   Sobald er im Testnetz eine Adresse bekommt, behält er die Einstellungen;
   bis dahin bringt ein Neustart die vorherigen zurück. Ohne Eingabe startet
   er nach zehn Minuten neu.

Der Hotspot hält überall die Regeln der Venue für eigene Access Points ein:
Kanal 1, 5 oder 9 (der am wenigsten belegte) mit 20 MHz, kein 802.11b,
mindestens 12 Mbit/s, etwa 6 dBm und eine SSID, die mit `Phosphor-` beginnt.
Den Hotspot nur abseits der Venue öffnen.

## Abnahme und Tests

Abnahme mit drei Ständen: alle vier Farbkanäle einzeln prüfen. Den lila
Puls auf A-B-C spielen, C nach links versetzen und den neuen Raumplan
freigeben. Bei abgeschaltetem Laptop und Reiserouter muss die Reihenfolge
C-A-B erhalten bleiben. Ein Firmware-Update einmal real durchführen. Beim
Veranstaltungsaufbau auch einen harten Farbwechsel am entferntesten Platz
prüfen. Softwaretests ersetzen diesen Funk- und Hardwaretest nicht.

Lokale Tests (C-Compiler und die Python-Umgebung aus `requirements.txt`):
`sh editor/build-engine.sh && .venv/bin/python -m unittest discover -s tests`
oder `just test`.

Den Manager aus dem Checkout starten (Datenbank und Flottenschlüssel als
Hex-Datei angeben):

```sh
MANAGER_DATABASE=manager.sqlite3 MANAGER_FLEET_KEY=fleet.key \
  PYTHONPATH=editor .venv/bin/uvicorn --factory manager.app:create_app --workers 1
```

Die Vorschau im Reiter **Timeline** braucht dafür `sh manager/build-wasm.sh`,
das Panel **USB setup** die Dateien, die nur das Container-Image baut.

Optionale Browser-Tests mit Chromium in der Projektumgebung aus
`requirements.txt`. Beide Skripte starten einen temporären Manager auf
localhost mit synthetischen Ständen; für die Laufzeit ist Playwright nicht nötig.

```sh
.venv/bin/python -m pip install playwright==1.66.1
.venv/bin/python -m playwright install chromium
.venv/bin/python tests/browser_device_test_retry.py
.venv/bin/python tests/browser_firmware_download.py
```

## Ältere Firmware (vor 0.4.0)

Firmware vor 0.4.0 kennt den Manager nicht. Sie erhält Freigaben und
Firmware-Updates vom Linux-Editor im Wartungs-WLAN, und die Stände halten
sich per ESP-NOW im Takt. Shows mit mehr als 35 Plätzen benötigen dort auf
allen Teilnehmern Firmware ab 0.3.2. Für den Betrieb mit dem Manager jeden
Stand per USB auf 0.4.0 oder neuer bringen
(siehe [Show-Firmware per USB einrichten](#show-firmware-per-usb-einrichten)).

### Einrichtungs-Hotspot und `enroll.py`

Firmware vor `firmware/provision.py` öffnet ihren Einrichtungs-Hotspot mit
BOOT (etwa fünf Sekunden) oder automatisch, wenn sie ohne freigegebene Show
beim Start innerhalb von 45 Sekunden keine IP erhält. Ab 0.3.1 verwenden
Hotspot und DHCP-Hostname denselben Namen. Firmware 0.3.2 kombiniert 64
Farbnamen mit 64 Lichtmotiven, z. B. `Phosphor-Berry-Bolt-2D9588`. Beim Update
von 0.3.1 können sich die Wörter ändern; MAC, Zuordnung und Hotspot-Passwort
bleiben gleich. Auf ihrer Einrichtungsseite werden zusätzlich der feste
2,4-GHz-Kanal (1–11) und nach einem Fehlversuch erneut der Hotspot angezeigt.

Für mehrere Stände kann ein Linux-Rechner mit NetworkManager die Einrichtung
übernehmen. Den Namen der WLAN-Schnittstelle mit `nmcli device status` ablesen.
Auf dem Rechner mit dem Flottenschlüssel den Helfer einmal pro Zielnetz starten:

```sh
python3 firmware/enroll.py --interface wlp1s0 --key fleet.key \
    --ssid 'Show WLAN' --channel 6
```

Das Passwort des Zielnetzes wird einmal verdeckt abgefragt. Der Helfer sucht
nach Einrichtungs-Hotspots mit Gerätenamen (ab 0.3.1), verbindet sich mit dem
standbezogenen WPA2-Passwort und sendet die Einstellungen. Dabei wird die
gewählte WLAN-Verbindung kurz unterbrochen und danach wiederhergestellt.
Für ununterbrochene Flottensteuerung einen zweiten WLAN-Adapter verwenden.
Bei Scanfehlern sucht der Helfer weiter. Scheitert die Verbindung vor dem
Senden, versucht er es nach 30 Sekunden erneut. Nach der Übermittlung
wartet er, bis der Hotspot verschwindet und wieder erscheint, auch wenn
die Antwort ausbleibt. Dann versucht er es nach frühestens 45 Sekunden
ein zweites Mal. Bei ausdrücklicher Ablehnung entfällt das Warten auf das
Verschwinden. Pro Stand gibt es höchstens zwei Übermittlungen je Lauf.
Mit Strg+C beenden; zum erneuten
Versuch oder Wechsel des Zielnetzes neu starten. Bereits verbundene Stände
zuerst mit BOOT in den Einrichtungsmodus versetzen. Die Bestätigung der
Einrichtungsseite belegt die Übermittlung; den Beitritt im Editor-Reiter
**Fleet** auf dem Zielnetz prüfen.

### Show mit dem Editor freigeben

1. Im Reiter **Fleet** mit **Open fleet key…** den Schlüssel öffnen.
   Geräte melden sich etwa einmal je Sekunde. Platznummer und Stand auswählen.
   **Identify** lässt den Stand blinken. **Assign to place** weist ihm den
   Platz zu. Auf dieselbe Weise kann ein Ersatzgerät einen Platz
   übernehmen. Nach einem Umbau das Projekt speichern.
2. **Test on stand** spielt die aktuelle Timeline ausschließlich auf dem
   ausgewählten Gerät ab. **End test** kehrt zur Freigabe zurück, spätestens
   nach zwei Minuten endet der Test auch ohne Editor.
3. **Review release…** zeigt die Plätze, zugewiesenen Geräte und ihre
   Erreichbarkeit. Nach der Bestätigung überträgt der Editor das vollständige
   Paket auf alle erreichbaren vorgesehenen Geräte. Ohne Bestätigung der gespeicherten
   Fassung erfolgt keine Aktivierung. Fehlende zugewiesene Geräte für diese
   Freigabe ausdrücklich überspringen. Ändert sich die Gruppe vor der
   Aktivierung, die Ziele erneut prüfen. Mehrgeräte-Shows benötigen mindestens
   zwei erreichbare Teilnehmer. Eine Einzelgeräte-Show darf alleine starten.
   Bricht die Verbindung während der Aktivierung ab, den tatsächlichen
   Versionsstand prüfen; ein bereits freigegebenes Paket kann sich verbreiten.
4. Die Übertragungsbestätigungen und die aktuellen Wiedergabemeldungen
   getrennt prüfen. Änderungen am Entwurf unterbrechen die Wiedergabe nicht.
   **Restore previous release** gibt die vorherige lokal gespeicherte Fassung
   mit ihren damaligen Zuweisungen unter einer neuen Versionsnummer frei.
   Der aktuelle Entwurf bleibt erhalten.
5. **Apply brightness** sendet die Helligkeit an den gewählten Teilnehmer;
   der Wert wird auf diesem Gerät gespeichert. Anschließend dürfen
   Editor und Accesspoint abgeschaltet werden.

Ein Stand mit gespeicherter Show startet sie beim Kaltstart am Anfang und
spielt bei Funklücken lokal weiter. Diese Stände erhalten Freigaben nur
direkt vom Editor.

### Firmware-OTA mit dem Editor

Im Wartungs-WLAN unter **Fleet** den Flottenschlüssel öffnen und im Hauptmenü
**Maintenance…** wählen. Mit **Choose image…** das reine App-Image
`firmware/build/phosphor_phreak.bin` öffnen. Mit **Test firmware…** das
Image zuerst auf einem Stand prüfen, der die freigegebene Show abspielt.
Eine im Build-Verzeichnis gespeicherte ältere Versionsnummer mit
`idf.py -C firmware -DPROJECT_VER=… build` überschreiben. Der Editor wartet
auf eine neue Boot-ID, den erwarteten Firmware-Build und die Rückkehr zur
freigegebenen Show. Erst dann bestätigt er den neuen OTA-Slot. Bleibt diese
Bestätigung aus und existiert ein gültiger vorheriger Slot, startet das Gerät
nach zwei Minuten wieder mit der alten Firmware.
**Roll out firmware…** erlaubt anschließend dasselbe Image für die weiteren
Geräte, nacheinander. Beim ersten Fehler stoppt die Verteilung.

## ESPHome als Hardware-Referenz

Die folgenden Schritte betreffen die separate ESPHome-Referenz mit lokalem
Regenbogen. Sie implementiert das Show-Protokoll des Editors nicht.

Alle 35 Geräte verwenden dieselbe Firmware. Beim Start hängt jedes Gerät die letzten sechs Stellen seiner WLAN-MAC an den Namen an, z. B. `aufsteller-a1b2c3`. Ein Rechner mit ESPHome schiebt Updates ins lokale Netz; Home Assistant und Internetzugang am Veranstaltungsort sind dafür nicht nötig. Der erste Build benötigt Internet.

### Ein Gerät per USB einrichten

Die Firmware verwendet das ESPHome-Profil `nologo_esp32c3_super_mini` für den ESP32-C3 Super Mini und geht von **4 MB Flash** aus. GPIO3 steuert den Dateneingang (DIN) eines Streifens mit zwölf SK6812-RGBW-Pixeln. Beim Start läuft ein Regenbogen mit 25 % Helligkeit. Als Kanalreihenfolge ist `GRBW` eingestellt.

Im Projektordner (Linux/macOS, Python 3.13):

```sh
python3.13 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp -n secrets.example.yaml secrets.yaml
```

In `secrets.yaml` SSID und Passwort des 2,4-GHz-WLANs und ein eigenes zufälliges OTA-Passwort eintragen. Diese Datei für spätere Builds aufbewahren. Der Update-Rechner muss die Geräte erreichen können; bei einem Gäste-WLAN die Client-Isolation prüfen.

```sh
esphome run aufsteller.yaml --device /dev/ttyACM0
```

Den Port durch den tatsächlichen USB-Port ersetzen. Im seriellen Log die WLAN-IP ablesen, im Router den DHCP-Namen prüfen und den Namen auf dem Aufsteller notieren. `Strg+C` beendet die Loganzeige, das Gerät läuft weiter.

### OTA nachweisen

1. In `aufsteller.yaml` die Projektversion von `0.1.0` auf `0.1.1` setzen. USB für die Loganzeige eingesteckt lassen.
2. Per WLAN aktualisieren, dabei ausdrücklich die Geräteadresse angeben:

   ```sh
   esphome compile aufsteller.yaml
   esphome upload aufsteller.yaml --device aufsteller-a1b2c3.local
   ```

3. Mit `esphome logs aufsteller.yaml --device /dev/ttyACM0` das serielle Log öffnen und kurz Reset drücken. Projektversion `0.1.1` und erneute WLAN-Verbindung prüfen. Erst dann die restlichen Geräte einrichten. Falls `.local` nicht aufgelöst wird, die IP aus dem Router verwenden.

### Weitere Versionen verteilen

Zuerst ein Testgerät wie oben aktualisieren und die Funktion prüfen. Für die anderen Geräte `flotte.example.txt` nach `flotte.txt` kopieren und je Zeile einen Hostnamen oder eine reservierte DHCP-IP eintragen. Dann mit aktivierter Python-Umgebung:

```sh
bash rollout.sh flotte.txt
```

Das Skript baut einmal und lädt nacheinander hoch. Beim ersten Uploadfehler stoppt es. Schon aktualisierte Geräte bleiben auf der neuen Version. Für den nächsten Versuch eine Liste der ausstehenden Geräte übergeben. Eine erfolgreiche Übertragung bestätigt noch nicht die Funktion der neuen Version.

Den USB-Anschluss am Gehäuse zugänglich lassen: Der ESPHome-Safe-Mode hilft bei wiederholten Fehlstarts, falsche WLAN-Zugangsdaten können aber einen erneuten USB-Flash erfordern.
