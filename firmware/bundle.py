"""Assemble and verify complete signed firmware bundles; never extract archives."""

import argparse
import hashlib
import io
import json
import re
import struct
import zipfile
import zlib
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from esptool import FatalError
from esptool.bin_image import ESP32C3FirmwareImage

from manager.firmware import MAX_BUNDLE_SIZE, SLOT, USB_RECOVERY_MARKER, image_has_marker, validate

MAX_MANIFEST_SIZE = 8192
ROLES = {
    "application": ("application.bin", 0x20000, SLOT),
    "bootloader": ("bootloader.bin", 0, 0x8000),
    "partition_table": ("partition-table.bin", 0x8000, 0x1000),
    "ota_data": ("ota-data.bin", 0xf000, 0x2000),
}
BUILD_FILES = {
    "application.bin": "signed.bin",
    "bootloader.bin": "bootloader/bootloader.bin",
    "partition-table.bin": "partition_table/partition-table.bin",
    "ota-data.bin": "ota_data_initial.bin",
}


def _json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate manifest JSON key.")
        result[key] = value
    return result


def _canonical(manifest):
    return json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def _bootloader(data):
    try:
        image = ESP32C3FirmwareImage(io.BytesIO(data))
    except (FatalError, RuntimeError, TypeError, struct.error):
        raise ValueError("Invalid ESP-IDF bootloader.") from None
    if (image.chip_id != 5 or not image.append_digest or image.data_length + 32 != len(data)
            or image.stored_digest != image.calc_digest or image.checksum != image.calculate_checksum()):
        raise ValueError("Invalid ESP32-C3 bootloader chip, length, checksum or digest.")
    # The ROM loads the second-stage bootloader into RAM before flash mapping.
    descriptor = entry = False
    ranges = []
    for segment in image.segments:
        # esptool pads segment.data on read, so check the declared length.
        size, = struct.unpack_from("<I", data, segment.file_offs + 4)
        start, end = segment.addr, segment.addr + size
        region = next((name for low, high, name in image.ROM_LOADER.MEMORY_MAP
                       if name in ("DRAM", "IRAM") and low <= start < end <= high), None)
        if not region or start % 4 or end % 4:
            raise ValueError("Invalid bootloader RAM segment.")
        if any(start < high and low < end for low, high in ranges):
            raise ValueError("Bootloader RAM segments overlap.")
        ranges.append((start, end))
        if region == "DRAM" and len(segment.data) >= 80 and segment.data[0] == 0x50:
            descriptor = True  # esp_bootloader_desc_t
        if region == "IRAM" and start <= image.entrypoint < end:
            entry = True
    if not descriptor or not entry or image.entrypoint % 2:
        raise ValueError("Missing bootloader descriptor or invalid entry point.")


def _partition_layout(data):
    expected = [
        (1, 2, 0x9000, 0x6000, b"nvs"),
        (1, 0, 0xf000, 0x2000, b"otadata"),
        (1, 0x40, 0x11000, 0x1000, b"identity"),
        (0, 0x10, 0x20000, 0x1e0000, b"ota_0"),
        (0, 0x11, 0x200000, 0x1e0000, b"ota_1"),
    ]
    entries = b"".join(struct.pack("<HBBII16sI", 0x50aa, *entry, 0) for entry in expected)
    if len(data) not in (0xc00, 0x1000) or not data.startswith(entries):
        raise ValueError("Bundle has an incompatible partition layout.")
    tail = data[len(entries):]
    if tail.startswith(b"\xeb\xeb"):
        checksum = b"\xeb\xeb" + b"\xff" * 14 + hashlib.md5(entries).digest()
        if not tail.startswith(checksum):
            raise ValueError("Invalid partition table checksum.")
        tail = tail[32:]
    if tail != b"\xff" * len(tail):
        raise ValueError("Unexpected partition table entries.")


