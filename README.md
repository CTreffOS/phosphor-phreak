# Phosphor Phreak

## Grafischer Raumplan

Phosphor Phreak unterstützt Raumpläne für 1 bis 255 Aufsteller. Shows mit mehr
als 35 Plätzen benötigen auf allen Teilnehmern Firmware ab 0.3.2.
Der Linux-Editor und die ESP32-C3-Firmware verwenden denselben Rust-Effektcode.
Das Wartungs-WLAN wird für Aufbau und Updates benötigt. Im Spielbetrieb
tauschen die Geräte Takt und freigegebene Shows direkt über ESP-NOW aus.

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
Nummer und Position bleiben erhalten.
Im Reiter **Timeline** bis zu 32 Abschnitte mit **Solid**, **Fade** oder
**Pulse** anlegen, Dauer, Laufrichtung, Breite und die zwei Farben ändern.
Farben sind vier Hex-Bytes `RRGGBBWW`; `000000b8` verwendet nur den
Weißkanal. **Apply cue** übernimmt eine Bearbeitung in den Entwurf.
**Preview timeline** spielt den Entwurf lokal ab. Unter **Presets** lässt
sich eine Vorlage im Raumplan ausprobieren. **Append** hängt die Vorlage
an die Timeline an. **Replace timeline** ersetzt die bisherigen Abschnitte.
**Save plan…** im Hauptmenü speichert Raumplan, Gerätezuordnung und Timeline
gemeinsam. Frühere Raumpläne lassen sich als Projekt mit dem lila
Standardpuls öffnen.

## Show-Firmware per USB einrichten

Voraussetzung: ESP-IDF 5.5.6 mit aktiviertem Build-Environment für ESP32-C3,
Rust mit `rustup target add riscv32imc-unknown-none-elf` sowie Python mit
PyYAML. Der Build geht von 4 MB Flash und einem SK6812-Streifen mit zwölf
GRBW-Pixeln an GPIO3 aus. Diese Annahmen am ersten Board prüfen.

1. `cp -n secrets.example.yaml secrets.yaml` und die lokalen WLAN-Zugangsdaten
   eintragen. Den 2,4-GHz-Accesspoint auf einen festen Kanal stellen und
   Client-Isolation ausschalten. Der Rechner muss UDP-Port 40403 für die
   Statusmeldungen empfangen und TCP-Port 80 der Geräte erreichen können.
2. `python firmware/provision.py --channel 6` (statt 6 den tatsächlichen
   Kanal verwenden). Das erzeugt einmalig `fleet.key` und schreibt die
   privaten Build-Einstellungen. **Denselben Schlüssel aufbewahren** und
   dasselbe Image für die ganze Flotte verwenden. Firmware-Binaries enthalten
   die lokalen Zugangsdaten; nicht öffentlich verteilen.
3. `idf.py -C firmware set-target esp32c3`, dann
   `idf.py -C firmware -DPROJECT_VER=0.3.3 build`. Den ersten Stand mit
   `idf.py -C firmware -p /dev/ttyACM0 flash monitor` über USB einrichten.
   Beim Wechsel von ESPHome ist dieser USB-Schritt wegen der eigenen
   Partitionstabelle erforderlich.

### WLAN ohne erneuten USB-Flash wechseln

Nach normalem Start **BOOT** etwa fünf Sekunden halten und loslassen,
ohne RESET zu drücken. Ohne freigegebene Show öffnet der Stand die
Einrichtung auch automatisch, wenn er beim Start innerhalb von 45 Sekunden
keine IP erhält. Im Einrichtungsmodus pausiert die Show.

Am Rechner mit `fleet.key` zeigt `python3 firmware/setup_password.py <MAC>`
das individuelle Hotspot-Passwort. Ab 0.3.1 verwenden Hotspot und DHCP-Hostname
denselben Namen. Firmware 0.3.2 kombiniert 64 Farbnamen mit 64 Lichtmotiven,
z. B. `Phosphor-Berry-Bolt-2D9588`. Beim Update von 0.3.1 können sich
die Wörter ändern; MAC, Zuordnung und Hotspot-Passwort bleiben gleich. Die beiden Wörter
entsprechen dem Gerätenamen im Editor. Mit dem angezeigten Hotspot verbinden,
**http://192.168.4.1/** öffnen und Netzname, Passwort sowie den festen
2,4-GHz-Kanal (1–11) eingeben. Unterstützt wird WPA2-Personal, nicht
802.1X. Sobald der Stand eine IP bekommt, speichert er die Einstellungen.
Bei einem Fehlversuch erscheint der Hotspot erneut; die vorherige
bestätigte Konfiguration bleibt erhalten. Ohne Eingabe startet der
Stand nach zehn Minuten neu. Anschließend den Laptop mit dem Ziel-WLAN
verbinden und im Editor die Geräteerkennung prüfen.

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
Einrichtungsseite belegt die Übermittlung; den Beitritt im Reiter **Fleet**
auf dem Zielnetz prüfen.

## Show freigeben

Ohne Hardware: **Fleet → Simulate 3 stands** öffnet einen separaten
Übungsplan. Stand A, B und C jeweils einem Platz zuweisen, **Review release…**
wählen und die Freigabe bestätigen. Die drei Leuchten zeigen die freigegebene
Show. **Identify** lässt den gewählten Stand blinken. **Take offline** und
**Bring online** simulieren
einen Ausfall und Wiedereinstieg. **End simulation** stellt den ursprünglichen
Entwurf wieder her. Der Übungsmodus benötigt weder WLAN noch Flottenschlüssel.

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
   der Wert wird gespeichert und über Funk weitergegeben. Anschließend dürfen
   Editor und Accesspoint abgeschaltet werden. Die Geräte bleiben auf ihrem
   festgelegten Funkkanal. Direktkontakt im Raum ist Voraussetzung; es gibt
   keine garantierte Funkreichweite oder feste Echtzeitgrenze.

