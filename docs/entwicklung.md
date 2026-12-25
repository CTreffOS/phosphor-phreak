# Lokal entwickeln und testen

Führe die Befehle im Projektverzeichnis aus. Für die Tests brauchst du
Rust, einen C-Compiler, Node.js und [uv](https://docs.astral.sh/uv/).
uv richtet Python 3.14 und die Abhängigkeiten aus `uv.lock` in `.venv` ein.
Falls du bereits einen lokalen Manager eingerichtet hast, beende ihn und
kopiere `manager.sqlite3` und `fleet.key` aus `.venv` nach `.manager-local`,
bevor du uv zum ersten Mal ausführst. uv kann eine alte `.venv` ersetzen.

```sh
uv sync --locked
```

Für den [lokalen Manager](#manager-lokal-starten) kannst du den folgenden
Testlauf überspringen. Für die Tests baust du zuerst die native Bibliothek:

```sh
sh firmware/build-engine.sh
cargo test --locked --manifest-path firmware/Cargo.toml
uv run --locked ruff check
uv run --locked ty check manager
uv run --locked python -m unittest discover -s tests
```

Der Manager braucht die native Rust-Bibliothek, um Shows zu kodieren.
Nach Änderungen an [engine.rs](../firmware/engine.rs) baust du die
Bibliothek und die WebAssembly-Vorschau neu und startest den Manager neu.

## Kurzbefehle mit just

Die häufigsten Abläufe stehen in `justfile` (setzt [just](https://just.systems/)
voraus). `just --list` zeigt alle Rezepte:

- `just engine` baut die native Bibliothek, `just wasm` die Vorschau
  für den Manager. `just test` baut die native Bibliothek und startet die Tests.
- `just firmware` baut die ESP32-C3-Firmware, `just firmware-signed` baut,
   signiert und prüft das signierte Image mit den Schlüsseln unter
   `~/.config/phosphor-phreak` und gibt den SHA-256 aus.
   Der Standardpfad `~/code/esp/scripts/v5.5.7/idf.sh` ist ein lokaler Wrapper.
   Bei einem anderen Setup `just idf=idf.py firmware` im aktivierten
   ESP-IDF-Environment verwenden oder `IDF` auf den eigenen Wrapper setzen.
- `just flash --bundle firmware-0.4.0.zip --public-key /pfad/firmware_public.pem`
  richtet einen Stand mit einem geprüften Bundle per USB ein. `just flash-loop`
  macht dasselbe nacheinander für mehrere Stände; `just flash-wifi` bzw.
  `just flash-loop-wifi` ersetzen zusätzlich einmalig das gespeicherte
  Testnetz. Zusätzliche Optionen wie `--port`, `--number` oder `--replace`
  werden durchgereicht. Alle `flash`-Rezepte benötigen `--bundle` und `--public-key`,
  z. B. `just flash-loop --bundle firmware-0.4.0.zip --public-key /pfad/firmware_public.pem --port /dev/ttyACM0`.
- `just upgrade /dev/ttyACM0` spielt den signierten Build per USB auf einen
  bereits eingerichteten Stand.
- `just tag v0.5.0` zeigt die letzten drei Commits von `upstream/main` und
  erstellt und pusht nach Bestätigung den Firmware-Tag (siehe
  [In GitHub Actions signieren](firmware.md#in-github-actions-signieren)).
  Ein anderer Remote-Name: `just upstream=NAME tag v0.5.0`.

Version und Schlüsselverzeichnis kannst du beim Aufruf setzen, etwa mit
`just idf=idf.py version=0.4.1 firmware` oder
`just idf=idf.py keys=/pfad/zu/schluesseln firmware-signed`.

## Manager lokal starten

Für die lokale Weboberfläche brauchst du Node.js 24 und pnpm.
Beim Bau des Container-Images führt Docker diese Schritte aus.

```sh
(
  cd manager/frontend || exit 1
  corepack enable pnpm
  pnpm install --frozen-lockfile --ignore-scripts
  pnpm test
  pnpm run build
)
```

Führe nach Änderungen an der Weboberfläche `pnpm run build` im Verzeichnis
`manager/frontend` erneut aus.

Für einen lokalen Test mit eigener Datenbank und eigenem Flottenschlüssel:

```sh
rustup target add wasm32-unknown-unknown
sh firmware/build-engine.sh
sh manager/build-wasm.sh
mkdir -p .manager-local
test -f .manager-local/fleet.key || (umask 077; set -C; openssl rand -hex 32 > .manager-local/fleet.key)
MANAGER_DATABASE=.manager-local/manager.sqlite3 MANAGER_FLEET_KEY=.manager-local/fleet.key \
  uv run --locked uvicorn --factory manager.app:create_app --workers 1
```

Die Live-Ansicht läuft unter <http://127.0.0.1:8000/>. Öffne zum Bearbeiten
<http://127.0.0.1:8000/admin>. Lokal ohne Traefik gibt es keine Passwortabfrage.
Eine neue Datenbank enthält einen Entwurf
ohne Plätze. Lege unter **Room** Plätze an und wähle in **Timeline** die
Vorschau **Draft** und **Play**. Dafür brauchst du weder Stände noch
Zugangsdaten zum VPS. Die Vorschau lädt
`manager/static/engine.wasm`. Für **USB setup** und **USB upgrade** die
Browser-Bibliothek wie im [Container-Image](manager.md) lokal bereitstellen:

```sh
mkdir -p manager/static/usb
cp manager/frontend/node_modules/esptool-js/bundle.js manager/static/usb/esptool.js
cp manager/frontend/node_modules/esptool-js/LICENSE manager/static/usb/ESPLICENSE
```

Den öffentlichen Prüfschlüssel konfigurieren und ein [signiertes Bundle
importieren](firmware.md#firmware-bundle-importieren).

## Browser-Tests

Optionale Browser-Tests mit Chromium. Die Skripte starten einen temporären Manager auf
localhost mit synthetischen Ständen; für die Laufzeit ist Playwright nicht nötig.

```sh
sh firmware/build-engine.sh
sh manager/build-wasm.sh
uv run --locked --group browser playwright install chromium --only-shell
uv run --locked --group browser python tests/browser_public.py
uv run --locked --group browser python tests/browser_device_test_retry.py
uv run --locked --group browser python tests/browser_firmware_download.py
uv run --locked --group browser python tests/browser_usb_bundles.py
```
