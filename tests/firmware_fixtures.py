"""Signed firmware fixtures shared with the standalone Docker smoke check."""

import hashlib
import io
import json
import struct
import zipfile

import espsecure
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from esptool.bin_image import ELFSection, ESP32C3FirmwareImage

API = "/api/firmware"
OPERATOR = {"X-Manager": "1"}


def application(project=b"phosphor_phreak", chip=5, size=4096, recovery=True, usb4=False, recovery_version=4,
                version=b"0.4.0"):
    # ESP-IDF image header, one mapped segment with esp_app_desc_t, checksum and digest.
    descriptor = struct.pack("<I12x32s32s", 0xABCD5432, version, project).ljust(256, b"\0")
    segment = (descriptor + (f"PP-RECOVERY-PROTOCOL-{recovery_version}".encode() if recovery else b"") +
               (b"PP-USB-RECOVERY-PROTOCOL-4" if usb4 else b"")).ljust(size - 80, b"\0")
    header = struct.pack("<BBBBIB3xH9xBII", 0xE9, 1, 2, 0x20, 0x40380000, 0xEE,
                         chip, 1, 0x3C000020, len(segment))
    checksum = 0xEF
    for byte in segment:
        checksum ^= byte
    image = header + segment + bytes(15) + bytes([checksum])
    return image + hashlib.sha256(image).digest()


def sign(image, key):
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption())
    block = espsecure.generate_signature_block_using_private_key([io.BytesIO(pem)], image)
    return image + block.ljust(4096, b"\xff")


def boot_image(version=1, entry=0x403cbf10, address=0x403cbf10, extra_data=None):
    image = ESP32C3FirmwareImage()
    image.entrypoint = entry
    descriptor = struct.pack("<B3xI32s24s16x", 0x50, version, b"v5.5.6", b"")
    image.segments = [ELFSection(b".data", 0x3fcd5820, descriptor, 0),
                      ELFSection(b".text", address, b"\x6f\0\0\0", 0)]
    if extra_data is not None:
        image.segments.append(ELFSection(b".rodata", extra_data, bytes(8), 0))
    return image.save(None)


def bundle(key, image=None, bootloader=None, source_commit="a" * 40, version="0.4.0"):
    """Independent publisher fixture: sign exactly the declared manifest bytes."""
    partitions = b"".join(struct.pack("<HBBII16sI", 0x50AA, kind, subtype, offset, size, name, 0)
                          for kind, subtype, offset, size, name in [
                              (1, 2, 0x9000, 0x6000, b"nvs"),
                              (1, 0, 0xf000, 0x2000, b"otadata"),
                              (1, 0x40, 0x11000, 0x1000, b"identity"),
                              (0, 0x10, 0x20000, 0x1e0000, b"ota_0"),
                              (0, 0x11, 0x200000, 0x1e0000, b"ota_1"),
                          ]).ljust(0x1000, b"\xff")
    files = [
        ("bootloader", "bootloader.bin", 0, boot_image() if bootloader is None else bootloader),
        ("partition_table", "partition-table.bin", 0x8000, partitions),
        ("ota_data", "ota-data.bin", 0xf000, b"\xff" * 8192),
        ("application", "application.bin", 0x20000, image or sign(application(usb4=True), key)),
    ]
    manifest = {"schema": 1, "version": version, "source_commit": source_commit,
                "files": [{"role": role, "name": name, "address": address, "size": len(data),
                           "sha256": hashlib.sha256(data).hexdigest()} for role, name, address, data in files]}
    raw = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    signature = key.sign(raw, padding.PKCS1v15(), hashes.SHA256())
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("manifest.json", raw)
        archive.writestr("manifest.sig", signature)
        for _, name, _, data in files:
            archive.writestr(name, data)
    return output.getvalue(), manifest, {name: data for _, name, _, data in files}
