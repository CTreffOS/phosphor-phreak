# Linux-Editor

Mit dem GTK-Editor kannst du ohne Netz eine Show entwerfen und drei Stände
simulieren. Nur [Firmware vor 0.4.0](altgeraete.md) empfängt Freigaben vom
Editor. Für aktuelle Stände baust du den Entwurf im [Manager](../README.md)
unter **Room** und **Timeline** nach. Der Manager kann keine Projektdateien
des Editors importieren.

## Editor starten

Für das Flatpak brauchst du Rust und `org.gnome.Platform//51`.
Baue das Paket im Projektverzeichnis mit
`sh editor/build-bundle.sh PhosphorPhreak.flatpak`. Auf dem Wartungslaptop:

```sh
flatpak install --user ./PhosphorPhreak.flatpak
flatpak run de.aufsteller.PhosphorPhreak
```

Für den Start aus dem Checkout benötigt der Editor GTK ab 4.10,
libadwaita ab 1.5, PyGObject, Pycairo und
OpenSSL 3. Zuerst `sh editor/build-engine.sh` ausführen, dann
`/usr/bin/python3 editor/editor.py`.

## Raumplan und Timeline anlegen

Mit dem Plus neben **Room map** die Gesamtzahl der Plätze festlegen und
mit **Set plan size** bestätigen. Der Raumplan lässt sich auf bis zu 255 Plätze
erweitern. Die nummerierten Plätze lassen sich im Raumplan verschieben.
Um einen Platz aus der Show zu nehmen, **In this show** abwählen.
Nummer und Position bleiben erhalten. **↑ Set room reference** oben im
Raumplan benennt, wohin die obere Kante zeigt, etwa zur Bühne.

Im Reiter **Timeline** bis zu 32 Abschnitte mit **Solid**, **Fade** oder
**Pulse** anlegen, Dauer, Laufrichtung, Breite und die zwei Farben ändern.
Farben sind vier Hex-Bytes `RRGGBBWW`; `000000b8` verwendet nur den
Weißkanal. **Apply cue** übernimmt eine Bearbeitung in den Entwurf.
**Preview timeline** spielt den Entwurf lokal ab. Unter **Presets** lässt
sich eine Vorlage im Raumplan ausprobieren. **Append** hängt die Vorlage
an die Timeline an. **Replace timeline** ersetzt die bisherigen Abschnitte.

**Save plan…** im Hauptmenü speichert Raumplan, Gerätezuordnung, Bezugspunkt
und Timeline gemeinsam. Frühere Raumpläne lassen sich als Projekt mit dem lila
Standardpuls öffnen.

## Drei Stände simulieren

Lege drei Plätze an und speichere den Entwurf vor der Simulation.

**Fleet → Simulate 3 stands** übt Zuordnung und Freigabe ohne Hardware, WLAN
oder Flottenschlüssel: Stand A, B und C je einem Platz zuweisen, **Review
release…** wählen und bestätigen. **Identify**, **Take offline** und
**Bring online** simulieren Blinken, Ausfall und Wiedereinstieg. **End
simulation** stellt den ursprünglichen Entwurf wieder her.

Vergleiche beim Nachbauen im Manager zuerst die Ausrichtung des Plans,
die Positionen und die enthaltenen Plätze. Prüfe dann Reihenfolge, Dauer,
Richtung, Pulsbreite und beide Farben einschließlich Weißkanal. Ordne die
echten Stände anhand ihrer Aufkleber zu.
