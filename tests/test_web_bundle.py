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
    script = (
        f"import {{ identityRecord, testNetwork }} from {json.dumps((ROOT / 'manager/frontend/src/usb-stand.ts').as_uri())};"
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
    reply = usb_stand("standChoice", number_text, replace)
    return reply["value"] if "value" in reply else reply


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


def as_json(value):
    if isinstance(value, bytes):
        return {"bytes": value.hex()}
    if isinstance(value, list):
        return [as_json(v) for v in value]
    if isinstance(value, dict):
        return {k: as_json(v) for k, v in value.items()}
    return value


def usb_stand(call, *args):
    script = (
        f"import * as usb from {json.dumps((ROOT / 'manager/frontend/src/usb-stand.ts').as_uri())};"
        "const hex = (b) => Buffer.from(b).toString('hex');"
        "const bytes = (h) => new Uint8Array(Buffer.from(h, 'hex'));"
        "const [call, raw] = JSON.parse(process.argv[1]);"
        "const revive = (a) => Array.isArray(a) ? a.map(revive) : a && typeof a === 'object'"
        " ? ('bytes' in a ? bytes(a.bytes) : Object.fromEntries(Object.entries(a).map(([k, v]) => [k, revive(v)]))) : a;"
        "const args = raw.map(revive);"
        "const reply = (value) => JSON.stringify(value, (k, v) => v instanceof Uint8Array ? hex(v) : v);"
        "try { process.stdout.write(reply({ value: usb[call](...args) })); }"
        "catch (error) { process.stdout.write(reply({ error: error.message })); }"
    )
    result = subprocess.run(
        [NODE, "--input-type=module", "-e", script,
         json.dumps([call, [as_json(a) for a in args]])],
        capture_output=True, text=True, check=True,
    )
    return json.loads(result.stdout)


@unittest.skipUnless(NODE, "needs Node.js")
class RolloutWarning(unittest.TestCase):
    def test_warns_for_first_and_queued_stands_only_while_active(self):
        rollout = {"active": True, "first": {"mac": "first"}, "targets": [{"mac": "queued"}]}
        for mac in ("first", "queued"):
            self.assertIn("running firmware rollout", usb_stand("rolloutWarning", mac, rollout)["value"])
        self.assertEqual(usb_stand("rolloutWarning", "other", rollout)["value"], "")
        rollout["active"] = False
        self.assertEqual(usb_stand("rolloutWarning", "first", rollout)["value"], "")
        self.assertEqual(usb_stand("rolloutWarning", "first", None)["value"], "")
        self.assertIn("Could not check", usb_stand("rolloutWarning", "first")["value"])


@unittest.skipUnless(NODE, "needs Node.js")
class ReadIdentity(unittest.TestCase):
    """The browser reads the stand number from an identity record provision.py wrote."""

    def test_the_stand_number_is_read_with_or_without_a_test_network(self):
        for record in (provision.identity_record(7, KEY),
                       provision.identity_record(63, KEY, (b"Phosphor", b"password123"))):
            with self.subTest(number=record[5]):
                self.assertEqual(usb_stand("readIdentity", record), {"value": record[5]})

    def test_a_blank_or_damaged_record_has_no_stand_number(self):
        record = bytearray(provision.identity_record(7, KEY))
        record[10] ^= 1
        for name, data in [("blank", b"\xff" * 4096), ("damaged", bytes(record))]:
            with self.subTest(name):
                self.assertEqual(usb_stand("readIdentity", data), {"value": None})


@unittest.skipUnless(NODE, "needs Node.js")
class UpgradeFiles(unittest.TestCase):
    """A USB upgrade writes what python -m firmware.upgrade writes, in the same two steps."""

    def test_the_recovery_marker_goes_first_then_a_blank_selector_and_the_app(self):
        image = bytes(range(256)) * 32
        digest = hashlib.sha256(image).hexdigest()
        nonce = bytes(range(16))
        steps = usb_stand("upgradeFiles", image, digest, nonce)["value"]
        # firmware/upgrade.py: b"PPR4" + the image's SHA-256 in hex + 16 random bytes.
        marker = b"PPR4" + digest.encode("ascii") + nonce
        self.assertEqual(steps, [
            [{"address": 0x12000, "data": marker.hex()}],
            [{"address": 0xF000, "data": (b"\xff" * 8192).hex()},
             {"address": 0x20000, "data": image.hex()}],
        ])


@unittest.skipUnless(NODE, "needs Node.js")
class SetupFiles(unittest.TestCase):
    """A USB setup writes the bundle with the chosen app, the identity record and no stale marker."""

    def test_the_chosen_app_replaces_the_bundled_one_and_identity_and_marker_are_added(self):
        bundle = [{"address": a, "data": bytes([n]) * 16}
                  for n, a in enumerate((0x0, 0x8000, 0xF000, 0x20000))]
        identity = provision.identity_record(7, KEY)
        signed = b"\xe9signed" * 100
        self.assertEqual(usb_stand("setupFiles", bundle, signed, identity)["value"], [
            {"address": 0x0, "data": (bytes([0]) * 16).hex()},
            {"address": 0x8000, "data": (bytes([1]) * 16).hex()},
            {"address": 0xF000, "data": (bytes([2]) * 16).hex()},
            {"address": 0x11000, "data": identity.hex()},
            {"address": 0x12000, "data": (b"\xff" * 4096).hex()},
            {"address": 0x20000, "data": signed.hex()},
        ])


STANDARD = {"signed": False, "usbRecovery": False}
SIGNED = {"signed": True, "usbRecovery": True}
BLANK = {"secured": False, "layout": "blank", "signed": False, "number": None}
UNSIGNED_7 = {"secured": False, "layout": "ours", "signed": False, "number": 7}
SIGNED_7 = {"secured": False, "layout": "ours", "signed": True, "number": 7}


def plan(stand, image, choice=None, manager_number=None, network=False, mode="auto"):
    return usb_stand("usbPlan", stand, image, choice or {}, manager_number, network, mode)["value"]


@unittest.skipUnless(NODE, "needs Node.js")
class UsbPlan(unittest.TestCase):
    """Which writes a stand gets: USB upgrade, USB setup, or a refusal (GLOSSARY.md)."""

    def test_a_set_up_stand_choosing_a_signed_image_gets_a_usb_upgrade(self):
        for stand in (UNSIGNED_7, SIGNED_7):
            with self.subTest(signed=stand["signed"]):
                self.assertEqual(plan(stand, SIGNED, manager_number=7), {"mode": "upgrade", "number": 7})

    def test_a_usb_upgrade_needs_the_manager_to_hold_the_same_number(self):
        for manager_number, reason in ((None, "unknown"), (8, "number")):
            with self.subTest(manager_number=manager_number):
                self.assertEqual(plan(SIGNED_7, SIGNED, manager_number=manager_number),
                                 {"refused": reason})

    def test_a_usb_upgrade_keeps_the_test_network_so_it_refuses_a_new_one(self):
        self.assertEqual(plan(UNSIGNED_7, SIGNED, manager_number=7, network=True), {"refused": "network"})
        self.assertEqual(plan(UNSIGNED_7, SIGNED, {"number": 7}, manager_number=7, network=True),
                         {"mode": "setup", "number": 7})

    def test_a_usb_setup_without_a_number_names_the_number_the_manager_keeps(self):
        self.assertEqual(plan(UNSIGNED_7, STANDARD, manager_number=7), {"mode": "setup", "keeps": 7})

    def test_an_entered_number_a_blank_stand_or_the_standard_firmware_means_a_usb_setup(self):
        for name, stand, image, choice, expected in [
            ("blank, standard", BLANK, STANDARD, {}, {"mode": "setup"}),
            ("blank, signed", BLANK, SIGNED, {}, {"mode": "setup"}),
            ("set up, standard, unknown to the Manager", UNSIGNED_7, STANDARD, {}, {"mode": "setup"}),
            ("number entered", SIGNED_7, SIGNED, {"number": 12},
             {"mode": "setup", "number": 12}),
            ("number taken over", UNSIGNED_7, STANDARD, {"number": 3, "replace": True},
             {"mode": "setup", "number": 3, "replace": True}),
        ]:
            with self.subTest(name):
                self.assertEqual(plan(stand, image, choice, manager_number=None), expected)

    def test_a_stand_that_cannot_be_written_safely_is_refused(self):
        for name, stand, image, choice, reason in [
            ("hardware-secured", BLANK | {"secured": True}, SIGNED, {}, "secured"),
            ("foreign layout", BLANK | {"layout": "foreign"}, STANDARD, {}, "layout"),
            ("signed to unsigned", SIGNED_7, STANDARD, {}, "unsigned"),
            ("signed to unsigned with a number", SIGNED_7, STANDARD, {"number": 7}, "unsigned"),
            ("no USB recovery", BLANK, {"signed": True, "usbRecovery": False}, {}, "usbRecovery"),
        ]:
            with self.subTest(name):
                self.assertEqual(plan(stand, image, choice, manager_number=7), {"refused": reason})

    def test_explicit_mode_never_falls_back_to_another_write(self):
        self.assertEqual(plan(BLANK, SIGNED, mode="upgrade"), {"refused": "needsSetup"})
        self.assertEqual(plan(SIGNED_7, SIGNED, manager_number=7, mode="setup"), {"refused": "needsNumber"})
        self.assertEqual(plan(SIGNED_7, SIGNED, manager_number=7, mode="upgrade"), {"mode": "upgrade", "number": 7})
        self.assertEqual(plan(SIGNED_7, SIGNED, {"number": 7}, mode="setup"), {"mode": "setup", "number": 7})


if __name__ == "__main__":
    unittest.main()
