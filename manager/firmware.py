"""Signed ESP32-C3 applications. Uploading never changes stand state."""

import base64
import hashlib
import io
import json
import struct
import zipfile
from pathlib import Path

import espsecure
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from esptool import FatalError
from esptool.bin_image import ESP32C3FirmwareImage

SLOT = 1_966_080
RECOVERY_MARKER = b"PP-RECOVERY-PROTOCOL-4"
USB_RECOVERY_MARKER = b"PP-USB-RECOVERY-PROTOCOL-4"
SIZE_ERROR = f"Signed image exceeds the {SLOT:,}-byte slot."
MAX_BUNDLE_SIZE = 3 * 1024 * 1024
SCHEMA = """
-- Rollout history can reference the identity permanently; active work should
-- reference firmware_files so SQLite protects its bytes from deletion.
CREATE TABLE IF NOT EXISTS firmware_images (
    sha256 TEXT PRIMARY KEY, version TEXT NOT NULL, size INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS firmware_files (
    sha256 TEXT PRIMARY KEY REFERENCES firmware_images, image BLOB NOT NULL
);
-- Versions and bundle identities outlive deletable installation payloads.
CREATE TABLE IF NOT EXISTS firmware_bundles (
    version TEXT PRIMARY KEY, sha256 TEXT NOT NULL UNIQUE REFERENCES firmware_images,
    identity TEXT NOT NULL, source_commit TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS firmware_bundle_files (
    sha256 TEXT PRIMARY KEY REFERENCES firmware_files ON DELETE CASCADE,
    archive BLOB NOT NULL, manifest TEXT NOT NULL
);
"""


def public_key(path):
    try:
        pem = Path(path).read_bytes()
        key = serialization.load_pem_public_key(pem)
    except (OSError, ValueError):
        return None
    if isinstance(key, rsa.RSAPublicKey) and key.key_size == 3072:
        return key.public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)


def has_marker(app, marker):
    return any(marker in segment.data for segment in app.segments)


def image_has_marker(image, marker):
    if len(image) < 8192 or len(image) % 4096:
        return False
    try:
        return has_marker(ESP32C3FirmwareImage(io.BytesIO(image[:-4096])), marker)
    except (FatalError, RuntimeError, struct.error):
        return False


def validate(image, pem):
    if len(image) > SLOT:
        raise ValueError(SIZE_ERROR)
    # ESP-IDF trusts the public key in the running application's signature.
    # Require one canonical RSA block and pin its entire hardware key field.
    sector = image[-4096:]
    if (len(image) < 8192 or len(image) % 4096 or sector[:4] != b"\xe7\x02\0\0"
            or sector[1200:] != bytes(16) + b"\xff" * (4096 - 1216)
            or hashlib.sha256(sector[36:812]).digest() != espsecure._digest_sbv2_public_key(io.BytesIO(pem))):
        raise ValueError("Expected one trusted ESP-IDF v2 RSA signature.")
    try:
        espsecure.verify_signature_v2(False, None, io.BytesIO(pem), io.BytesIO(image))
    except FatalError:
        raise ValueError("Invalid firmware signature.") from None

    binary = image[:-4096]
    try:
        app = ESP32C3FirmwareImage(io.BytesIO(binary))
    except (FatalError, RuntimeError, struct.error):
        raise ValueError("Invalid ESP-IDF application.") from None
    if app.chip_id != 5:
        raise ValueError("Expected an ESP32-C3 application.")
    if (not app.segments or not app.append_digest or app.data_length is None
            or app.stored_digest != app.calc_digest
            or app.checksum != app.calculate_checksum()
            or any(len(s.data) % 4 for s in app.segments)):
        raise ValueError("Invalid application segments, checksum or digest.")
    if not has_marker(app, RECOVERY_MARKER):
        raise ValueError("Firmware lacks recovery protocol 4; use a recovery-capable build.")
    end = app.data_length + 32
    if binary[end:] != b"\xff" * (-end % 4096):
        raise ValueError("Unexpected data after the application.")
    descriptor = app.segments[0].data
    if len(descriptor) < 256 or descriptor[:4] != struct.pack("<I", 0xABCD5432):
        raise ValueError("Missing ESP-IDF application descriptor.")
    if descriptor[48:80].split(b"\0")[0] != b"phosphor_phreak":
        raise ValueError("Expected the phosphor_phreak project.")
    version, separator, _ = descriptor[16:48].partition(b"\0")
    if not separator or not version or not version.isascii() or not version.decode().isprintable():
        raise ValueError("Invalid application version.")
    return version.decode()


