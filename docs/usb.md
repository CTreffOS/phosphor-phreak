# Show-Firmware per USB einrichten

Für die Show brauchst du einen ESP32-C3 mit 4 MB Flash und zwölf
SK6812-RGBW-Pixeln an GPIO3. Prüfe am ersten Stand die Kanalreihenfolge
`GRBW`. Ein Stand bevorzugt `40C3`. Außerhalb des Veranstaltungsorts
kannst du ein Testnetz mit WPA2-Personal speichern.

## Im Manager

Öffne **Stands → USB setup** in Chrome oder Edge über HTTPS oder auf
`localhost`. Nur der [Manager im Container](manager.md) enthält die USB-Dateien.

1. Wähle die unsignierte Standard-Firmware oder ein [signiertes Image](firmware.md)
   mit USB-Wiederherstellung. Eine lokale `signed.bin` lädt der Browser
   zuerst zur Prüfung in die Bibliothek des Managers.
2. Lass die Standnummer leer, außer du willst eine Nummer vergeben oder
   übernehmen. Für ein neues Testnetz gib SSID und WPA2-Passwort an.
   Nur **USB setup** schreibt diese Daten. Leere Felder behalten das Testnetz bei.
3. Schließe einen Stand an und wähle **Choose USB port and write**.
   Prüfe vor dem Bestätigen, welchen Vorgang der Browser anzeigt:

- **USB upgrade**: Ein eingerichteter Stand erhält bei leerem Nummernfeld
  ein signiertes Image. Der Manager muss für diese MAC dieselbe Standnummer
  führen. Prüfe anschließend Standnummer, Testnetz und gespeicherte Show.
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

Der Browser vertraut dem Manager und prüft die Signatur nicht selbst
([ADR 0005](adr/0005-sign-firmware-in-a-protected-github-environment.md)).
Der [USB-Upgrader](rettung.md) prüft sie gegen deinen eigenen öffentlichen Schlüssel.

### Abnahme für signierte Images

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

## Standard-Firmware auf der Kommandozeile

Richte die [Python-Umgebung](entwicklung.md) ein und aktiviere ESP-IDF für
ESP32-C3. Prüfe die Version mit `idf.py --version`. Die CI nutzt ESP-IDF 5.5.6.
Installiere das Rust-Ziel mit `rustup target add riscv32imc-unknown-none-elf`.
Führe die Befehle im Projektverzeichnis aus. Für signierte Firmware verwende
den [USB-Upgrader](rettung.md).

1. `idf.py -C firmware set-target esp32c3`, dann
   `idf.py -C firmware -DPROJECT_VER=0.4.0 build`. Ein Build passt für alle
   Stände und enthält kein Geheimnis.
2. Stand per USB anschließen und
   `uv run --locked python firmware/provision.py` starten. Das Skript liest die MAC,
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
Ohne `--number` behält ein bekannter Stand seine Nummer. `--number` lässt
sich nicht mit `--loop` kombinieren.

## Einen Stand ersetzen

Schalte den defekten Stand aus. Für Stand 7 trägst du im Browser `7` ein
und wählst **Take this number from the stand that has it**. Prüfe, dass
**USB setup** angezeigt wird. Für die Standard-Firmware geht das auch so:

```sh
uv run --locked python firmware/provision.py --number 7 --replace
```

Die Zuordnung im Raumplan gilt für die Standnummer. Sobald der Ersatzstand
die laufende Freigabe abruft, spielt er den Platz von Stand 7. Prüfe die
Wiedergabe unter **Stands**. Meldet sich der alte Stand erneut an, erhält
er eine freie Nummer. Korrigiere dann seinen Aufkleber.

Der USB-Upgrader behält die Nummer bei. Falls du einen signierten Stand
umnummerieren musst, beachte die [Abnahme für signierte Images](#abnahme-für-signierte-images).

## Testnetz per USB einstellen

Mit `uv run --locked python firmware/provision.py --wifi` fragt das Skript einmal
nach SSID (1–32 UTF-8-Bytes) und verdeckt nach dem WPA2-Passwort (8–63
UTF-8-Bytes). Mit `--loop` gelten beide Angaben für alle Stände des Laufs.
Die Zugangsdaten gehen nur per USB an den Stand. Beim ersten Start ersetzt
er das gespeicherte Testnetz **ohne Verbindungsprüfung**, auch wenn nur
`40C3` erreichbar ist. Ohne `--wifi` bleibt das Testnetz erhalten.
`40C3` hat weiterhin Vorrang. Das Testnetz lässt sich später per BOOT-Hotspot
ändern.

## Testnetz per Hotspot ändern

Öffne den Hotspot nur außerhalb des Veranstaltungsorts. Die Show stoppt
auf diesem Stand. Die übrigen Stände spielen weiter.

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

Der Hotspot wählt den am wenigsten belegten Kanal unter 1, 5 und 9.
Er nutzt 20 MHz, mindestens 12 Mbit/s und etwa 6 dBm. 802.11b ist aus.
Die SSID beginnt mit `Phosphor-`.
