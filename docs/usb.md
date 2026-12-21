# Show-Firmware per USB einrichten

Für die Show brauchst du einen ESP32-C3 mit 4 MB Flash und zwölf
SK6812-RGBW-Pixeln an GPIO3. Prüfe am ersten Stand die Kanalreihenfolge
`GRBW`. Ein Stand bevorzugt `40C3`. Außerhalb des Veranstaltungsorts
kannst du ein Testnetz mit WPA2-Personal speichern.

## Im Manager

Öffne **Stands → USB setup** in Chrome oder Edge über HTTPS oder auf
`localhost`. [Importiere ein vollständiges signiertes Firmware-Bundle](firmware.md#firmware-bundle-importieren).
Der Manager braucht den öffentlichen Prüfschlüssel. Das Image liefert die
Browser-Bibliothek `esptool.js`. Alle Firmware-Dateien stammen aus dem
gewählten Bundle in der Manager-Datenbank. Ein Image-Update füllt eine
leere Bibliothek nicht auf.

1. Wähle ein signiertes Bundle aus der Bibliothek. Ein lokales Bundle lädt der
   Browser zuerst zur vollständigen Prüfung in den Manager. Ohne Bundle zeigt
   die Auswahl einen Importhinweis; die übrigen Manager-Funktionen bleiben nutzbar.
2. **Auto** schlägt Einrichtung oder Upgrade vor. Unter **Set up** kannst du
   eine Standnummer vergeben oder übernehmen und ein WPA2-Testnetz eintragen.
   Bei einem eingerichteten Stand musst du für **Set up** eine Nummer angeben.
   **Upgrade** behält Nummer und Testnetz und lehnt die Ersteinrichtung ab.
3. Schließe einen Stand an und wähle **Choose USB port and review**.
   Prüfe vor dem Bestätigen, welchen Vorgang der Browser anzeigt:

- **USB upgrade**: Ein eingerichteter Stand erhält bei leerem Nummernfeld
  ein signiertes Image. Der Manager muss für diese MAC dieselbe Standnummer
  führen. Prüfe anschließend Standnummer, Testnetz und gespeicherte Show.
- **USB setup** in allen anderen Fällen, auch mit eingetragener Nummer: Der
  Stand wird beim Manager registriert und erhält einen neuen
  Identitätsdatensatz. Ohne Nummer behält ein bekannter Stand seine
  Standnummer, ein neuer erhält die kleinste freie. Für einen Ersatzstand die
  Nummer des defekten Stands eintragen und **Take this number from another
  stand** ankreuzen (wie `--number` und `--replace`).

Es gibt keine unsignierte Standard-Firmware zur Auswahl.
Hardwaregesicherte Stände und fremde Partitionslayouts werden abgelehnt.
Gehört der Stand zu einem laufenden Firmware-Rollout, warnt der Browser.
Danach den Streifen kontrollieren und nach einem USB setup den Aufkleber mit
der angezeigten Standnummer anbringen. Falls der Browser beim Verbinden
scheitert, BOOT halten, Reset kurz drücken und den Port erneut auswählen.

Der Browser vertraut dem Manager und prüft die Signatur nicht selbst
([ADR 0006](adr/0006-protected-tags-authorize-firmware-bundles.md)).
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

<a id="standard-firmware-auf-der-kommandozeile"></a>

## Signiertes Bundle auf der Kommandozeile

Richte die [Python-Umgebung](entwicklung.md) ein. Für ein bereits vorliegendes
Bundle sind weder ESP-IDF noch ein laufender Firmware-Download vom Manager nötig.
Die Registrierung für USB setup benötigt weiterhin den Manager. Für die
vollständig netzunabhängige Rettung eines eingerichteten Stands verwende den
[USB-Upgrader](rettung.md).

1. Ein geprüftes Bundle und den öffentlichen Schlüssel aus eigener Sicherung
   bereitlegen. Ein Bundle lässt sich auch [lokal zusammenstellen](firmware-bundle.md).
2. Stand per USB anschließen und im Projektverzeichnis starten:

   ```sh
   uv run --locked python -m firmware.provision --bundle firmware-0.4.0.zip \
     --public-key "$HOME/.config/phosphor-phreak/firmware_public.pem"
   ```

   Das Skript prüft zuerst sämtliche Bundle-Dateien und liest dann die MAC,
   meldet den Stand beim **Manager** an (Basicauth-Benutzer `operator`,
   Passwort aus `MANAGER_PASSWORD` oder einmalig abgefragt und nie
   gespeichert), erhält **Standnummer** und Standschlüssel und schreibt
   die vier Bundle-Dateien und den Identitätsdatensatz (0x11000) in einem
   esptool-Lauf; der Wiederherstellungssektor (0x12000) wird geleert. NVS mit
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

Für die Entwicklung bleiben ESP-IDF 5.5.6 und das Rust-Ziel
`riscv32imc-unknown-none-elf` nötig (`rustup target add riscv32imc-unknown-none-elf`).
Das Setup-Skript akzeptiert ausschließlich `--bundle` zusammen mit `--public-key`,
keinen unsignierten Build und keinen stillschweigenden Standardpfad. Lokales
Signieren bleibt über [Bundle-Zusammenstellung](firmware-bundle.md) und den
[USB-Upgrader](rettung.md) möglich.

## Einen Stand ersetzen

Schalte den defekten Stand aus. Für Stand 7 trägst du im Browser `7` ein
und wählst **Take this number from the stand that has it**. Prüfe, dass
**USB setup** angezeigt wird. Auf der Kommandozeile:

```sh
uv run --locked python -m firmware.provision --bundle firmware-0.4.0.zip \
  --public-key "$HOME/.config/phosphor-phreak/firmware_public.pem" --number 7 --replace
```

Die Zuordnung im Raumplan gilt für die Standnummer. Sobald der Ersatzstand
die laufende Freigabe abruft, spielt er den Platz von Stand 7. Prüfe die
Wiedergabe unter **Stands**. Meldet sich der alte Stand erneut an, erhält
er eine freie Nummer. Korrigiere dann seinen Aufkleber.

Der USB-Upgrader behält die Nummer bei. Falls du einen signierten Stand
umnummerieren musst, beachte die [Abnahme für signierte Images](#abnahme-für-signierte-images).

## Testnetz per USB einstellen

Mit zusätzlichem `--wifi` am obigen Bundle-Befehl fragt das Skript einmal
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
