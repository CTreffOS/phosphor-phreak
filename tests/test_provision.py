import base64
import http.server
import io
import json
import os
import struct
import tempfile
import threading
import unittest
import zlib
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from firmware import provision
from test_firmware_bundle import bundle_files, make_bundle

KEY = bytes(range(100, 132))
PASSWORD = "correct horse battery staple"
FLASHER_ARGS = {
    "write_flash_args": ["--flash_mode", "dio", "--flash_size", "4MB", "--flash_freq", "80m"],
    "flash_settings": {"flash_mode": "dio", "flash_size": "4MB", "flash_freq": "80m"},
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
SIZES = {
    "bootloader/bootloader.bin": 0x5000,
    "partition_table/partition-table.bin": 0xC00,
    "ota_data_initial.bin": 0x2000,
    "phosphor_phreak.bin": 0xCA440,
}


class FakeManager(http.server.ThreadingHTTPServer):
    """Answers POST /api/provision like the Manager and records each request."""

    def __init__(self):
        self.requests = []
        self.answer: tuple[int, object] = (200, {"number": 7, "key": KEY.hex()})
        self.location = None
        manager = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                manager.requests.append((self.path, dict(self.headers), json.loads(body)))
                status, answer = manager.answer
                data = json.dumps(answer).encode()
                self.send_response(status)
                if manager.location:
                    self.send_header("Location", manager.location)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                manager.requests.append((self.path, dict(self.headers), None))
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, format, *args):
                pass

        super().__init__(("127.0.0.1", 0), Handler)

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_address[1]}"


class FakeEsptool:
    """Records esptool runs; keeps the bytes each write-flash run would write."""

    def __init__(self, macs=("a0:b1:c2:d3:e4:f5",)):
        self.macs = list(macs)
        self.runs = []
        self.written = []

    def __call__(self, args):
        self.runs.append(list(args))
        if "read-mac" in args:
            mac = self.macs.pop(0) if len(self.macs) > 1 else self.macs[0]
            return f"Chip type: ESP32-C3\nMAC:                {mac}\nHard resetting...\n"
        if "write-flash" in args:
            tail = args[args.index("write-flash") + 1 :]
            items = iter(tail)
            pairs = []
            for item in items:
                if item in ("--flash-mode", "--flash-size", "--flash-freq"):
                    next(items)
                else:
                    pairs.append(item)
            self.written.append(
                {int(o, 16): Path(f).read_bytes() for o, f in zip(pairs[::2], pairs[1::2])}
            )
            return "Hash of data verified.\n"
        raise AssertionError(f"unexpected esptool run {args}")


class ProvisionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bundle_key = rsa.generate_private_key(65537, 3072)
        cls.bundle_files = bundle_files(cls.bundle_key)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.build = self.folder / "build"
        for name, size in SIZES.items():
            (self.build / name).parent.mkdir(parents=True, exist_ok=True)
            (self.build / name).write_bytes(bytes([len(name)]) * size)
        (self.build / "flasher_args.json").write_text(json.dumps(FLASHER_ARGS))
        self.bundle_path = self.folder / "setup.zip"
        self.bundle_path.write_bytes(make_bundle(self.bundle_key, self.bundle_files))
        self.bundle_public = self.folder / "setup-public.pem"
        self.bundle_public.write_bytes(self.bundle_key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
        self.manager = FakeManager()
        threading.Thread(target=self.manager.serve_forever, daemon=True).start()
        self.addCleanup(self.manager.server_close)
        self.addCleanup(self.manager.shutdown)
        self.esptool = FakeEsptool()
        self.prompts = []
        self.waits = []
        self.next_stands = 0  # stands the operator plugs in when asked

    def ask(self, prompt):
        self.prompts.append(prompt)
        return PASSWORD

    def wait(self, prompt):
        self.waits.append(prompt)
        if len(self.waits) > self.next_stands:
            raise KeyboardInterrupt

    def run_script(self, *args, environ=None, manager=None):
        out = io.StringIO()
        argv = ["--manager", manager or self.manager.url,
                "--bundle", str(self.bundle_path), "--public-key", str(self.bundle_public), *args]
        environ = {"MANAGER_PASSWORD": PASSWORD} if environ is None else environ
        with redirect_stdout(out):
            try:
                provision.main(
                    argv, esptool=self.esptool, ask=self.ask, wait=self.wait, environ=environ
                )
                code = 0
            except SystemExit as e:
                code = e.code
        return code, out.getvalue()

    def flashed(self):
        (written,) = self.esptool.written
        return written


class Upgrade(ProvisionTest):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.key = cls.bundle_key

    def setUp(self):
        super().setUp()
        from cryptography.hazmat.primitives import serialization
        from test_manager_firmware import application, sign
        self.public = self.folder / "public.pem"
        self.public.write_bytes(self.key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
        self.app = self.build / "phosphor_phreak.bin"
        self.app.write_bytes(application(usb4=True))
        self.signed = self.build / "signed.bin"
        self.signed.write_bytes(sign(self.app.read_bytes(), self.key))
        self.config = self.build / "config/sdkconfig.json"
        self.config.parent.mkdir()
        self.config.write_text(json.dumps(dict(
            SECURE_SIGNED_ON_UPDATE_NO_SECURE_BOOT=True, SECURE_SIGNED_APPS_RSA_SCHEME=True,
            BOOTLOADER_APP_ROLLBACK_ENABLE=True, SECURE_BOOT=False, SECURE_FLASH_ENC_ENABLED=False)))

    def upgrade(self):
        from firmware import upgrade
        upgrade.main(["--build", str(self.build), "--public-key", str(self.public),
                      "--port", "/dev/ttyACM3"], esptool=self.esptool)

    def test_usb_upgrade_writes_recovery_marker_before_app_and_boot_selection(self):
        import hashlib
        out = io.StringIO()
        with redirect_stdout(out), patch.dict(os.environ, {"MANAGER_PASSWORD": PASSWORD}), \
             patch("firmware.upgrade.secrets.token_bytes", return_value=b"0" * 16), \
             patch("socket.create_connection", side_effect=AssertionError("unexpected network access")):
            self.upgrade()
        image = self.signed.read_bytes()
        marker, install = self.esptool.written
        self.assertEqual(marker, {0x12000: b"PPR4" + hashlib.sha256(image).hexdigest().encode() + b"0" * 16})
        self.assertEqual(install, {0xf000: b"\xff" * 8192, 0x20000: image})
        self.assertEqual(self.manager.requests, [])
        first, run = self.esptool.runs
        self.assertIn("no-reset", first)
        self.assertIn("/dev/ttyACM3", run)
        self.assertNotIn("--erase-all", run)
        self.assertIn(hashlib.sha256(image).hexdigest(), out.getvalue())
        self.assertIn("0.4.0", out.getvalue())
        for secret in (PASSWORD, KEY.hex(), "PRIVATE KEY"):
            self.assertNotIn(secret, str((run, out.getvalue())))
            self.assertNotIn(secret.encode(), image)

    def test_bad_signature_wrong_build_or_unsafe_profile_never_reach_usb(self):
        from cryptography.hazmat.primitives.asymmetric import rsa
        from test_manager_firmware import application, sign
        image = self.signed.read_bytes()
        for path, replacement in [
            (self.app, bytes(4096)),
            (self.signed, image[:100] + b"!" + image[101:]),
            (self.signed, sign(self.app.read_bytes(), rsa.generate_private_key(65537, 3072))),
            (self.public, b"not a public key"),
            (self.config, b"{}"),
            (self.config, self.config.read_bytes().replace(b'"SECURE_BOOT": false', b'"SECURE_BOOT": true')),
        ]:
            original = path.read_bytes()
            path.write_bytes(replacement)
            with self.subTest(path=path), redirect_stderr(io.StringIO()), \
                 redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
                self.upgrade()
            path.write_bytes(original)
        self.assertEqual(self.esptool.runs, [])
        legacy = application(recovery=False)
        self.app.write_bytes(legacy)
        self.signed.write_bytes(sign(legacy, self.key))
        with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
            self.upgrade()
        self.assertEqual(self.esptool.runs, [])

    def test_provision_cannot_accidentally_flash_unsigned_intermediate(self):
        code, _ = self.run_script("--build", str(self.build))
        self.assertNotEqual(code, 0)
        self.assertEqual(self.manager.requests, [])
        self.assertEqual(self.esptool.runs, [])

    def test_usb_installer_refuses_a_recovery3_image_that_cannot_consume_ppr4(self):
        from test_manager_firmware import application, sign
        for image in (application(recovery_version=3), application(usb4=False)):
            self.app.write_bytes(image)
            self.signed.write_bytes(sign(image, self.key))
            with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
                self.upgrade()
        self.assertEqual(self.esptool.runs, [])


class Provisioning(ProvisionTest):
    def test_wifi_is_prompted_once_and_only_written_to_each_identity(self):
        with patch.object(self, "wait", side_effect=["Travel", "", KeyboardInterrupt]), \
             patch.object(self, "ask", return_value="secret pass") as ask:
            code, out = self.run_script("--wifi", "--loop")
        self.assertEqual(code, 0)
        ask.assert_called_once()
        self.assertEqual(len(self.esptool.written), 2)
        for written in self.esptool.written:
            self.assertIn(b"Travel", written[0x11000])
            self.assertIn(b"secret pass", written[0x11000])
        self.assertNotIn("secret pass", str((out, self.manager.requests, self.esptool.runs)))

    def test_bad_wifi_is_rejected_before_registration_or_usb(self):
        for ssid, password in [("", "password"), ("é"*17, "password"),
                               ("Travel", "short"), ("Travel", "é"*32), ("a\0b", "password")]:
            with patch.object(self, "wait", return_value=ssid), \
                 patch.object(self, "ask", return_value=password):
                code, _ = self.run_script("--wifi")
            self.assertNotEqual(code, 0)
        self.assertEqual(self.manager.requests, [])
        self.assertEqual(self.esptool.runs, [])

    def test_the_stand_is_registered_with_the_manager(self):
        self.run_script()

        ((path, headers, body),) = self.manager.requests
        self.assertEqual(path, "/api/provision")
        self.assertEqual(body, {"mac": "a0b1c2d3e4f5"})
        self.assertEqual(headers["X-Manager"], "1")
        self.assertEqual(headers["Content-Type"], "application/json")
        user, password = base64.b64decode(headers["Authorization"].split()[1]).decode().split(":", 1)
        self.assertEqual((user, password), ("operator", PASSWORD))

    def test_the_identity_record_holds_magic_version_number_key_and_crc(self):
        self.run_script()

        record = self.flashed()[0x11000]
        self.assertEqual(len(record), 0x1000)
        self.assertEqual(record[:4], b"PPID")
        self.assertEqual(record[4], 1)
        self.assertEqual(record[5], 7)
        self.assertEqual(record[6:38], KEY)
        (crc,) = struct.unpack("<I", record[38:42])
        self.assertEqual(crc, zlib.crc32(record[:38]))
        self.assertEqual(record[42:], b"\xff" * (0x1000 - 42))

    def test_one_esptool_run_writes_the_build_erases_otadata_and_leaves_nvs_alone(self):
        self.run_script()

        flash = [run for run in self.esptool.runs if "write-flash" in run]
        self.assertEqual(len(flash), 1)
        written = self.flashed()
        self.assertEqual(sorted(written), [0x0, 0x8000, 0xF000, 0x11000, 0x12000, 0x20000])
        self.assertEqual(written[0x0], self.bundle_files["bootloader.bin"])
        self.assertEqual(written[0x20000], self.bundle_files["application.bin"])
        self.assertEqual(written[0xF000], self.bundle_files["ota-data.bin"])
        self.assertEqual(written[0x12000], b"\xff" * 4096)
        for offset, data in written.items():
            self.assertFalse(offset < 0xF000 and offset + len(data) > 0x9000, hex(offset))
        run = flash[0]
        self.assertEqual(run[run.index("--chip") + 1], "esp32c3")
        self.assertEqual(run[run.index("--after") + 1], "hard-reset")
        self.assertIn("--flash-mode", run)

    def test_the_operator_is_told_the_stand_number(self):
        code, out = self.run_script()

        self.assertEqual(code, 0)
        self.assertIn("Stand 7: check the strip, put the sticker on", out)

    def test_the_port_is_passed_to_esptool(self):
        self.run_script("--port", "/dev/ttyACM3")

        for run in self.esptool.runs:
            self.assertEqual(run[run.index("--port") + 1], "/dev/ttyACM3")


class ManagerTrouble(ProvisionTest):
    def test_nothing_is_flashed_when_the_manager_cant_be_reached(self):
        closed = http.server.HTTPServer(("127.0.0.1", 0), http.server.BaseHTTPRequestHandler)
        url = f"http://127.0.0.1:{closed.server_address[1]}"
        closed.server_close()

        code, out = self.run_script(manager=url)

        self.assertNotEqual(code, 0)
        self.assertFalse(self.esptool.written)

    def test_a_requested_number_another_stand_holds_stops_with_a_hint(self):
        self.manager.answer = (409, {"error": "Stand 5 is another stand (a0b1c2d3e4f6)."})

        code, out = self.run_script("--number", "5")

        self.assertNotEqual(code, 0)
        self.assertIn("--replace", str(code) + out)
        self.assertEqual(self.manager.requests[0][2], {"mac": "a0b1c2d3e4f5", "number": 5})
        self.assertFalse(self.esptool.written)

    def test_replace_asks_the_manager_to_move_the_number(self):
        self.manager.answer = (200, {"number": 5, "key": KEY.hex()})

        self.run_script("--number", "5", "--replace")

        self.assertEqual(
            self.manager.requests[0][2], {"mac": "a0b1c2d3e4f5", "number": 5, "replace": True}
        )
        self.assertEqual(self.flashed()[0x11000][5], 5)

    def test_an_answer_that_isnt_a_stand_number_and_key_flashes_nothing(self):
        for answer in ([], {"number": 7}, {"number": 7, "key": "zz"}, {"number": 64, "key": KEY.hex()}):
            with self.subTest(answer=answer):
                self.manager.answer = (200, answer)

                code, out = self.run_script()

                self.assertIn("doesn't look right", str(code))
        self.assertFalse(self.esptool.written)

    def test_the_password_is_only_sent_over_https(self):
        code, out = self.run_script(manager="http://manager.example.org")

        self.assertNotEqual(code, 0)
        self.assertEqual(self.esptool.runs, [])

    def test_a_redirect_is_not_followed(self):
        target = FakeManager()
        threading.Thread(target=target.serve_forever, daemon=True).start()
        self.addCleanup(target.server_close)
        self.addCleanup(target.shutdown)
        self.manager.answer = (302, {})
        self.manager.location = target.url + "/api/provision"

        code, out = self.run_script()

        self.assertNotEqual(code, 0)
        self.assertEqual(target.requests, [])
        self.assertFalse(self.esptool.written)

    def test_a_wrong_password_flashes_nothing(self):
        self.manager.answer = (401, {})

        code, out = self.run_script()

        self.assertNotEqual(code, 0)
        self.assertFalse(self.esptool.written)


class Password(ProvisionTest):
    def test_the_password_comes_from_the_environment_without_a_prompt(self):
        self.run_script()

        self.assertEqual(self.prompts, [])

    def test_loop_asks_for_the_password_once(self):
        self.esptool.macs = ["a0:b1:c2:d3:e4:f5", "a0:b1:c2:d3:e4:f6"]
        self.next_stands = 1

        code, out = self.run_script("--loop", environ={})

        self.assertEqual(code, 0)
        self.assertEqual(len(self.prompts), 1)
        self.assertEqual(len(self.esptool.written), 2)
        self.assertEqual(
            [r[2]["mac"] for r in self.manager.requests], ["a0b1c2d3e4f5", "a0b1c2d3e4f6"]
        )

    def test_loop_goes_on_with_the_next_stand_after_a_failure(self):
        self.esptool.macs = ["a0:b1:c2:d3:e4:f5", "a0:b1:c2:d3:e4:f6"]
        self.next_stands = 1
        self.manager.answer = (502, {})
        answers = iter([(502, {}), (200, {"number": 8, "key": KEY.hex()})])
        real_wait = self.wait

        def wait(prompt):
            real_wait(prompt)
            self.manager.answer = next(answers)

        self.wait = wait
        self.manager.answer = next(answers)

        code, out = self.run_script("--loop")

        self.assertEqual(code, 0)
        self.assertIn("HTTP 502", out)
        self.assertEqual(len(self.esptool.written), 1)
        self.assertIn("Stand 8: check the strip", out)

    def test_loop_with_a_number_is_refused(self):
        code, out = self.run_script("--loop", "--number", "5")

        self.assertNotEqual(code, 0)
        self.assertFalse(self.manager.requests)

    def test_the_password_is_never_written_to_disk(self):
        scratch = self.folder / "scratch"
        scratch.mkdir()
        cwd = os.getcwd()
        os.chdir(scratch)
        self.addCleanup(os.chdir, cwd)
        with patch.object(tempfile, "tempdir", str(scratch)), patch.dict(
            os.environ, {"HOME": str(scratch), "TMPDIR": str(scratch)}
        ):
            self.run_script(environ={})

        self.assertEqual(len(self.esptool.written), 1)
        for path in self.folder.rglob("*"):
            if path.is_file():
                self.assertNotIn(PASSWORD.encode(), path.read_bytes(), path)


if __name__ == "__main__":
    unittest.main()
