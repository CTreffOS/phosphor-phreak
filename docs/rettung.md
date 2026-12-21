# Einen Stand per USB aufrüsten oder retten

Der USB-Upgrader installiert signierte Firmware auf einem eingerichteten
ESP32-C3 mit der [Stage-1-Partitionstabelle](../firmware/partitions.csv)
und einem Bootloader mit Rollback. Für einen leeren Stand brauchst du
[USB setup](usb.md).

Prüfe anhand der ursprünglichen Installation, ob Partitionstabelle und
Bootloader passen. Mit `--bundle` prüft das Skript zuerst das vollständige Bundle
und vergleicht vor jedem Schreibzugriff die ausgelesene Partitionstabelle mit
der enthaltenen Tabelle. Den vorhandenen Bootloader ersetzt es nicht. Ein
passendes Layout beweist nicht die Eignung eines unbekannten Bootloaders.

**Nach diesem USB-Eingriff gibt es keinen automatischen Rücksprung zur
vorherigen Anwendung.** Ein Stromausfall kann den Stand unbrauchbar machen.
Ob Identität, Testnetz und Showdaten bei einer Rettung erhalten bleiben,
muss noch an Hardware geprüft werden.

## Vor dem ersten Netzwerk-Update

Aktualisiere zuerst den [Manager](manager.md) und schalte alte Instanzen ab.
Nur der aktuelle Manager prüft, ob die bisherige und die neue Firmware eine
unterbrochene Umschaltung reparieren können. Prüfe zuerst einen einzelnen
Stand. Die Voraussetzungen für die drei Prüfungen unterscheiden sich:

| Prüfung | Voraussetzung |
| --- | --- |
| Laufende Firmware und neue Firmware im Probebetrieb | Beide melden Updater 4 und `restore_rescue: 1`. Auch ältere Builds mit Updater 4 ohne diese Erweiterung brauchen das USB-Upgrade. |
| Signiertes Image für Netzwerk-Updates | `PP-RECOVERY-PROTOCOL-4` in einem Anwendungssegment |
| Signiertes Image für den USB-Upgrader | `PP-USB-RECOVERY-PROTOCOL-4` für die Verarbeitung des USB-Markers |

Die bisherige Firmware muss nach einem Rollback die Bootauswahl reparieren
können. Ein neues Image allein kann diese Fähigkeit der bisherigen Firmware
nicht nachrüsten. Fehlt die Meldung im Probebetrieb, bestätigt der Manager
die neue Firmware nicht.

## Dateien vorbereiten

1. Notiere MAC, Standnummer, laufende Freigabe und Helligkeit. Schließe nur
   diesen Stand an und prüfe den USB-Port.
2. Richte die [Python-Umgebung](entwicklung.md) ein und lege ein bereits
   geprüftes vollständiges Bundle bereit, etwa aus deiner Offline-Sicherung.
   [Lokales Zusammenstellen und Format](firmware-bundle.md) sind dokumentiert.
3. Verwende den öffentlichen Schlüssel aus deiner eigenen Sicherung, nicht
   einen Schlüssel aus dem heruntergeladenen Archiv. Bewahre für die Rettung
   ein funktionierendes Bundle mit öffentlichem Schlüssel auf.

## Installieren

Führe im Projektverzeichnis den folgenden Befehl aus:

```sh
keys="$HOME/.config/phosphor-phreak"
uv run --locked python -m firmware.upgrade --bundle firmware-0.4.0.zip \
  --public-key "$keys/firmware_public.pem" --port /dev/ttyACM0
```

Verwende dafür weder `erase-flash` noch `idf.py flash` noch `provision.py`.
`phosphor_phreak.bin` ist ein unsigniertes Zwischenprodukt. Der Bundle-Upgrader
prüft Manifest, sämtliche Dateien und Anwendungssignatur vor dem ersten USB-Zugriff.
Dann liest er die Partitionstabelle; bei Abweichung schreibt er nichts. Er braucht
keine Manager-Anmeldung, setzt keine eFuses und aktiviert kein Hardware
Secure Boot.

### Lokaler signierter Build als Rückfallweg

Der vorhandene Weg bleibt verfügbar:

```sh
uv run --locked python -m firmware.upgrade --build "$PWD/firmware/build/signed" \
  --public-key "$keys/firmware_public.pem" --port /dev/ttyACM0
```