def verify(data: bytes, pem: bytes) -> dict:
    """Verify all bytes and installation boundaries before returning any payload."""
    if not isinstance(data, bytes) or not 0 < len(data) <= MAX_BUNDLE_SIZE:
        raise ValueError(f"Firmware bundle must be at most {MAX_BUNDLE_SIZE} bytes.")
    try:
        key = serialization.load_pem_public_key(pem)
    except (ValueError, TypeError):
        raise ValueError("Expected a trusted RSA-3072 public key.") from None
    if not isinstance(key, rsa.RSAPublicKey) or key.key_size != 3072:
        raise ValueError("Expected a trusted RSA-3072 public key.")
    expected_names = {"manifest.json", "manifest.sig"} | {v[0] for v in ROLES.values()}
    limits = {name: limit for name, _, limit in ROLES.values()}
    limits |= {"manifest.json": MAX_MANIFEST_SIZE, "manifest.sig": 384}
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries) != len(expected_names) or {e.filename for e in entries} != expected_names:
                raise ValueError("Expected exactly the manifest, signature and four installation files.")
            for entry in entries:
                mode = entry.external_attr >> 16
                if (entry.orig_filename != entry.filename or entry.flag_bits & 1
                        or entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                        or mode & 0o170000 not in (0, 0o100000)
                        or not 0 < entry.file_size <= limits[entry.filename]):
                    raise ValueError("Invalid or oversized firmware bundle entry.")
            files = {entry.filename: archive.read(entry) for entry in entries}
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError, EOFError, OverflowError, zlib.error):
        raise ValueError("Invalid firmware bundle archive.") from None
    encoded = files.pop("manifest.json")
    signature = files.pop("manifest.sig")
    try:
        key.verify(signature, encoded, padding.PKCS1v15(), hashes.SHA256())
    except InvalidSignature:
        raise ValueError("Invalid bundle manifest signature.") from None
    try:
        manifest = json.loads(encoded, object_pairs_hook=_json_object)
    except (ValueError, UnicodeError, RecursionError):
        raise ValueError("Invalid bundle manifest JSON.") from None
    if (not isinstance(manifest, dict)
            or set(manifest) != {"schema", "version", "source_commit", "files"}
            or type(manifest["schema"]) is not int or manifest["schema"] != 1
            or _canonical(manifest) != encoded):
        raise ValueError("Expected canonical bundle manifest schema 1.")
    version, commit = manifest["version"], manifest["source_commit"]
    if (not isinstance(version, str) or len(version) > 31
            or not re.fullmatch(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", version)):
        raise ValueError("Expected a stable firmware version of at most 31 ASCII bytes.")
    if not isinstance(commit, str) or not re.fullmatch("[0-9a-f]{40}", commit):
        raise ValueError("Expected a full lowercase 40-hex source commit.")
    declared = manifest["files"]
    if not isinstance(declared, list) or len(declared) != len(ROLES):
        raise ValueError("Expected four installation roles.")
    seen = set()
    for entry in declared:
        if not isinstance(entry, dict) or set(entry) != {"role", "name", "address", "size", "sha256"}:
            raise ValueError("Invalid installation file metadata.")
        role = entry["role"]
        if not isinstance(role, str) or role not in ROLES or role in seen:
            raise ValueError("Unexpected or duplicate installation role.")
        seen.add(role)
        name, address, limit = ROLES[role]
        if (entry["name"] != name or type(entry["address"]) is not int or entry["address"] != address
                or type(entry["size"]) is not int or not 0 < entry["size"] <= limit
                or entry["size"] != len(files[name])
                or not isinstance(entry["sha256"], str)
                or entry["sha256"] != hashlib.sha256(files[name]).hexdigest()):
            raise ValueError("Installation file name, address, size or SHA-256 mismatch.")
    _bootloader(files["bootloader.bin"])
    _partition_layout(files["partition-table.bin"])
    if files["ota-data.bin"] != b"\xff" * 8192:
        raise ValueError("Expected erased initial OTA selector data.")
    app = files["application.bin"]
    if validate(app, pem) != version:
        raise ValueError("Application and bundle versions differ.")
    if not image_has_marker(app, USB_RECOVERY_MARKER):
        raise ValueError("Firmware cannot consume the PPR4 USB recovery marker.")
    identity = hashlib.sha256(encoded)
    for name, _, _ in ROLES.values():
        identity.update(files[name])
    return {"manifest": manifest, "files": files, "identity": identity.hexdigest(),
            "application": app, "version": version, "source_commit": commit}


def load(path, pem):
    """Read at most the archive limit plus one byte, then verify before use."""
    with Path(path).open("rb") as source:
        return verify(source.read(MAX_BUNDLE_SIZE + 1), pem)


def assemble(directory, private_key, source_commit):
    """Return a verified archive using only fixed build output filenames."""
    directory = Path(directory)
    key = serialization.load_pem_private_key(Path(private_key).read_bytes(), password=None)
    if not isinstance(key, rsa.RSAPrivateKey) or key.key_size != 3072:
        raise ValueError("Expected an RSA-3072 private PEM.")
    pem = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    files = {name: (directory / source).read_bytes() for name, source in BUILD_FILES.items()}
    app = files["application.bin"]
    if app[:-4096] != (directory / "phosphor_phreak.bin").read_bytes():
        raise ValueError("signed.bin does not match this build.")
    manifest = {
        "schema": 1, "version": validate(app, pem), "source_commit": source_commit,
        "files": [
            {"role": role, "name": name, "address": address, "size": len(files[name]),
             "sha256": hashlib.sha256(files[name]).hexdigest()}
            for role, (name, address, _) in ROLES.items()
        ],
    }
    encoded = _canonical(manifest)
    signature = key.sign(encoded, padding.PKCS1v15(), hashes.SHA256())
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_STORED) as archive:
        for name, value in [("manifest.json", encoded), ("manifest.sig", signature), *files.items()]:
            archive.writestr(name, value)
    data = output.getvalue()
    verify(data, pem)
    return data


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", required=True, type=Path, help="matching signed ESP-IDF build")
    parser.add_argument("--key", required=True, type=Path, help="RSA-3072 private PEM")
    parser.add_argument("--source-commit", required=True, help="full lowercase 40-hex source commit")
    parser.add_argument("--output", required=True, type=Path, help="new bundle ZIP (never overwritten)")
    args = parser.parse_args(argv)
    try:
        data = assemble(args.build, args.key, args.source_commit)
        with args.output.open("xb") as output:
            output.write(data)
    except (OSError, ValueError, TypeError) as error:
        parser.error(str(error))
    print(f"Wrote {args.output} ({len(data)} bytes).")


if __name__ == "__main__":
    main()
