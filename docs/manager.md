# Manager auf dem VPS

Der **Manager** läuft als Container hinter dem vorhandenen Traefik im
externen Netz `proxy-net`, ohne eigene Host-Ports. Die Datenbank liegt im
benannten Volume `manager-data`. Traefik schützt `/admin` und die Operator-API
mit Basic Auth. Öffentlich sind `GET` und `HEAD` auf `/`, `/api/public/live`, `/api/public/map`,
`/favicon.svg`, `/static/engine.wasm`, die beiden Schriftdateien und die Dateien
unter `/static/ui/assets/`. Die Stände signieren ihre Abfragen unter `/stand/`
selbst. Für `POST /api/ci/firmware-bundles` prüft der Manager einen eigenen
Bearer-Token.

## VPS einrichten

Führe die Befehle im Projektverzeichnis aus. Bei einem Umzug auf einen
neuen VPS [stelle den vorhandenen Schlüssel wieder her](#wiederherstellung).

1. Erzeuge den Flottenschlüssel einmalig außerhalb des Repositorys.
   Reserviere UID 10001 auf dem VPS für den Container.

   ```sh
   sudo install -d -m 0700 /etc/phosphor-phreak
   sudo sh -c 'umask 077; set -C; openssl rand -hex 32 > /etc/phosphor-phreak/fleet.key'
   sudo chown 10001:10001 /etc/phosphor-phreak/fleet.key
   ```

   Der Container liest den Schlüssel als Docker-Secret `/run/secrets/fleet_key`.
   Ohne ihn können sich die vorhandenen Stände nicht mehr anmelden.
   Nimm ihn in jede [Sicherung](#sicherung) auf.
2. `.env.example` nach `.env` neben `compose.yaml` kopieren (nicht in Git).
   Den TLS-Entrypoint und den Cert-Resolver aus den Traefik-Labels eines
   funktionierenden Nachbardienstes übernehmen. Der Resolver muss
   RSA-Zertifikate ausstellen (`keyType`, Standard `RSA4096`), damit die
   Kette bei ISRG Root X1 endet. Die Passwortzeile mit
   `htpasswd -nB operator` (Paket `apache2-utils`) erzeugen und in einfachen
   Anführungszeichen als `MANAGER_HTPASSWD` eintragen.
3. DNS: A- und AAAA-Eintrag für `manager.phosphor-phreak.de` auf den VPS.

## Image beziehen und starten

Der VPS lädt das Manager-Image mit der Timeline-Vorschau aus der GitHub
Container Registry unter `ghcr.io/ctreffos/phosphor-phreak`.
Das Image enthält die Weboberfläche, Schriften, WebAssembly-Vorschau und
`esptool.js`. Der Build braucht weder ESP-IDF noch ein Firmware-Bundle.
GitHub Actions baut und startet das Image auf Pull Requests (auch aus Forks)
ohne Registry-Login oder Release-Schlüssel. Der Test importiert ein Test-Bundle
und prüft dessen Dateien nach einem Containerwechsel mit demselben Datenvolume.
Der Default-Branch `main`
veröffentlicht `latest` und den vollen Commit-SHA; Git-Tags veröffentlichen
`git-<tag-slug>` und den Commit-SHA. Die Slugs bleiben wie bisher
kleingeschrieben, mit Bindestrichen statt Sonderzeichen und auf 63 Zeichen
begrenzt; `v0.4.0` wird also `git-v0-4-0`. Der Image-Job veröffentlicht erst
nach erfolgreichen Tests. Er nutzt Docker Buildx auf frischen
GitHub-gehosteten Ubuntu-Runnern.

Der Manager startet mit leerer Bibliothek. Für **USB setup** und **USB upgrade**
den öffentlichen Prüfschlüssel einrichten und ein [signiertes Bundle
importieren](firmware.md#firmware-bundle-importieren). Beim Containerwechsel
das Volume `manager-data` beibehalten: Die Datenbank enthält auch die
Installationsdateien und wird mit ihnen gesichert.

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
Manager-Image ersetzt keine importierten Bundles. Neue Firmware vor weiteren
Einrichtungen an einem Stand prüfen.

## Automatisch mit Watchtower aktualisieren

Nach erfolgreicher Veröffentlichung von `latest` auf `main` ruft der
CI-Job `watchtower-update` die Watchtower-API auf wasp auf. Er läuft nur im
Upstream-Repository `CTreffOS/phosphor-phreak`, nicht für Pull Requests,
Forks oder Git-Tags. Der Aufruf filtert auf das Image
`ghcr.io/ctreffos/phosphor-phreak`; andere Images werden nicht angefordert.

Einmalig im Upstream-Repository unter **Settings → Secrets and variables →
Actions → New repository secret** `WATCHTOWER_TOKEN` hinterlegen. Der Wert
ist der Bearer-Token der Watchtower-HTTP-API, nicht der GHCR-Pull-Token und
nicht der Firmware-Signaturschlüssel. Unter **Variables → New repository
variable** außerdem `WATCHTOWER_UPDATE_URI` mit der vollständigen Update-URL
samt Image-Filter anlegen, etwa
`https://watchtower-wasp.sxda.io/v1/update?image=ghcr.io/ctreffos/phosphor-phreak`.
Der Endpoint muss für GitHub-gehostete Runner erreichbar sein und den
Image-Filter unterstützen.

Auf dem VPS muss der Manager `ghcr.io/ctreffos/phosphor-phreak:latest`
verwenden und von Watchtower zur Aktualisierung ausgewählt sein (bei
`--label-enable` mit `com.centurylinklabs.watchtower.enable: "true"`).
Bei privaten Images braucht Watchtower außerdem eigene Registry-
Zugangsdaten. Änderungen an Compose-Konfiguration oder Labels einmalig
mit `docker compose up -d` anwenden; der API-Aufruf ersetzt das nicht.

Fehlen API-Token oder Update-URL oder schlägt der HTTP-Aufruf fehl, wird der
CI-Job rot; das veröffentlichte Image bleibt verfügbar. Ein erfolgreicher Aufruf
bestätigt die HTTP-Anfrage, nicht die Betriebsbereitschaft des Managers.
Den Erfolg in Watchtower und am Manager prüfen. Ein Firmware-Rollout wird
dadurch nicht gestartet. Für die Veranstaltung weiter einen geprüften
Commit-SHA oder Release-Tag statt `latest` verwenden.

## Von GitLab zu GitHub wechseln

1. Vor dem ersten Firmware-Tag die Schutzregeln und die Signierumgebung
   [für GitHub](firmware.md#github-für-firmware-signaturen-einrichten) anlegen. Es ist kein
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
    Zuvor [Bundle-Upload und Repository-Schutzregeln](firmware.md#github-für-firmware-signaturen-einrichten)
    einrichten. Der Lauf **Firmware release** signiert und liefert automatisch,
    ohne zusätzliche manuelle Freigabe. Erst nach erfolgreicher Prüfung die
    alten CI-Zugangsdaten entfernen.

Bei Fehlern den notierten alten `MANAGER_IMAGE`-Wert wieder einsetzen und
`docker compose pull && docker compose up -d` ausführen. Alte Registry-Images
und deren Lesezugang bis zum erfolgreichen Cutover behalten; diese Migration
löscht weder Registry noch Repository oder Schlüssel auf GitLab. Für einen
CI-Rückweg lässt sich die bisherige `.gitlab-ci.yml` aus der Git-Historie
wiederherstellen; ihre alten Schutzregeln und Runner müssen noch bestehen.
Lokal bauen und signieren bleibt ebenfalls möglich. Erst nach erfolgreicher
Prüfung die alten GitLab-CI-Secrets und Runner-Zuordnungen entfernen.

## Sicherung

Sichere vor und während der Veranstaltung die Datenbank und den
Flottenschlüssel auf dem Laptop. Der Manager kann dabei weiterlaufen.
Ersetze `vps` und `phosphor-phreak` durch deinen SSH-Host und den Pfad zum
Projekt. Der SSH-Benutzer braucht Docker-Rechte.

```sh
f=$(mktemp manager-$(date +%F-%H%M%S)-XXXXXX.tar) &&
  if ssh vps 'cd phosphor-phreak && docker compose exec -T manager python -m manager.backup' > "$f" &&
     tar tvf "$f"; then
    echo "$f"
  else
    rm -f "$f"
    echo "Sicherung fehlgeschlagen" >&2
    false
  fi
```

Prüfe, dass das Archiv `manager.sqlite3` und `fleet_key` enthält.
Bewahre es außerhalb von Git und Cloud-Speichern auf.

## Wiederherstellung

Dieses Verfahren ist mit Docker noch nicht erprobt. Es setzt einen neuen
VPS mit leerem Datenvolume voraus. Starte den Manager erst nach dem Import.

1. Richte auf dem VPS `.env`, DNS und Registry-Zugang wie oben ein.
   Lege mit `sudo install -d -m 0700 /etc/phosphor-phreak` das Verzeichnis
   an. Erzeuge keinen neuen Flottenschlüssel. Für signierte Firmware musst
   du auch den [öffentlichen Schlüssel](firmware.md) wieder installieren.
2. Setze auf dem Laptop `f` auf den Pfad zum geprüften Archiv. Übertrage
   zuerst den Schlüssel, dann die Datenbank. Die SSH-Verbindung muss
   `sudo` ohne Passwortabfrage erlauben. Brich bei einem Fehler ab.

   ```sh
   tar xOf "$f" fleet_key |
     ssh vps "sudo sh -c 'umask 077; set -C; cat > /etc/phosphor-phreak/fleet.key' && sudo chown 10001:10001 /etc/phosphor-phreak/fleet.key"
   tar xOf "$f" manager.sqlite3 |
     ssh vps 'cd phosphor-phreak && docker compose pull && docker compose run --rm -T manager sh -c "cat > /data/manager.sqlite3"'
   ```

3. Der Container schreibt die Datenbank als UID 10001. Starte auf dem VPS
   im Projektverzeichnis den Manager mit `docker compose up -d`.

## Vor dem ersten Einsatz prüfen

- [ ] `dig +short A manager.phosphor-phreak.de` und `… AAAA …` zeigen beide
      auf den VPS. Die Stände laufen im Veranstaltungsnetz oft nur mit IPv6.
- [ ] Die Stände prüfen Hostnamen und Zertifikat gegen ISRG Root X1 und
      Root YR. Prüfe die RSA-Zertifikatskette bis ISRG Root X1:
      `openssl s_client -connect manager.phosphor-phreak.de:443 -servername manager.phosphor-phreak.de -showcerts </dev/null`
      zeigt einen RSA-Schlüssel (`Server public key is 2048 bit` oder
      `4096 bit`, kein `ECDSA`), und das letzte `i:` der Kette lautet
      `ISRG Root X1`. Steht dort eine neuere Let's-Encrypt-Wurzel, prüfen, ob
      die Firmware sie eingebettet hat (Root YR).
- [ ] chrony läuft auf dem VPS und ist synchron (`chronyc tracking`,
      `Leap status : Normal`). Die Uhr des Managers ist die Uhr der Show.
- [ ] Die Live-Ansicht unter `/` lädt ohne Anmeldung. Sie zeigt die laufende
      Show mit den Positionen der eingeplanten Ständer. `/admin` und die
      Operator-API verlangen Basic Auth:
      `curl -s -o /dev/null -w '%{http_code}\n' https://manager.phosphor-phreak.de/api/draft`
      ergibt `401`, und
      `curl -s -X POST -d '{}' https://manager.phosphor-phreak.de/stand/v1/poll`
       ergibt `{"error":"malformed poll"}` vom Manager, nicht `401`.
- [ ] `POST /api/ci/firmware-bundles` ohne Bearer ergibt Manager-JSON mit
      `Invalid firmware upload credential.`, auch ohne Basic Auth.
      `GET` auf denselben Pfad sowie `POST` auf einen Unterpfad bleiben hinter
      Basic Auth. Mit dem Upload-Bearer bleiben andere Operatorpfade gesperrt.
      [Upload konfigurieren](firmware.md#manager-upload-vor-dem-ersten-tag-einrichten).
- [ ] Die [Sicherung](#sicherung) listet `manager.sqlite3` und `fleet_key`.
