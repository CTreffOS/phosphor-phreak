# Phosphor Phreak

Phosphor Phreak spielt eine Lichtshow auf bis zu 255 Aufstellern mit ESP32-C3.
Im [Manager](https://manager.phosphor-phreak.de) legst du fest, wo die
Aufsteller stehen und wie sich das Licht durch den Raum bewegt. Jeder
Aufsteller speichert die Show und spielt sie auch bei einem Netzausfall weiter.

Ein **Stand** ist ein Aufsteller. Seine Standnummer steht auf dem Aufkleber.
Ein **Platz** ist eine Position im Raumplan. Wenn du Stand 7 an Platz 3
stellst, wählst du im Plan Platz 3 aus und ordnest ihm Stand 7 zu.

## Erste Schritte

- Ohne Hardware: [Im Linux-Editor drei Stände simulieren](docs/editor.md).
  Projekte aus dem Editor musst du im Manager von Hand nachbauen.
- Mit Hardware: [Stände per USB einrichten und mit dem WLAN verbinden](docs/usb.md).
  Für die folgenden Schritte brauchst du Zugriff auf den Manager.
- Für den eigenen Betrieb: [Manager auf dem VPS einrichten](docs/manager.md)
  oder [lokal starten und testen](docs/entwicklung.md).

## Show im Manager vorbereiten und freigeben

Der Manager speichert den gemeinsamen Entwurf etwa eine halbe Sekunde nach
der letzten Änderung. Bearbeite ihn nur auf einem Gerät gleichzeitig.
Bei einem Konflikt lädt die Seite den gespeicherten Stand neu. Ungespeicherte
Änderungen gehen dabei verloren. Die laufende Show bleibt unverändert.

### Plätze und Stände zuordnen

1. Öffne **Room**. Mit **Add place** legst du einen Platz an. Für mehrere
   Plätze gib unter **Total places** die Gesamtzahl ein und wähle **Set plan size**.
2. Gib unter **Top edge faces** an, wohin die Oberkante des Plans zeigt,
   etwa `Stage`. Ziehe die Plätze an ihre Position. Die Pfeiltasten bewegen
   den gewählten Platz, mit Umschalt fünfmal so weit.
3. Trage unter **Place name** zum Beispiel den Namen der Gruppe ein, die
   dort sitzt. Wähle unter **Stand** die Nummer auf dem Aufkleber.
   **Identify this stand** lässt den Streifen blinken.
4. Prüfe **Included in the show** für jeden Platz. Wenn du einen Stand
   verschiebst, verliert sein bisheriger Platz die Zuordnung. Weise diesem
   Platz einen anderen Stand zu oder nimm ihn aus der Show.

### Lichtfolge ausprobieren

Öffne **Timeline**. Wähle unter **Timeline presets** eine Vorlage für die
Vorschau. **Append** hängt sie an den Entwurf an. **Replace timeline**
ersetzt die bisherige Folge. **End preview** beendet die Vorschau.

Mit **Add cue** legst du einen eigenen Abschnitt an. Die Timeline fasst
bis zu 32 Abschnitte. Wähle **Solid**, **Fade** oder **Pulse** und stelle
Dauer, Laufrichtung, Pulsbreite und Farben ein. Die weiße LED hat einen
eigenen Kanal. Mit **Draft** und **Live** vergleichst du den Entwurf mit
der laufenden Show.

Für einen Test am Streifen wähle unter **Test on device** einen Platz und
einen Stand. **Test** unterbricht die Wiedergabe nur auf diesem Stand für
zwei Minuten. Du kannst auch einen Ersatzstand wählen. Für spätere Änderungen
drücke erneut **Test**. Mit **End test** beendest du den Test vorzeitig.

### Freigeben und prüfen

1. Öffne **Release**. Prüfe Zuordnung und Erreichbarkeit. Mindestens ein
   Platz muss zur Show gehören. Jeder enthaltene Platz braucht einen bekannten
   Stand, und jeder Stand darf nur einmal vorkommen.
2. Wähle **Approve release**. Die Startzeit liegt mindestens 30 Sekunden in
   der Zukunft. Läuft schon eine Show, erfolgt der Wechsel am Ende einer
   Schleife. Ein Stand, der die Freigabe später erhält, steigt an der
   passenden Stelle ein. Die anderen spielen weiter.
3. Prüfe unter **Stands** die Wiedergabe, das Netz und die Firmware.
   **Identify** lässt einen Stand blinken. **Details** zeigt seine Adressen
   und die Zugangsdaten für den [Einrichtungs-Hotspot](docs/usb.md#testnetz-per-hotspot-ändern).

**Fleet brightness** ändert die Helligkeit der Show beim Loslassen des
Reglers, ohne neue Freigabe. **Adjustment** legt für einen Stand einen
Prozentsatz dieser Helligkeit fest. Der Wert bleibt beim Stand, wenn er den
Platz wechselt. Bei 0 % bleibt die Show dunkel. Die Standnummer und
**Identify** sind weiterhin sichtbar.

### Änderungen zurücknehmen

- **Entwurf verwerfen:** Wähle in **Room** die Aktion **Reset draft to current release**.
- **Frühere Show spielen:** Wähle in **Release** unter **History** bei der
  gewünschten Revision **Restore previous**. Der Manager übernimmt deren
  Raumplan und Lichtfolge. Für jede Platznummer übernimmt er den Stand der
  laufenden Show. War der Platz dort nicht enthalten, weise ihm einen Stand
  zu. Prüfe auch umbenannte Plätze. **Approve restore** erstellt
  eine neue Revision. Dein Entwurf bleibt erhalten. Steht ein Start bevor,
  warte zuerst die Startzeit ab.

## Wenn ein Stand ausfällt

Jeder Stand fragt den Manager über HTTPS alle fünf Sekunden nach Uhrzeit,
Standnummer, Identify und Freigabe. Antwortet der Manager nicht, steigt die
Wartezeit zwischen den Versuchen auf bis zu 60 Sekunden. Nach einem Neustart
ohne Netzzeit beginnt die gespeicherte Show nach 30 Sekunden am Anfang.
Sobald der Stand die Uhrzeit kennt, springt er an die passende Stelle.

Beim Start zeigt der Streifen kurz die Standnummer. Ohne passende Freigabe
läuft die Offline-Animation. Nur dann zeigt das letzte Pixel den Status an:

| Farbe | Bedeutung |
| --- | --- |
| Lila | Der Stand hat keine WLAN-Verbindung. |
| Bernstein | Der Stand wartet auf eine Antwort des Managers. |
| Rot | Der Standschlüssel fehlt oder der Manager lehnt den Stand ab. |

## Vor der Veranstaltung

- [ ] Prüfe Rot, Grün, Blau und Weiß einzeln an drei Ständen.
- [ ] Lass den lila Puls in der Reihenfolge A, B, C laufen. Versetze C nach
      links und gib den geänderten Raumplan frei. Schalte Laptop und
      Reiserouter aus. Der Puls muss weiter in der Reihenfolge C, A, B laufen.
- [ ] Teste ein [Firmware-Update](docs/firmware.md#firmware-im-manager-verteilen)
      zuerst an einem Stand, der die Show spielt.
- [ ] Prüfe beim Aufbau einen harten Farbwechsel am entferntesten Platz.

## Betrieb und Technik

- [Manager sichern und wiederherstellen](docs/manager.md#sicherung)
- [Firmware signieren und verteilen](docs/firmware.md) und
  [einen Stand per USB aufrüsten oder retten](docs/rettung.md)
- [Firmware vor 0.4.0 mit dem Linux-Editor betreiben](docs/altgeraete.md)
- [ESPHome als separate Hardware-Referenz](docs/esphome.md)
- [Begriffe](GLOSSARY.md) und Entscheidungen zu
  [Synchronisation](docs/adr/0001-stands-keep-in-step-by-clock.md),
  [Standschlüsseln](docs/adr/0002-manager-is-the-authority-stands-hold-own-key.md)
  und [Signaturen](docs/adr/0005-sign-firmware-in-a-protected-github-environment.md)
