import hashlib
import io
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from firmware import provision, upgrade
from test_firmware_bundle import bundle_files, make_bundle
from test_provision import KEY, PASSWORD, FakeEsptool, ProvisionTest


class ReadingEsptool(FakeEsptool):
    def __init__(self, table):
        super().__init__()
        self.table = table

    def __call__(self, args):
        if "read-flash" in args:
            self.runs.append(list(args))
            offset, length, output = args[args.index("read-flash") + 1:]
            assert int(offset, 16) == 0x8000
            assert int(length, 0) == len(self.table)
            Path(output).write_bytes(self.table)
            return "Read partition table.\n"
        return super().__call__(args)


class OfflineBundle(ProvisionTest):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.key = rsa.generate_private_key(65537, 3072)
        cls.files = bundle_files(cls.key)

    def setUp(self):
        super().setUp()
        self.bundle = self.folder / "firmware.zip"
        self.bundle.write_bytes(make_bundle(self.key, self.files))
        self.public = self.folder / "public.pem"
        self.public.write_bytes(self.key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
        self.esptool = ReadingEsptool(self.files["partition-table.bin"])

    def upgrade(self):
        upgrade.main(["--bundle", str(self.bundle), "--public-key", str(self.public),
                      "--port", "/dev/ttyACM3"], esptool=self.esptool)

    def test_bundle_upgrade_reads_layout_then_writes_marker_then_application_only(self):
        with redirect_stdout(io.StringIO()), \
             patch("socket.create_connection", side_effect=AssertionError("unexpected network access")):
            self.upgrade()
        self.assertIn("read-flash", self.esptool.runs[0])
        self.assertIn("no-reset", self.esptool.runs[0])
        marker, install = self.esptool.written
        image = self.files["application.bin"]
        prefix = b"PPR4" + hashlib.sha256(image).hexdigest().encode()
        self.assertTrue(marker[0x12000].startswith(prefix))
        self.assertEqual(len(marker[0x12000]), 84)
        self.assertEqual(install, {0xf000: b"\xff" * 8192, 0x20000: image})
        self.assertIn("no-reset", self.esptool.runs[1])
        self.assertIn("hard-reset", self.esptool.runs[2])
        self.assertEqual(self.manager.requests, [])

    def test_bundle_upgrade_refuses_other_partition_layout_before_writing(self):
        self.esptool.table = bytes(len(self.esptool.table))
        with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
            self.upgrade()
        self.assertEqual(len(self.esptool.runs), 1)
        self.assertEqual(self.esptool.written, [])

    def test_bundle_setup_uses_its_own_files_and_clears_only_recovery_marker(self):
        with redirect_stdout(io.StringIO()):
            provision.main(
                ["--bundle", str(self.bundle), "--public-key", str(self.public),
                 "--manager", self.manager.url, "--port", "/dev/ttyACM3"],
                esptool=self.esptool, environ={"MANAGER_PASSWORD": PASSWORD})
        written, = self.esptool.written
        self.assertEqual(sorted(written), [0, 0x8000, 0xf000, 0x11000, 0x12000, 0x20000])
        for offset, name in [(0, "bootloader.bin"), (0x8000, "partition-table.bin"),
                             (0xf000, "ota-data.bin"), (0x20000, "application.bin")]:
            self.assertEqual(written[offset], self.files[name])
        self.assertEqual(written[0x12000], b"\xff" * 4096)
        self.assertEqual(written[0x11000], provision.identity_record(7, KEY))
        self.assertEqual(len(self.manager.requests), 1)
        self.assertNotIn("--erase-all", self.esptool.runs[-1])
        run = self.esptool.runs[-1]
        start = run.index("write-flash") + 1
        self.assertEqual(run[start:start + 6], [
            "--flash-mode", "keep", "--flash-size", "keep", "--flash-freq", "keep",
        ])

    def test_invalid_bundle_never_reaches_usb_or_manager(self):
        self.bundle.write_bytes(b"not a bundle")
        for install in [
            self.upgrade,
            lambda: provision.main(
                ["--bundle", str(self.bundle), "--public-key", str(self.public),
                 "--manager", self.manager.url],
                esptool=self.esptool, environ={"MANAGER_PASSWORD": PASSWORD}),
        ]:
            with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
                install()
        self.assertEqual(self.esptool.runs, [])
        self.assertEqual(self.manager.requests, [])

    def test_bundle_and_build_cannot_be_combined_and_missing_key_never_reaches_usb(self):
        for arguments in [
            ["--bundle", str(self.bundle)],
            ["--bundle", str(self.bundle), "--build", str(self.build), "--public-key", str(self.public)],
        ]:
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                provision.main(arguments, esptool=self.esptool, environ={"MANAGER_PASSWORD": PASSWORD})
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                upgrade.main([*arguments, "--port", "/dev/ttyACM3"], esptool=self.esptool)
        self.assertEqual(self.esptool.runs, [])
        self.assertEqual(self.manager.requests, [])

    def test_setup_never_offers_an_unsigned_build_or_an_implicit_default(self):
        for arguments in [
            [], ["--build", str(self.build), "--manager", self.manager.url],
        ]:
            with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
                provision.main(arguments, esptool=self.esptool, environ={"MANAGER_PASSWORD": PASSWORD})
        self.assertEqual(self.esptool.runs, [])
        self.assertEqual(self.manager.requests, [])
