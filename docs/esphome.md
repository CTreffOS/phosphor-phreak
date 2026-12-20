# ESPHome als Hardware-Referenz

Die ESPHome-Referenz zeigt beim Start einen Regenbogen mit 25 % Helligkeit.
Für synchronisierte Shows verwende die [Show-Firmware](usb.md).

Alle 35 Referenzgeräte verwenden dieselbe Firmware. Jedes Gerät hängt die
letzten sechs Stellen seiner WLAN-MAC an den Namen an, etwa `aufsteller-a1b2c3`.
Nur der erste Build benötigt Internet. Am Veranstaltungsort reicht ein
Rechner mit ESPHome im lokalen Netz. Home Assistant ist optional.

## Ein Gerät per USB einrichten

Das Profil `nologo_esp32c3_super_mini` setzt einen ESP32-C3 Super Mini
mit 4 MB Flash voraus. GPIO3 steuert den Dateneingang DIN eines Streifens
mit zwölf SK6812-RGBW-Pixeln. Die Kanalreihenfolge ist `GRBW`.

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
