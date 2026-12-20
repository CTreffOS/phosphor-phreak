# Ältere Firmware (vor 0.4.0)

Firmware vor 0.4.0 kennt den Manager nicht. Sie erhält Freigaben und
Firmware-Updates vom Linux-Editor im Wartungs-WLAN, und die Stände halten
sich per ESP-NOW im Takt. Shows mit mehr als 35 Plätzen benötigen dort auf
allen Teilnehmern Firmware ab 0.3.2. Für den Betrieb mit dem Manager jeden
Stand per USB auf 0.4.0 oder neuer bringen
(siehe [Show-Firmware per USB einrichten](usb.md)).

## Einrichtungs-Hotspot und `enroll.py`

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

## Show mit dem Editor freigeben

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

## Firmware-OTA mit dem Editor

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
