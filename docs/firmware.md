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
Die [Python-Umgebung](entwicklung.md) enthält esptool 5.6.0.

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

Der Signaturschlüssel liegt ausschließlich im Environment `firmware-signing`;
ein erforderlicher Reviewer gibt den Signierjob nach dem Build frei
([ADR 0005](adr/0005-sign-firmware-in-a-protected-github-environment.md)).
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

## In GitHub Actions signieren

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

Öffne **Stands** und wähle unter **Update one playing stand** ein Image.
Für Stände mit dem Zusatz **ineligible** listet der Manager die Gründe auf.
Warte bei einem neu verbundenen Stand auf seine erste Meldung. Steht dort
weiterhin **Firmware needs the trial-capable USB upgrade**, fehlt Updater 4
oder `restore_rescue: 1`. [Rüste diesen Stand per USB auf](rettung.md).
Die Versionsnummer allein reicht für die Entscheidung nicht aus.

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

Erreichst du einen Stand nicht mehr per WLAN, [rette ihn per USB](rettung.md).
