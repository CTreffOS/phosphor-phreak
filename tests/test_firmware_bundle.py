import hashlib
import io
import json
import struct
import tempfile
import unittest
import warnings
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from esptool.bin_image import ELFSection, ESP32C3FirmwareImage

from test_manager_firmware import application, sign


def partition_table():
    entries = [
        (1, 2, 0x9000, 0x6000, b"nvs"),
        (1, 0, 0xf000, 0x2000, b"otadata"),
        (1, 0x40, 0x11000, 0x1000, b"identity"),
        (0, 0x10, 0x20000, 0x1e0000, b"ota_0"),
        (0, 0x11, 0x200000, 0x1e0000, b"ota_1"),
    ]
    data = b"".join(struct.pack("<HBBII16sI", 0x50aa, *entry, 0) for entry in entries)
    return (data + b"\xeb\xeb" + b"\xff" * 14 + hashlib.md5(data).digest()).ljust(0xc00, b"\xff")


def boot_image(version=1, entry=0x403cbf10, address=0x403cbf10, extra_data=None):
    image = ESP32C3FirmwareImage()
    image.entrypoint = entry
    descriptor = struct.pack("<B3xI32s24s16x", 0x50, version, b"v5.5.6", b"")
    image.segments = [ELFSection(b".data", 0x3fcd5820, descriptor, 0),
                      ELFSection(b".text", address, b"\x6f\0\0\0", 0)]
    if extra_data is not None:
        image.segments.append(ELFSection(b".rodata", extra_data, bytes(8), 0))
    return image.save(None)


def bundle_files(key):
    return {
        "application.bin": sign(application(usb4=True), key),
        "bootloader.bin": boot_image(),
        "partition-table.bin": partition_table(),
        "ota-data.bin": b"\xff" * 8192,
    }


def make_bundle(key, files=None, manifest=None, extra=(), compression=zipfile.ZIP_STORED):
    files = bundle_files(key) if files is None else files
    if manifest is None:
        manifest = {
            "schema": 1, "version": "0.4.0", "source_commit": "a" * 40,
            "files": [
                {"role": role, "name": name, "address": address, "size": len(files[name]),
                 "sha256": hashlib.sha256(files[name]).hexdigest()}
                for role, name, address in [
                    ("application", "application.bin", 0x20000),
                    ("bootloader", "bootloader.bin", 0),
                    ("partition_table", "partition-table.bin", 0x8000),
                    ("ota_data", "ota-data.bin", 0xf000),
                ]
            ],
        }
    encoded = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    signature = key.sign(encoded, padding.PKCS1v15(), hashes.SHA256())
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=compression) as archive:
        for name, data in [("manifest.json", encoded), ("manifest.sig", signature), *files.items(), *extra]:
            archive.writestr(name, data)
    return output.getvalue()


class BundleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = rsa.generate_private_key(65537, 3072)
        cls.pem = cls.key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        cls.files = bundle_files(cls.key)

    def test_verified_bundle_covers_all_files_and_has_transport_independent_identity(self):
        from firmware.bundle import verify
        data = make_bundle(self.key, self.files)
        result = verify(data, self.pem)
        self.assertEqual(result["version"], "0.4.0")
        self.assertEqual(result["source_commit"], "a" * 40)
        self.assertEqual(result["files"], self.files)
        self.assertEqual(result["application"], self.files["application.bin"])
        self.assertRegex(result["identity"], r"^[0-9a-f]{64}$")
        compressed = make_bundle(self.key, self.files, compression=zipfile.ZIP_DEFLATED)
        self.assertNotEqual(data, compressed)
        self.assertEqual(verify(compressed, self.pem)["identity"], result["identity"])
        changed = self.files | {"bootloader.bin": boot_image(2)}
        self.assertNotEqual(verify(make_bundle(self.key, changed), self.pem)["identity"], result["identity"])

    def test_signed_bootloader_must_be_an_intact_c3_ram_image(self):
        from firmware.bundle import verify

        valid = boot_image()

        def redigest(body):
            return body + hashlib.sha256(body).digest()

        # esptool pads parsed segment data to four bytes; the on-disk length matters.
        unaligned = valid[:116] + struct.pack("<I", 3) + valid[120:-32]
        for name, bad in {
            "garbage": b"bootloader", "truncated": valid[:31], "trailing": valid + b"\xff",
            "chip": redigest(valid[:12] + b"\x02" + valid[13:-32]),
            "checksum": redigest(valid[:-33] + bytes([valid[-33] ^ 1])),
            "digest": valid[:-32] + bytes(32), "entry": boot_image(entry=0),
            "address": boot_image(address=0x403ffffc, entry=0x403ffffc),
            "application": application(),
            "unaligned": redigest(unaligned),
        }.items():
            with self.subTest(case=name), self.assertRaisesRegex(ValueError, "bootloader"):
                verify(make_bundle(self.key, self.files | {"bootloader.bin": bad}), self.pem)

    def test_signed_bootloader_ram_segments_may_touch_but_not_overlap(self):
        from firmware.bundle import verify

        # The 80-byte descriptor occupies [0x3fcd5820, 0x3fcd5870).
        for address in (0x3fcd5818, 0x3fcd5870):
            files = self.files | {"bootloader.bin": boot_image(extra_data=address)}
            self.assertEqual(verify(make_bundle(self.key, files), self.pem)["files"], files)
        for address in (0x3fcd581c, 0x3fcd5820, 0x3fcd586c):
            files = self.files | {"bootloader.bin": boot_image(extra_data=address)}
            with self.subTest(address=hex(address)), self.assertRaisesRegex(ValueError, "overlap"):
                verify(make_bundle(self.key, files), self.pem)

    def test_cli_assembles_the_signed_build_and_verifies_its_own_output(self):
        from firmware.bundle import main, verify
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name, source in [
                ("signed.bin", "application.bin"), ("bootloader/bootloader.bin", "bootloader.bin"),
                ("partition_table/partition-table.bin", "partition-table.bin"),
                ("ota_data_initial.bin", "ota-data.bin"),
            ]:
                path = root / name
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(self.files[source])
            (root / "phosphor_phreak.bin").write_bytes(self.files["application.bin"][:-4096])
            key = root / "disposable.pem"
            key.write_bytes(self.key.private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
            output = root / "bundle.zip"
            with redirect_stdout(io.StringIO()):
                main(["--build", str(root), "--key", str(key),
                      "--source-commit", "a" * 40, "--output", str(output)])
            self.assertEqual(verify(output.read_bytes(), self.pem)["files"], self.files)
            saved = output.read_bytes()
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                main(["--build", str(root), "--key", str(key),
                      "--source-commit", "b" * 40, "--output", str(output)])
            self.assertEqual(output.read_bytes(), saved)
            other = root / "other.zip"
            (root / "phosphor_phreak.bin").write_bytes(b"another build")
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                main(["--build", str(root), "--key", str(key),
                      "--source-commit", "a" * 40, "--output", str(other)])
            self.assertFalse(other.exists())

    def test_tampering_any_payload_or_the_manifest_is_rejected(self):
        from firmware.bundle import verify
        valid = make_bundle(self.key, self.files)
        with zipfile.ZipFile(io.BytesIO(valid)) as archive:
            original = {name: archive.read(name) for name in archive.namelist()}
        for name in original:
            changed = original | {name: original[name][:-1] + bytes([original[name][-1] ^ 1])}
            output = io.BytesIO()
            with zipfile.ZipFile(output, "w") as archive:
                for entry, content in changed.items():
                    archive.writestr(entry, content)
            with self.subTest(entry=name), self.assertRaises(ValueError):
                verify(output.getvalue(), self.pem)

    def test_signed_metadata_still_has_to_obey_the_installation_contract(self):
        from firmware.bundle import verify
        valid = make_bundle(self.key, self.files)
        with zipfile.ZipFile(io.BytesIO(valid)) as archive:
            manifest = json.loads(archive.read("manifest.json"))
        changes = [
            {"schema": True}, {"schema": 2}, {"extra": 1}, {"version": "0.4.1"},
            {"version": "v0.4.0"}, {"version": "0.4.0-rc1"}, {"version": "01.4.0"},
            {"version": "1" * 28 + ".0.0"}, {"source_commit": "a" * 39},
            {"source_commit": ["a" * 40]}, {"files": []},
        ]
        for key, value in [
            ("address", True), ("address", 0x9000), ("size", True), ("size", 0),
            ("size", 1.0), ("sha256", "0" * 64), ("role", "nvs"),
            ("name", "../application.bin"), ("unexpected", 0),
        ]:
            entries = [dict(e) for e in manifest["files"]]
            entries[0][key] = value
            changes.append({"files": entries})
        duplicate = [dict(e) for e in manifest["files"]]
        duplicate[-1] = duplicate[0]
        changes.append({"files": duplicate})
        for change in changes:
            with self.subTest(change=change), self.assertRaises(ValueError):
                verify(make_bundle(self.key, self.files, manifest | change), self.pem)

    def test_signed_incompatible_support_files_and_legacy_apps_are_rejected(self):
        from firmware.bundle import verify
        for replacement in [
            {"partition-table.bin": b"not a partition table"},
            {"partition-table.bin": self.files["partition-table.bin"][:8] + bytes(8)
             + self.files["partition-table.bin"][16:]},
            {"ota-data.bin": bytes(8192)}, {"bootloader.bin": bytes(0x8001)},
            {"application.bin": sign(application(usb4=False), self.key)},
        ]:
            with self.subTest(files=list(replacement)), self.assertRaises(ValueError):
                verify(make_bundle(self.key, self.files | replacement), self.pem)

    def test_archive_shape_paths_duplicates_and_size_are_bounded(self):
        from firmware.bundle import MAX_BUNDLE_SIZE, verify
        for extra in [("../identity.bin", b"secret"), ("/tmp/app.bin", b"x"),
                      ("nested/app.bin", b"x"), ("application.bin", b"duplicate")]:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                data = make_bundle(self.key, self.files, extra=[extra])
            with self.subTest(extra=extra[0]), self.assertRaises(ValueError):
                verify(data, self.pem)
        for data in [b"not ZIP", bytes(MAX_BUNDLE_SIZE + 1),
                     make_bundle(self.key, self.files | {"bootloader.bin": b""})]:
            with self.assertRaises(ValueError):
                verify(data, self.pem)

    def test_bad_compressed_archive_is_a_validation_error(self):
        from firmware.bundle import verify
        data = bytearray(make_bundle(self.key, self.files, compression=zipfile.ZIP_DEFLATED))
        # Corrupt the first deflate stream, not the signed content after decoding.
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entry = archive.infolist()[0]
        start = entry.header_offset + 30 + len(entry.filename.encode()) + len(entry.extra)
        data[start] = 0xff
        with self.assertRaises(ValueError):
            verify(bytes(data), self.pem)

    def test_out_of_range_zip64_offsets_are_validation_errors(self):
        from firmware.bundle import verify

        data = bytearray(make_bundle(self.key, self.files))
        central = data.index(b"PK\x01\x02")
        name_size = struct.unpack_from("<H", data, central + 28)[0]
        extra_at = central + 46 + name_size
        struct.pack_into("<H", data, central + 30, 12)
        struct.pack_into("<I", data, central + 42, 0xffffffff)
        data[extra_at:extra_at] = struct.pack("<HHQ", 1, 8, 1 << 63)
        end = data.rindex(b"PK\x05\x06")
        directory_size = struct.unpack_from("<I", data, end + 12)[0]
        struct.pack_into("<I", data, end + 12, directory_size + 12)
        with self.assertRaises(ValueError):
            verify(bytes(data), self.pem)

    def test_only_canonical_unambiguous_json_and_the_trusted_key_are_accepted(self):
        from firmware.bundle import verify
        valid = make_bundle(self.key, self.files)
        with zipfile.ZipFile(io.BytesIO(valid)) as archive:
            encoded = archive.read("manifest.json")
        for manifest in [
            b" " + encoded, encoded.replace(b'"schema":1', b'"schema":1,"schema":1'),
            b"[]", b"{", b'{"schema":NaN}', b"[" * 1500 + b"]" * 1500,
        ]:
            output = io.BytesIO()
            with zipfile.ZipFile(output, "w") as archive:
                for name, value in [
                    ("manifest.json", manifest),
                    ("manifest.sig", self.key.sign(manifest, padding.PKCS1v15(), hashes.SHA256())),
                    *self.files.items(),
                ]:
                    archive.writestr(name, value)
            with self.subTest(manifest=manifest[:30]), self.assertRaises(ValueError):
                verify(output.getvalue(), self.pem)
        wrong_key = rsa.generate_private_key(65537, 3072)
        wrong_pem = wrong_key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        for pem in [b"", b"not PEM", wrong_pem]:
            with self.assertRaises(ValueError):
                verify(valid, pem)


if __name__ == "__main__":
    unittest.main()