def upload(db, body, pem):
    if not pem:
        raise ValueError("Configure the firmware public key before uploading.")
    if isinstance(body, dict) and "bundle" in body:
        return upload_bundle(db, body, pem)
    if not isinstance(body, dict) or not isinstance(body.get("image"), str):
        raise ValueError("Send a signed application image.")
    try:
        image = base64.b64decode(body["image"], validate=True)
    except ValueError:
        raise ValueError("Invalid base64 application image.") from None
    version = validate(image, pem)
    digest = hashlib.sha256(image).hexdigest()
    # Pre-bundle databases may already have several identities for this version.
    history = {row["sha256"] for row in db.execute(
        "SELECT sha256 FROM firmware_images WHERE version = ?", (version,))}
    if history and digest not in history:
        raise ValueError("Firmware version is permanently reserved for different image bytes.")
    db.execute("INSERT OR IGNORE INTO firmware_images VALUES (?, ?, ?)", (digest, version, len(image)))
    added = db.execute("INSERT OR IGNORE INTO firmware_files VALUES (?, ?)", (digest, image))
    return {"sha256": digest, "version": version, "size": len(image)}, added.rowcount


def upload_bundle(db, body, pem):
    from firmware.bundle import verify

    if set(body) != {"bundle"} or not isinstance(body["bundle"], str):
        raise ValueError("Send one signed firmware bundle.")
    try:
        data = base64.b64decode(body["bundle"], validate=True)
    except ValueError:
        raise ValueError("Invalid base64 firmware bundle.") from None
    if len(data) > MAX_BUNDLE_SIZE:
        raise ValueError("Firmware bundle exceeds the 3 MiB limit.")
    verified = verify(data, pem)
    image = verified["application"]
    digest = hashlib.sha256(image).hexdigest()
    version = verified["version"]
    reserved = db.execute("SELECT identity FROM firmware_bundles WHERE version = ?", (version,)).fetchone()
    if reserved and reserved["identity"] != verified["identity"]:
        raise ValueError("Firmware version is permanently reserved for a different bundle.")
    if db.execute("SELECT 1 FROM firmware_images WHERE version = ? AND sha256 != ?",
                  (version, digest)).fetchone():
        raise ValueError("Firmware version conflicts with legacy image history.")
    db.execute("INSERT OR IGNORE INTO firmware_images VALUES (?, ?, ?)", (digest, version, len(image)))
    db.execute("INSERT OR IGNORE INTO firmware_files VALUES (?, ?)", (digest, image))
    db.execute("INSERT OR IGNORE INTO firmware_bundles VALUES (?, ?, ?, ?)",
               (version, digest, verified["identity"], verified["source_commit"]))
    added = db.execute("INSERT OR IGNORE INTO firmware_bundle_files VALUES (?, ?, ?)",
                       (digest, data, json.dumps(verified["manifest"])))
    return bundle_identity(db, digest, version, len(image)), added.rowcount


def bundle_identity(db, digest, version, size):
    row = db.execute("SELECT identity, source_commit FROM firmware_bundles"
                     " JOIN firmware_bundle_files USING (sha256) WHERE sha256 = ?", (digest,)).fetchone()
    result = {"sha256": digest, "version": version, "size": size,
              "usb_recovery": True}
    if row:
        result.update(bundle=True, bundle_id=row["identity"], source_commit=row["source_commit"])
    return result


def listing(db):
    # `usb_recovery`: it consumes the USB recovery marker, so a USB setup or
    # USB upgrade can install it.
    return [
        bundle_identity(db, row["sha256"], row["version"], row["size"]) |
        {"usb_recovery": image_has_marker(row["image"], USB_RECOVERY_MARKER)}
        for row in db.execute(
            "SELECT sha256, version, size, image FROM firmware_images JOIN firmware_files USING (sha256)"
            " ORDER BY firmware_files.rowid DESC"
        )
    ]


def bundle_file(db, digest, name):
    row = db.execute("SELECT archive, manifest FROM firmware_bundle_files WHERE sha256 = ?", (digest,)).fetchone()
    if not row:
        return None
    manifest = json.loads(row["manifest"])
    if name == "manifest.json":
        return manifest
    if name not in {file["name"] for file in manifest["files"]}:
        return None
    with zipfile.ZipFile(io.BytesIO(row["archive"])) as archive:
        return archive.read(name)


def image(db, digest):
    row = db.execute("SELECT image FROM firmware_files WHERE sha256 = ?", (digest,)).fetchone()
    return row["image"] if row else None
