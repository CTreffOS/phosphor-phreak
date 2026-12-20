"""The Manager's browser USB setup: the exported bundle and the identity record."""

import copy
import hashlib
import json
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path

from firmware import provision, web_bundle

FLASHER_ARGS = {
    "write_flash_args": ["--flash_mode", "dio", "--flash_size", "4MB", "--flash_freq", "80m"],
    "flash_files": {
        "0x0": "bootloader/bootloader.bin",
        "0x20000": "phosphor_phreak.bin",
        "0x8000": "partition_table/partition-table.bin",
        "0xf000": "ota_data_initial.bin",
    },
    "extra_esptool_args": {
        "after": "hard_reset",
        "before": "default_reset",
        "stub": True,
        "chip": "esp32c3",
    },
}
CONTENTS = {
    "bootloader/bootloader.bin": b"boot" * 100,
    "partition_table/partition-table.bin": b"\xaa\x50" + b"\xff" * 3070,
    "ota_data_initial.bin": b"\xff" * 8192,
    "phosphor_phreak.bin": b"\xe9app" * 1000,
}


class Export(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.build = Path(temporary.name) / "build"
        self.out = Path(temporary.name) / "usb"
        for name, data in CONTENTS.items():
            (self.build / name).parent.mkdir(parents=True, exist_ok=True)
            (self.build / name).write_bytes(data)
        (self.build / "project_description.json").write_text(json.dumps({"project_version": "0.4.0"}))
        self.flasher_args(FLASHER_ARGS)

    def flasher_args(self, args):
        (self.build / "flasher_args.json").write_text(json.dumps(args))

    def test_each_flash_region_is_exported_with_its_address_and_sha256(self):
        web_bundle.export(self.build, self.out)

        manifest = json.loads((self.out / "manifest.json").read_text())
        self.assertEqual(manifest["version"], "0.4.0")
        self.assertEqual(
            [(f["address"], f["name"]) for f in manifest["files"]],
            [(0x0, "0.bin"), (0x8000, "8000.bin"), (0xF000, "f000.bin"), (0x20000, "20000.bin")],
        )
        sources = dict(zip((0x0, 0x8000, 0xF000, 0x20000), (
            "bootloader/bootloader.bin", "partition_table/partition-table.bin",
            "ota_data_initial.bin", "phosphor_phreak.bin",
        )))
        for entry in manifest["files"]:
            data = CONTENTS[sources[entry["address"]]]
            self.assertEqual((self.out / entry["name"]).read_bytes(), data)
            self.assertEqual(entry["sha256"], hashlib.sha256(data).hexdigest())

    def test_a_layout_the_browser_does_not_expect_fails_the_export(self):
        other_chip = copy.deepcopy(FLASHER_ARGS)
        other_chip["extra_esptool_args"]["chip"] = "esp32"
        missing_region = copy.deepcopy(FLASHER_ARGS)
        del missing_region["flash_files"]["0xf000"]
        extra_region = copy.deepcopy(FLASHER_ARGS)
        extra_region["flash_files"]["0x110000"] = "phosphor_phreak.bin"
        other_size = copy.deepcopy(FLASHER_ARGS)
        other_size["write_flash_args"][3] = "8MB"
        for name, args in [
            ("other chip", other_chip),
            ("missing region", missing_region),
            ("extra region", extra_region),
            ("other flash size", other_size),
        ]:
            with self.subTest(name):
                self.flasher_args(args)
                with self.assertRaises(ValueError):
                    web_bundle.export(self.build, self.out)

    def test_an_application_larger_than_its_slot_fails_the_export(self):
        (self.build / "phosphor_phreak.bin").write_bytes(b"\xe9" * (0x200000 - 0x20000 + 1))
        with self.assertRaises(ValueError):
            web_bundle.export(self.build, self.out)


ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
KEY = bytes(range(32))


def browser_identity_record(number, key, wifi=None):
    """identityRecord from the Manager's usb-stand.js, run under Node."""
    script = (
        f"import {{ identityRecord, testNetwork }} from {json.dumps((ROOT / 'manager/static/usb-stand.js').as_uri())};"
        "const [number, key, ssid, password] = JSON.parse(process.argv[1]);"
        "const wifi = ssid === null ? null : testNetwork(ssid, password);"
        "process.stdout.write(Buffer.from(identityRecord(number, key, wifi)).toString('hex'));"
    )
    ssid, password = wifi or (None, None)
    result = subprocess.run(
        [NODE, "--input-type=module", "-e", script, json.dumps([number, key.hex(), ssid, password])],
        capture_output=True, text=True, check=True,
    )
    return bytes.fromhex(result.stdout)


@unittest.skipUnless(NODE, "needs Node.js")
class IdentityRecord(unittest.TestCase):
    """The browser writes the same identity record as firmware/provision.py."""

    def test_without_a_test_network_the_record_matches_provisioning_byte_for_byte(self):
        self.assertEqual(browser_identity_record(7, KEY), provision.identity_record(7, KEY))

    def test_with_a_test_network_only_the_reflash_nonce_differs(self):
        browser = browser_identity_record(63, KEY, ("Phosphör", "pässword123"))
        python = provision.identity_record(63, KEY, ("Phosphör".encode(), "pässword123".encode()))
        self.assertEqual(len(browser), len(python))
        # Bytes 165–171 are a random nonce, so each reflash is seen as new.
        self.assertEqual(browser[:165], python[:165])
        self.assertEqual(browser[176:], python[176:])
        self.assertEqual(browser[172:176], struct.pack("<I", zlib.crc32(browser[64:172])))


def browser_stand_choice(number_text, replace):
    """standChoice from usb-stand.js: the provisioning body, or the error shown."""
    script = (
        f"import {{ standChoice }} from {json.dumps((ROOT / 'manager/static/usb-stand.js').as_uri())};"
        "const [text, replace] = JSON.parse(process.argv[1]);"
        "try { process.stdout.write(JSON.stringify(standChoice(text, replace))); }"
        "catch (error) { process.stdout.write(JSON.stringify({ error: error.message })); }"
    )
    result = subprocess.run(
        [NODE, "--input-type=module", "-e", script, json.dumps([number_text, replace])],
        capture_output=True, text=True, check=True,
    )
    return json.loads(result.stdout)


@unittest.skipUnless(NODE, "needs Node.js")
class StandChoice(unittest.TestCase):
    """The browser asks for a stand number and replace as provision.py does."""

    def test_a_blank_number_lets_the_manager_choose(self):
        self.assertEqual(browser_stand_choice("  ", False), {})

    def test_a_number_is_requested_and_replace_only_when_ticked(self):
        self.assertEqual(browser_stand_choice("7", False), {"number": 7})
        self.assertEqual(browser_stand_choice(" 63 ", True), {"number": 63, "replace": True})

    def test_replace_without_a_number_or_a_number_out_of_range_is_refused(self):
        for text, replace in [("", True), ("0", False), ("64", False), ("7.5", False), ("x", True)]:
            with self.subTest(text=text, replace=replace):
                self.assertIn("error", browser_stand_choice(text, replace))


if __name__ == "__main__":
    unittest.main()
