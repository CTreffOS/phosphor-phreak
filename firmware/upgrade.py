"""Install a verified bundle or local signed build on an already set-up stand."""

import argparse
import hashlib
import json
import secrets
import tempfile
from pathlib import Path

from firmware.bundle import load
from firmware.provision import run_esptool
from manager.firmware import USB_RECOVERY_MARKER, image_has_marker, public_key, validate


def main(argv=None, *, esptool=run_esptool):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--bundle", type=Path, help="complete signed firmware bundle ZIP")
    source.add_argument("--build", type=Path, help="signed ESP-IDF build directory (local fallback)")
    parser.add_argument("--public-key", type=Path, required=True, help="trusted RSA-3072 public PEM")
    parser.add_argument("--port", required=True, help="serial port of the existing stand")
    args = parser.parse_args(argv)
    pem = public_key(args.public_key)
    if not pem:
        parser.error("Expected a trusted RSA-3072 public key.")
    bundle = None
    try:
        if args.bundle:
            bundle = load(args.bundle, pem)
            image, version = bundle["application"], bundle["version"]
        else:
            config = json.loads((args.build / "config/sdkconfig.json").read_text())
            required = dict(SECURE_SIGNED_ON_UPDATE_NO_SECURE_BOOT=True,
                            SECURE_SIGNED_APPS_RSA_SCHEME=True, BOOTLOADER_APP_ROLLBACK_ENABLE=True,
                            SECURE_BOOT=False, SECURE_FLASH_ENC_ENABLED=False)
            if not isinstance(config, dict) or any(config.get(k) is not v for k, v in required.items()):
                parser.error("Build with sdkconfig.defaults and sdkconfig.signed.")
            image = (args.build / "signed.bin").read_bytes()
            version = validate(image, pem)
            if not image_has_marker(image, USB_RECOVERY_MARKER):
                parser.error("The signed image cannot consume the PPR4 USB recovery marker.")
            if image[:-4096] != (args.build / "phosphor_phreak.bin").read_bytes():
                parser.error("signed.bin does not match this build.")
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(f"Installing {version} SHA-256 {hashlib.sha256(image).hexdigest()}", flush=True)
    # Keep the bootloader, partition table and identity. The verified image
    # consumes this marker and clears only its trial-related NVS keys.
    # Clear both boot selectors so even a stand using ota_1 starts ota_0.
    with tempfile.TemporaryDirectory() as folder:
        if bundle:
            table = bundle["files"]["partition-table.bin"]
            existing = Path(folder) / "partition-table.bin"
            esptool(["--chip", "esp32c3", "--port", args.port, "--after", "no-reset",
                     "read-flash", "0x8000", hex(len(table)), str(existing)])
            try:
                matches = existing.read_bytes() == table
            except OSError as error:
                parser.error(f"Cannot read the stand's partition table: {error}")
            if not matches:
                parser.error("The stand has another partition layout; nothing was written.")
        marker = Path(folder) / "recovery.bin"
        marker.write_bytes(b"PPR4" + hashlib.sha256(image).hexdigest().encode("ascii") + secrets.token_bytes(16))
        esptool(["--chip", "esp32c3", "--port", args.port, "--after", "no-reset",
                 "write-flash", "0x12000", str(marker)])
        selector = Path(folder) / "otadata.bin"
        selector.write_bytes(b"\xff" * 8192)
        app = Path(folder) / "signed.bin"
        app.write_bytes(image)
        esptool(["--chip", "esp32c3", "--port", args.port, "--after", "hard-reset",
                 "write-flash", "0xf000", str(selector), "0x20000", str(app)])


if __name__ == "__main__":
    main()
