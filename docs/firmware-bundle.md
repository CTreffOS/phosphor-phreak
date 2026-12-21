# Firmware-Bundle, Format 1

Ein Bundle enthält denselben signierten Anwendungsstand für [USB setup](usb.md),
[USB upgrade](rettung.md) und Netzwerk-Updates. Es enthält keine Standidentität,
WLAN-Zugangsdaten oder privaten Schlüssel. Signierte Anwendungen behalten ihre
bisherige ESP-IDF-v2-Signatur; zusätzlich schützt eine Manifest-Signatur alle
USB-Dateien. Die Freigabe- und Signierregeln in [Firmware](firmware.md) gelten
weiterhin. Die Veröffentlichung wird allein durch das Erstellen eines geschützten
Versionstags autorisiert ([ADR 0006](adr/0006-protected-tags-authorize-firmware-bundles.md)).

## Lokal zusammenstellen

Zuerst einen [signierten Build](firmware.md#alternativ-lokal-bauen-und-signieren)
mit stabiler Version `MAJOR.MINOR.PATCH` ohne `v` erzeugen. Danach im
Projektverzeichnis:

```sh
uv run --locked python -m firmware.bundle \
  --build "$PWD/firmware/build/signed" \
  --key "$HOME/.config/phosphor-phreak/firmware-signing.pem" \
  --source-commit "$(git rev-parse HEAD)" \
  --output "$PWD/firmware-0.4.0.zip"
```

`--source-commit` ist der vollständige, kleingeschriebene 40-Hex-Commit des
tatsächlich gebauten Quellstands. Der Aufrufer muss diese Zuordnung sicherstellen.
Die Version wird nicht separat eingegeben, sondern aus der geprüften Anwendung
übernommen (höchstens 31 ASCII-Bytes). `--output` muss neu sein; vorhandene Dateien
werden nicht überschrieben. Erneutes Signieren oder geänderte Support-Dateien
unter einer veröffentlichten Version sind kein zulässiger Ersatz: neue Version
verwenden. Der Manager behält Versionsreservierungen auch nach Dateilöschung.

Der Befehl liest ausschließlich diese Build-Ausgaben; er führt keine Skripte oder
Dateien aus dem Build aus und benötigt keinen Manager:

| Build-Datei | Bundle-Datei |
| --- | --- |
| `signed.bin` | `application.bin` |
| `bootloader/bootloader.bin` | `bootloader.bin` |
| `partition_table/partition-table.bin` | `partition-table.bin` |
| `ota_data_initial.bin` | `ota-data.bin` |

Zusätzlich muss `phosphor_phreak.bin` exakt dem Anwendungsteil von `signed.bin`
vor dessen 4096-Byte-Signatursektor entsprechen. Nach dem Zusammenstellen wird
das vollständige Bundle mit dem öffentlichen Teil desselben Schlüssels geprüft,
bevor die Ausgabedatei angelegt wird. Für isolierte Signierjobs muss der Aufrufer
diesen Code und seine Abhängigkeiten aus einer vertrauenswürdigen Quelle
bereitstellen, nicht Skripte aus einem Build-Artefakt ausführen.

## Archiv und Manifest

ZIP, höchstens 3 MiB, genau sechs reguläre Dateien im Wurzelverzeichnis:
`manifest.json`, `manifest.sig` und die vier Dateien aus der Tabelle.
Nur gespeicherte oder Deflate-komprimierte Einträge sind erlaubt. Keine doppelten,
verschachtelten, verschlüsselten oder zusätzlichen Einträge; insbesondere keine
Symlinks oder Identitäts-/NVS-Dateien. Das Archiv wird nicht auf Dateipfade entpackt.
Für jede Datei gilt schon vor dem Dekomprimieren eine eigene Größenobergrenze.

`manifest.json` ist höchstens 8192 Bytes lang. Seine kanonische JSON-Kodierung
entspricht Python `json.dumps(value, sort_keys=True, separators=(",", ":"),
ensure_ascii=True).encode()`, ohne Zeilenumbruch. Doppelte und unbekannte
Schlüssel sind unzulässig. Das Objekt besitzt genau:

- `schema`: Integer `1`, nicht Boolean.
- `version`: stabile Version der Anwendung, ohne Präfix, Vorabversion oder
  führende Nullen.
- `source_commit`: vollständiger kleingeschriebener 40-Hex-Commit.
- `files`: Liste mit genau einem Eintrag je Rolle aus der folgenden Tabelle.

Jeder Dateieintrag besitzt genau `role`, `name`, `address`, `size`, `sha256`.
Adressen und Größen sind JSON-Integer, keine Booleans oder Fließkommazahlen.
`size` stimmt mit der vollständigen Dateigröße überein; `sha256` ist der
kleingeschriebene 64-Hex-Hash aller Dateibytes.

| `role` | `name` | `address` (hier hexadezimal) | Größe |
| --- | --- | --- | --- |
| `application` | `application.bin` | `0x20000` | 1 bis 1.966.080 Bytes einschließlich ESP-IDF-Signatur |
| `bootloader` | `bootloader.bin` | `0x0` | 1 bis 32.768 Bytes |
| `partition_table` | `partition-table.bin` | `0x8000` | 3072 oder 4096 Bytes |
| `ota_data` | `ota-data.bin` | `0xf000` | genau 8192 Bytes `0xff` |

Die Partitionstabelle enthält genau die fünf Einträge aus
[`firmware/partitions.csv`](../firmware/partitions.csv), mit gleichen Namen,
Typen, Untertypen, Adressen, Größen und Flags `0`. Ein vorhandener ESP-IDF-
MD5-Prüfeintrag muss stimmen; der Rest ist `0xff`. Die Anwendung muss sämtliche
bisherigen Signatur-, Chip-, Projekt-, Slot- und Wiederherstellungsprüfungen
erfüllen, einschließlich `PP-USB-RECOVERY-PROTOCOL-4`. Der ESP32-C3-Bootloader
braucht einen ESP-IDF-Bootloader-Deskriptor im DRAM, gültige RAM-Segmente
ohne überlappende Ladeadressen,
einen Einsprungpunkt im geladenen IRAM, eine gültige Prüfsumme und den
angehängten SHA-256-Digest ohne weitere Daten. Eine Manifest-Signatur
beweist nicht, dass ein Bootloader auf unbekannter Hardware funktioniert.

`manifest.sig` enthält genau die rohe 384-Byte-Signatur über sämtliche Bytes
von `manifest.json`: RSA-3072 mit PKCS#1 v1.5 und SHA-256, über die etablierte
Bibliothek `cryptography`, mit demselben vertrauenswürdigen Schlüssel wie die
Anwendung. Keine selbst implementierten Kryptoprimitiven.

## Python-Schnittstelle

`firmware.bundle.verify(data: bytes, pem: bytes) -> dict` prüft das gesamte Bundle
oder wirft `ValueError`. Der öffentliche PEM-Schlüssel muss RSA-3072 sein.
`MAX_BUNDLE_SIZE` ist `3 * 1024 * 1024`. `load(path, pem)` liest zusätzlich nur
bis zu dieser Grenze plus einem Byte.

Das Ergebnis enthält `manifest` (dict), `files` (Dateiname → bytes),
`application` (bytes), `version` und `source_commit` (str) sowie `identity` (str).
`identity` ist SHA-256 über die kanonischen signierten Manifestbytes, gefolgt von
den vollständigen Dateibytes in der festen Rollenreihenfolge `application`,
`bootloader`, `partition_table`, `ota_data`. Die signierten Größen machen die
Dateigrenzen eindeutig. ZIP-Reihenfolge, Kompression, Zeitstempel und Signaturbytes
selbst verändern diese Identität nicht. Veränderte Manifest- oder Dateiinhalte
verändern sie auch dann, wenn die Anwendung identisch bleibt.

Vor Flotteneinsatz sind USB setup, USB upgrade, Wiedergabe und ein einzelnes
Netzwerk-Update auf echter Hardware zu prüfen. Softwaretests ersetzen diese
Abnahme nicht.
