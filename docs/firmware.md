# Firmware signieren und verteilen

Ein Firmware-Update ist unabhängig von der Show-Freigabe. Wenn das Image
bereits im Manager liegt und die Stände für Netzwerk-Updates eingerichtet
sind, beginne mit [Firmware im Manager verteilen](#firmware-im-manager-verteilen).

**Risiko:** Ein Stromausfall während eines Firmware-Updates kann den betroffenen
Stand unbrauchbar machen; eine Rettung per USB kann nötig sein. Automatische
Wiederherstellung nach Stromausfall ist nicht garantiert. Andere Stände spielen
unabhängig weiter. Die Erhaltung von Identität, Netz und Showdaten bei einer
USB-Rettung ist erst nach Hardwareprüfung belegt, nicht vorausgesetzt. Bei
gewöhnlichen Fehlern bleibt der lokale Rollback nach 120 Sekunden vorgesehen,
sofern er möglich ist.

## Schlüssel einrichten

Verwende für bereits signierte Stände den vorhandenen Signaturschlüssel.
Ein Schlüsselwechsel erfordert eine neue USB-Installation auf jedem Stand.
Der Flottenschlüssel dient nur zur Anmeldung der Stände.

Falls noch kein Signaturschlüssel existiert, erzeuge auf dem Build-Rechner
im Projektverzeichnis einen RSA-3072-Schlüssel für ESP-IDF-Signaturen v2.
Die [Python-Umgebung](entwicklung.md) enthält esptool 5.7.0.

```sh
umask 077
keys="$HOME/.config/phosphor-phreak"
mkdir -p "$keys"
uv run --locked python -m espsecure generate-signing-key --version 2 "$keys/firmware-signing.pem"
uv run --locked python -m espsecure extract-public-key --version 2 \
  --keyfile "$keys/firmware-signing.pem" "$keys/firmware_public.pem"
```

`firmware-signing.pem` separat auf einem verschlüsselten Offline-Datenträger
sichern und die Wiederherstellung prüfen. Den privaten Schlüssel nur lokal
oder im geschützten GitHub-Environment `firmware-signing` verwenden. Nie auf den
VPS, ins Repository, in Build-Artefakte oder Logs kopieren.

Nur `firmware_public.pem` auf dem VPS unter
`/etc/phosphor-phreak/firmware_public.pem` ablegen (für UID 10001 lesbar).
In `.env` `COMPOSE_FILE=compose.yaml:compose.firmware.yaml` ergänzen und den
[Manager neu bereitstellen](manager.md#image-beziehen-und-starten). Bei Wiederherstellung auch diesen
öffentlichen Schlüssel erneut installieren. Ohne Docker den Dateipfad mit
`MANAGER_FIRMWARE_PUBLIC_KEY` setzen. Fehlt der Schlüssel, bleiben Uploads
gesperrt. Die Datenbank enthält die hochgeladenen Anwendungen und vollständigen
Firmware-Bundles; die vorhandene Manager-Sicherung sichert beides. Den öffentlichen
Prüfschlüssel nach einer Wiederherstellung erneut installieren.

## GitHub für Firmware-Signaturen einrichten

Der Signaturschlüssel liegt ausschließlich im Environment `firmware-signing`.
Das Erstellen des geschützten Versionstags ist die **einzige manuelle
Veröffentlichungsfreigabe**; danach folgen Signieren, Release und Upload automatisch
([ADR 0006](adr/0006-protected-tags-authorize-firmware-bundles.md)).
**Diese Einstellungen vor dem Hinterlegen des Schlüssels vornehmen.**
Ein im Workflow genanntes, noch nicht vorhandenes Environment wird von
GitHub sonst ohne Schutzregeln angelegt. Workflow-Dateien konfigurieren weder
Rulesets noch Environment-Regeln noch die Release-Unveränderlichkeit.

1. Unter **Settings → Rules → Rulesets** zwei aktive Tag-Rulesets für `v*`
   anlegen: eines sperrt das Erstellen mit einer eng begrenzten Bypass-Liste
   für Firmware-Verantwortliche; das andere sperrt Ändern und Löschen ohne
   Bypass-Liste. So erlaubt das Recht zum Erstellen nicht auch das Verschieben
   vorhandener Tags. Der
   Firmware-Workflow läuft nur, wenn GitHub den Tag als geschützt meldet
   (`github.ref_protected`), akzeptiert ausschließlich `vMAJOR.MINOR.PATCH`
   ohne führende Nullen (höchstens 31 ASCII-Bytes ohne `v`) und prüft, dass der
   Commit im geschützten Default-Branch liegt. Nur das kanonische Repository
   `CTreffOS/phosphor-phreak` darf veröffentlichen.
2. `main` durch erforderliche PR-Reviews und den Statuscheck `tests` schützen,
   direkte und erzwungene Pushes sowie Löschen sperren. Workflow-Änderungen
   unter `.github/workflows/` besonders prüfen. Schreibrechte allein dürfen
   weder zum Erstellen von Firmware-Tags noch zum Ändern der Schutzregeln reichen.
3. Unter **Settings → Environments** `firmware-signing` anlegen. Unter
   **Required reviewers** alle Anforderungen entfernen; auch keinen Wait Timer
   oder benutzerdefinierten Deployment-Schutz als zusätzliche Freigabe verwenden.
   Unter **Deployment branches and tags → Selected branches and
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
5. Ein zweites Environment `firmware-delivery` mit derselben ausschließlichen
   Tag-Regel `v*` und **ohne** Reviewer, Wartezeit oder weitere Freigabe anlegen.
   Hier ebenfalls `FIRMWARE_PUBLIC_KEY` als öffentliche PEM-Variable hinterlegen;
   der Veröffentlichungsjob prüft damit das Release-Asset erneut. Das private
   Schlüssel-Secret bleibt ausschließlich in `firmware-signing`.
   Für die [Prüfung der Release-Einstellung](https://docs.github.com/en/rest/repos/repos#check-if-immutable-releases-are-enabled-for-a-repository)
   braucht `firmware-delivery` außerdem das Secret `FIRMWARE_SETTINGS_TOKEN`:
   ein Fine-grained PAT nur für dieses Repository mit **Administration: Read-only**
   und den obligatorischen Metadatenrechten. Das normale `GITHUB_TOKEN` hat
   keinen Zugriff auf diese Einstellung. Bei fehlender Bestätigung bleibt der
   Release ein Entwurf. Nach Korrektur den fehlgeschlagenen Job erneut starten.
6. Unter den Repository-Release-Einstellungen **immutable releases** aktivieren,
   bevor der erste neue Release entsteht. Bestehende veröffentlichte Assets
   nicht ersetzen oder löschen. Auch Tags gegen Änderung und Löschung schützen;
   Release-Unveränderlichkeit ersetzt keine Tag-Erstellungsregeln.
7. [Manager und Upload-Zugang zuerst bereitstellen](#manager-upload-vor-dem-ersten-tag-einrichten).
   Erst danach den ersten automatisch ausgelieferten Tag erstellen.

Build, Signierung und Veröffentlichung laufen auf getrennten, frischen
GitHub-gehosteten Runnern; keine eigenen, wiederverwendeten Runner
einsetzen. GitHub und seine Runner-Infrastruktur gehören damit zum
Vertrauensbereich. Wer die Schutzregeln ändern oder einen manipulierten
Workflow freigeben kann, kann den Schlüssel auslesen. Ein öffentlicher
Schlüssel auf dem Manager ersetzt diese Schutzregeln nicht.

## In GitHub Actions signieren

Für einen Firmware-Release nach erfolgreicher CI einen geschützten Tag wie
`v0.4.0` auf einem geprüften Commit von `main` erstellen. **Vor** dem Erstellen
Tag, Commit und Workflow prüfen: es gibt danach keine zweite Freigabe und keinen
manuellen Workflow-Dispatch. Die Firmware-Version entspricht dem Tag ohne `v`,
das signierte Manifest enthält den vollständigen Quell-Commit.

Den Tag mit `just tag v0.5.0` erstellen: Das Rezept prüft das Format, holt
`main` vom Remote `upstream` (muss auf `CTreffOS/phosphor-phreak` zeigen),
zeigt die letzten drei Commits und erstellt und pusht den annotierten Tag erst,
wenn der Tagname zur Bestätigung erneut eingegeben wird. Tags aus einem Fork
oder per Pull Request lösen keinen Release aus.

Im Lauf **Firmware release** baut `firmware-build` ohne Secrets,
`firmware-sign` signiert Anwendung und vollständiges Bundle, und der getrennte
Veröffentlichungsjob lädt genau dieses Bundle in den GitHub Release und Manager.
Signieren führt weder Repository-Checkout noch Skripte aus dem Build-Artefakt
aus. Aus dem geprüften Commit werden nur `firmware/bundle.py`, `manager/firmware.py`,
`pyproject.toml` und `uv.lock` über die öffentlichen GitHub-Rohdateien geladen.
Vor der Installation prüft der Job alle vier SHA-256-Werte gegen feste Pins im
Workflow. Bei Änderungen diese Dateien gemeinsam überprüfen und Pins aktualisieren.
Build-Artefakte stammen ausschließlich aus demselben Lauf. Öffentlich zugängliche
Artefakte enthalten nur unprovisionierte Firmware, keine Zugangsdaten.

Ein fehlgeschlagener Manager-Upload lässt den Workflow fehlschlagen, entfernt
aber nicht den Release. **Re-run failed jobs** verwendet das signierte Artefakt
erneut; nach Ablauf temporärer Artefakte dient das vorhandene Release-Asset als
dauerhafte Quelle. Auch ein vollständiger Wiederholungslauf darf einen bereits
veröffentlichten Stand nicht erneut signieren oder überschreiben. Sind weder das
30 Tage aufbewahrte `firmware-bundle`-Artefakt noch das unveränderliche
`firmware-<Version>.zip` im Release verfügbar, bricht ein Wiederholungslauf ab;
das gilt auch bei einem Abbruch vor dem ersten erfolgreichen Signieren. In diesem
Fall oder bei Konflikten eine neue Version verwenden. Das Release-Bundle lässt sich bei
Manager-Ausfall auch offline prüfen und installieren oder manuell importieren.
Veröffentlichung und Upload starten niemals einen Firmware-Rollout.

## Manager-Upload vor dem ersten Tag einrichten

1. Datenbank und Flottenschlüssel sichern, vorhandenen Image-Pin für den Rückweg
   aufbewahren. Alte Registry-Images, Anwendungen und Rollout-Historie nicht löschen.
2. Zuerst ein Manager-Image mit Bundle-Unterstützung bereitstellen und den
   öffentlichen Firmware-Schlüssel wie oben installieren. Der private
   Signaturschlüssel darf nie auf den VPS.
3. Einen **neuen, ausschließlich hierfür verwendeten** zufälligen Token außerhalb
   von Git anlegen:

   ```sh
   sudo sh -c 'umask 077; set -C; openssl rand -hex 32 > /etc/phosphor-phreak/firmware_upload_token'
   sudo chown 10001:10001 /etc/phosphor-phreak/firmware_upload_token
   ```

   Token nicht in Logs oder Shell-History ausgeben. Nicht Flottenschlüssel,
   Operator-Passwort, Watchtower-Token oder Stand-Zugangsdaten wiederverwenden.
   Mit `COMPOSE_FILE=compose.yaml:compose.firmware.yaml:compose.firmware-upload.yaml`
   beide Secrets einbinden
   und aktualisierte Proxy-Labels durch `docker compose up -d` anwenden.
   Der zusätzliche Upload-Overlay ist optional: bestehende Installationen mit
   nur `compose.firmware.yaml` können weiterhin manuell importieren.
4. Ohne Docker den Dateipfad mit `MANAGER_FIRMWARE_UPLOAD_TOKEN_FILE` setzen.
   Die Datei enthält 32 bis 256 druckbare ASCII-Zeichen ohne Leerzeichen
   (abschließender Zeilenumbruch erlaubt). Fehlende oder ungültige Konfiguration
   sperrt CI-Uploads; ein fehlender öffentlicher Schlüssel sperrt beide Imports.
5. Ausschließlich im Environment `firmware-delivery` den identischen Token als
   Secret `MANAGER_FIRMWARE_UPLOAD_TOKEN` hinterlegen; als Environment-Variable
   `MANAGER_FIRMWARE_UPLOAD_URL` die vollständige HTTPS-Adresse
   `https://manager.phosphor-phreak.de/api/ci/firmware-bundles` einrichten.
   Der Signierjob erhält diesen Token nicht; der Veröffentlichungsjob erhält
   weder privaten Signaturschlüssel noch Operator-/Flottenzugang.
6. Vor dem Tag live prüfen: ausschließlich **POST auf exakt diesen Pfad**
   umgeht Basic Auth. Der Manager verlangt `Authorization: Bearer <token>` und
   `Content-Type: application/zip` mit dem vollständigen Bundle als Body
   (höchstens 3 MiB). Erfolgreicher Erstimport ergibt `201`, identischer
   Wiederholungsimport `200`. Die JSON-Antwort muss `bundle: true`, `bundle_id`,
   `sha256` der Anwendung, `version` und `source_commit` des geprüften
   Release-Assets bestätigen. Falscher/fehlender Token ergibt `401`, falscher
   Medientyp `415`, Übergröße `413`, ungültiges oder kollidierendes Bundle `400`.
   Andere Methoden, Unterpfade und Operatorrouten bleiben hinter Basic Auth;
   der Bearer erlaubt im Manager keine anderen Routen, auch nicht zusammen mit
   `X-Manager: 1`. HTTP-Weiterleitungen dürfen nicht zum Credential-Transport
   verwendet werden.
7. Mit einem bereits lokal geprüften Bundle manuellen und CI-Import sowie
   Wiederholung prüfen, dann Repository-Regeln und Secret-Isolation kontrollieren.
   Erst danach den ersten geschützten Versionstag erstellen. Dies ist eine
   Bereitstellungsanleitung, kein Nachweis bereits geänderter Live-Einstellungen.

Der Endpoint kann ausschließlich Bundles importieren, weder lesen oder löschen
noch Stände einrichten, Shows ändern oder Rollouts steuern. Derselbe Validator
und dieselben dauerhaften Versionsreservierungen gelten beim manuellen Import.
Die bestehende Manager-Sicherung enthält Bundle-Dateien und Historie. Nach
Wiederherstellung öffentlichen Schlüssel und dedizierten Upload-Token separat
installieren beziehungsweise Token auf VPS und in Actions gemeinsam erneuern.
Der Manager liest Schlüssel und Token beim Start; nach einer Änderung den
Container neu erstellen beziehungsweise den Prozess neu starten.

Der lokale Proxy-Vertrag lässt sich zusätzlich mit einem installierten Traefik
prüfen (kein Live-Zugriff, HTTP-Testlistener auf Loopback):
`TRAEFIK_BIN=/pfad/zu/traefik uv run --locked python -m unittest discover -s tests -p test_firmware_ci_proxy.py`.
Der Test verwendet dieselben Routerregeln wie Compose; TLS, Docker-Provider und
die tatsächliche VPS-Konfiguration bleiben separate Bereitstellungsprüfungen.

## Alternativ lokal bauen und signieren

Die zusätzliche Build-Konfiguration aktiviert die Signaturprüfung bei
Updates ohne Hardware Secure Boot. ESP-IDF verwendet dafür den öffentlichen
Schlüssel im Signaturblock der laufenden, ursprünglich per USB installierten
Anwendung. [ESP-IDF und Rust einrichten](usb.md#standard-firmware-auf-der-kommandozeile), ein frisches
Build-Verzeichnis verwenden und die Versionsnummer anpassen.

```sh
keys="$HOME/.config/phosphor-phreak"
out="$PWD/firmware/build/signed"
idf.py -C firmware -B "$out" -DSDKCONFIG="$out/sdkconfig" \
  -DSDKCONFIG_DEFAULTS="sdkconfig.defaults;sdkconfig.signed" \
  -DIDF_TARGET=esp32c3 -DPROJECT_VER=0.4.0 build
uv run --locked python -m espsecure sign-data --version 2 \
  --keyfile "$keys/firmware-signing.pem" -o "$out/signed.bin" "$out/phosphor_phreak.bin"
uv run --locked python -m espsecure verify-signature --version 2 \
  --keyfile "$keys/firmware_public.pem" "$out/signed.bin"
sha256sum "$out/signed.bin"
```

## Firmware im Pull Request prüfen

In den Branch-Regeln `firmware-check` als Pflichtprüfung auswählen. Der Job
vergleicht bei jedem Pull Request den Test-Merge mit seinem ersten Elterncommit.
Änderungen unter `firmware/`, am Namensgenerator `manager/stand_name.py`, am
`justfile`, an `rust-toolchain` oder `rust-toolchain.toml` sowie an den
Workflows `ci.yml` und `firmware.yml` starten
den ESP32-C3-Build. Bei reinen UI-Änderungen endet der Job nach dem Vergleich
erfolgreich. Fehler beim Vergleich oder beim Kompilieren lassen die Prüfung
fehlschlagen.

PR und Release verwenden dasselbe ESP-IDF-Image und `firmware/ci-build.sh`.
Die PR-Prüfung kompiliert die Update-Konfiguration mit der Testversion `0.0.0`
ohne Signatur, Veröffentlichung oder Auslieferung. Neue Build-Eingaben außerhalb
von `firmware/` auch in `ci.yml` und `tests/test_ci.py` ergänzen.

## Firmware-Bundle importieren

Für **USB setup** und **USB upgrade** ein vollständiges signiertes Firmware-Bundle
im Manager unter **Stands** importieren. Ein Bundle enthält die signierte Anwendung,
den zugehörigen Bootloader, die Partitionstabelle und die anfänglichen OTA-Daten.
Der Manager prüft die signierte Dateiliste und jede Datei mit dem eingerichteten
öffentlichen Schlüssel, bevor etwas gespeichert wird. Die ZIP-Datei darf höchstens
3 MiB groß sein; für die signierte Anwendung gilt weiterhin das kleinere Slot-Limit.

Versionen bleiben dauerhaft reserviert: dasselbe Bundle erneut zu importieren ist
sicher, andere Inhalte unter derselben Version werden auch nach **Delete image**
abgelehnt. Geänderte Bootloader oder Metadaten benötigen ebenfalls eine neue Version.
Bestehende Image-Einträge und deren Rollout-Historie bleiben erhalten; ein Image
ohne vollständiges Bundle ist nur für Netzwerk-Updates verfügbar. Historische
doppelte Versionsnummern werden nicht umbenannt oder entfernt und verhindern einen
damit kollidierenden Bundle-Import.

Die USB-Auswahl verwendet ausschließlich die zusammengehörigen Dateien des
gewählten Bundles, niemals eine unsignierte Standard-Anwendung oder Dateien aus
einem anderen Bundle. Ohne Bundle kann weiter an Show und Raumplan gearbeitet
werden; lediglich die USB-Installation benötigt erst einen Import.

Ein Import startet **keinen Firmware-Rollout**. Vor Einsatz auf mehreren Ständen
zuerst USB setup, USB upgrade, Wiedergabe und ein Netzwerk-Update auf echter
Hardware prüfen. Softwaretests ersetzen diese Prüfung nicht; die bisherigen
Einschränkungen für unbekannte oder ältere Bootloader gelten unverändert.

### Bestehende Image-Einträge

Früher importierte `signed.bin`-Dateien bleiben für Netzwerk-Updates verfügbar.
Die bestehende Image-API bleibt kompatibel; die Browser-Auswahl importiert
stattdessen vollständige Bundles. Version und volle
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

## Firmware im Manager verteilen

Öffne **Stands** und wähle unter **Firmware updates** ein Image.
Für Stände mit dem Zusatz **ineligible** listet der Manager die Gründe auf.
Warte bei einem neu verbundenen Stand auf seine erste Meldung. Steht dort
weiterhin **Firmware needs the trial-capable USB upgrade**, fehlt Updater 4
oder `restore_rescue: 1`. [Rüste diesen Stand per USB auf](rettung.md).
Die Versionsnummer allein reicht für die Entscheidung nicht aus.

1. **Firmware updates**: Image und einen Stand wählen, der die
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

Erreichst du einen Stand nicht mehr per WLAN, [rette ihn per USB](rettung.md).