Ab Firmware 0.3.3 wartet ein zugewiesener Stand beim Kaltstart mit gespeicherter
Mehrgeräte-Show bis zu zwei Sekunden auf seine Gruppe. Ohne Funkkontakt
startet er die Show am Anfang. Sobald er einen spielenden Nachbarn mit
derselben Show hört, übernimmt er dessen Zeitposition. Laufende Geräte
spielen bei Funklücken lokal weiter.
Nachzügler beziehen eine neuere freigegebene Fassung stückweise von ihren
Nachbarn. Ein nur im Editor getesteter Entwurf wird nicht weiterverteilt.

## Firmware-OTA und Abnahme

Im Wartungs-WLAN unter **Fleet** den Flottenschlüssel öffnen und im Hauptmenü
**Maintenance…** wählen. Mit **Choose image…** das reine App-Image
`firmware/build/phosphor_phreak.bin` öffnen. Mit **Test firmware…** das
Image zuerst auf einem Stand prüfen, der die freigegebene Show abspielt.
Beim Update auf 0.3.3 überschreibt
`idf.py -C firmware -DPROJECT_VER=0.3.3 build` eine im Build-Verzeichnis
gespeicherte ältere Versionsnummer. Der Editor wartet auf eine neue Boot-ID, den
erwarteten Firmware-Build und die Rückkehr zur freigegebenen Show.
Erst dann bestätigt er den neuen OTA-Slot. Bleibt diese Bestätigung aus
und existiert ein gültiger vorheriger Slot, startet das Gerät nach zwei
Minuten wieder mit der alten Firmware.
**Roll out firmware…** erlaubt anschließend dasselbe Image für die weiteren
Geräte, nacheinander. Beim ersten Fehler stoppt die Verteilung. USB bleibt
der Rückweg für einen nicht mehr per WLAN erreichbaren Stand.

Abnahme mit drei Geräten: alle vier Farbkanäle einzeln prüfen. Den lila
Puls auf A-B-C spielen, C nach links versetzen und den neuen Raumplan
freigeben. Bei ausgeschaltetem Laptop und Accesspoint muss die Reihenfolge
C-A-B erhalten bleiben. Taktgeber ausschalten, einen Nachzügler einschalten,
die Gruppe neu starten und das Firmware-OTA einmal real durchführen. Beim
Veranstaltungsaufbau auch einen harten Farbwechsel am entferntesten Platz
prüfen. Softwaretests ersetzen diesen Funk- und Hardwaretest nicht.

Lokale Tests (C-Compiler und OpenSSL-Entwicklungsdateien erforderlich):
`sh editor/build-engine.sh && python3 -m unittest discover -s tests -v`.

## ESPHome als Hardware-Referenz

Die folgenden Schritte betreffen die separate ESPHome-Referenz mit lokalem
Regenbogen. Sie implementiert das Show-Protokoll des Editors nicht.

Alle 35 Geräte verwenden dieselbe Firmware. Beim Start hängt jedes Gerät die letzten sechs Stellen seiner WLAN-MAC an den Namen an, z. B. `aufsteller-a1b2c3`. Ein Rechner mit ESPHome schiebt Updates ins lokale Netz; Home Assistant und Internetzugang am Veranstaltungsort sind dafür nicht nötig. Der erste Build benötigt Internet.

## Ein Gerät per USB einrichten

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

## OTA nachweisen

1. In `aufsteller.yaml` die Projektversion von `0.1.0` auf `0.1.1` setzen. USB für die Loganzeige eingesteckt lassen.
2. Per WLAN aktualisieren, dabei ausdrücklich die Geräteadresse angeben:

   ```sh
   esphome compile aufsteller.yaml
   esphome upload aufsteller.yaml --device aufsteller-a1b2c3.local
   ```

3. Mit `esphome logs aufsteller.yaml --device /dev/ttyACM0` das serielle Log öffnen und kurz Reset drücken. Projektversion `0.1.1` und erneute WLAN-Verbindung prüfen. Erst dann die restlichen Geräte einrichten. Falls `.local` nicht aufgelöst wird, die IP aus dem Router verwenden.

## Weitere Versionen verteilen

Zuerst ein Testgerät wie oben aktualisieren und die Funktion prüfen. Für die anderen Geräte `flotte.example.txt` nach `flotte.txt` kopieren und je Zeile einen Hostnamen oder eine reservierte DHCP-IP eintragen. Dann mit aktivierter Python-Umgebung:

```sh
bash rollout.sh flotte.txt
```

Das Skript baut einmal und lädt nacheinander hoch. Beim ersten Uploadfehler stoppt es. Schon aktualisierte Geräte bleiben auf der neuen Version. Für den nächsten Versuch eine Liste der ausstehenden Geräte übergeben. Eine erfolgreiche Übertragung bestätigt noch nicht die Funktion der neuen Version.

Den USB-Anschluss am Gehäuse zugänglich lassen: Der ESPHome-Safe-Mode hilft bei wiederholten Fehlstarts, falsche WLAN-Zugangsdaten können aber einen erneuten USB-Flash erfordern.