Dafür `signed.bin`, das passende `phosphor_phreak.bin` und
`config/sdkconfig.json` aus demselben [signierten Build](firmware.md) gemeinsam
bereithalten. Dieser ältere Weg prüft Profil und Anwendung, liest aber nicht die
Partitionstabelle des Stands aus; nur bei bekannter ursprünglicher Installation
verwenden. Er benötigt keine Manifest-Signierung und veröffentlicht kein Bundle.
Eine bereits veröffentlichte Version darf dadurch keine neuen Inhalte erhalten.

## Ergebnis prüfen

- [ ] Version und SHA-256 stimmen mit dem geprüften Image überein.
- [ ] Nach einem Reset steht im USB-Log bei 115200 Baud
      `Running application signature verified`.
- [ ] Ohne Netz spielt der Stand die gespeicherte Show mit der bisherigen
      Helligkeit.
- [ ] Am Reiserouter zeigt **Stands** dieselbe MAC, Standnummer und Freigabe,
      das richtige Testnetz und die neue Version.
- [ ] Der [BOOT-Hotspot](usb.md#testnetz-per-hotspot-ändern) funktioniert.

Halte die Ergebnisse der Hardwareprüfung fest. Teste danach das
[Netzwerk-Update](firmware.md#firmware-im-manager-verteilen) an einem
spielenden Stand, bevor du weitere Stände aktualisierst.

## Wenn die Installation oder Prüfung fehlschlägt

1. Isoliere den Stand. Halte BOOT gedrückt, drücke kurz Reset und lass BOOT
   los. Prüfe den Port erneut.
2. Wiederhole die [Installation](#installieren) mit dem gesicherten Bundle
   und dem passenden öffentlichen Schlüssel. Setze den Stand normal zurück
   und [prüfe das Ergebnis](#ergebnis-prüfen) erneut.
3. Kläre einen offenen Updateversuch mit unbekanntem Ausgang zusätzlich
   [im Manager](firmware.md#firmware-im-manager-verteilen). USB allein hebt
   diese Sperre nicht auf.

Ältere Images ohne die erforderlichen Kennungen lehnen der Manager und der
USB-Upgrader ab. Für ein solches Downgrade gibt es kein geprüftes Verfahren.

## Was der Upgrader schreibt

1. Der Upgrader schreibt einen Wiederherstellungsmarker in den freien
   Sektor `0x12000`. Er enthält den Hash des signierten Images und eine
   einmalige Installationskennung.
2. Im zweiten Schreibvorgang setzt er die Bootauswahl von `0xf000` bis
   `0x10fff` zurück und schreibt die signierte Anwendung mit öffentlichem
   Schlüssel in `ota_0` ab `0x20000`.

Der Upgrader schreibt weder in `ota_1` noch in Bootloader, Partitionstabelle,
Identität oder die gespeicherten Show- und Netzeinstellungen. Beim Start
prüft die Firmware den Hash und die Bootauswahl. Diese muss leer sein oder
ein gültiges `ota_0` enthalten. Dann löscht die Firmware nur `fw_trial` und
`ota_seed` aus NVS und speichert die Quittung `usb_done`, bevor sie den
Marker verbraucht. Nach einer Unterbrechung kann sie den Vorgang anhand der
Quittung abschließen, ohne einen späteren Versuch zu löschen. Das gilt auch
für teilweise verbrauchte Marker des vorigen Installers.

## Grenzen des Rollbacks bei Netzwerk-Updates

Nach einer fehlgeschlagenen oder abgelaufenen Schaltfreigabe versucht der
Stand, die bisherige Bootauswahl wiederherzustellen. Er startet die neue
Firmware dann nicht selbständig. Ein Reset vor dem dauerhaften Speichern
der Bestätigung soll ebenfalls einen Rollback auslösen, selbst wenn der
Bootloader den neuen Slot bereits als gültig kennt.

Startet nach einem Stromausfall dennoch die neue Firmware, soll sie den
geprüften bisherigen Slot auswählen. Startet der bisherige Slot ohne
gültigen Selektor, soll er ihn neu anlegen. Diese Abläufe sind nur in einem
Flash-Modell auf Basis des ESP-IDF-Quellcodes getestet. Das Modell simuliert
abgebrochene Schreibvorgänge. Hardwaretests und Tests mit beliebigen
Flash-Schäden stehen aus.

Kann der Stand die bisherige Anwendung nicht verifizieren, bleibt das
Update gesperrt. Scheitern Schreibvorgänge in NVS oder Flash dauerhaft,
kann die Bootauswahl ungewiss bleiben. Isoliere den Stand in beiden Fällen
und rette ihn per USB.
