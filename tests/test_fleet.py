import hashlib
import hmac
import http.server
import json
import os
import secrets
import socket
import struct
import sys
import tempfile
import threading
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "editor"))
from fleet import Fleet, ota_cipher, presence
from plan import extend
from releases import Releases
from show import DEFAULT, Renderer, document, image


class Playback(unittest.TestCase):
    def test_reposition_changes_pulse_order_without_changing_cues(self):
        nodes = []
        extend(nodes, 3)
        for i, n in enumerate(nodes):
            n.update(device=f"{i + 1:012x}", x=i / 2)
        engine = Renderer()

        def at_center():
            blob = image(nodes, [DEFAULT], 1)
            return [engine.rgb(blob, n["x"], 0, 3000, 100) for n in nodes]

        a, b, c = at_center()
        self.assertEqual(a, c)
        self.assertGreater(b[2], b[1])
        nodes[1]["x"], nodes[2]["x"] = nodes[2]["x"], nodes[1]["x"]
        self.assertEqual(at_center(), [a, c, b])

    def test_timeline_repeats_and_preserves_rgbw(self):
        q = dict(DEFAULT, seconds=1, base="ff000000", effect="Solid")
        r = Renderer()
        b = image(
            [{"id": 1, "x": 0, "y": 0, "active": True}],
            [q, dict(q, base="000000ff")],
            1,
            True,
        )
        self.assertEqual(r.rgb(b, 0, 0, 500, 100), (1, 0, 0))
        self.assertEqual(r.rgb(b, 0, 0, 1000, 100), (1, 0.88, 0.65))
        self.assertEqual(r.rgb(b, 0, 0, 2500, 100), (1, 0, 0))

    def test_max_fleet_and_timeline_fit_flash_transport(self):
        nodes = []
        extend(nodes, 255)
        self.assertEqual(len({(n["x"], n["y"]) for n in nodes}), 255)
        with self.assertRaises(ValueError):
            extend(nodes, 1)
        for n in nodes:
            n["device"] = f"{n['id']:012x}"
        self.assertEqual(len(image(nodes, [DEFAULT] * 32, 1)), 2470)
        nodes[2]["active"] = False
        nodes, cues, reference = document(
            json.dumps({"format": "phosphor-show/1", "nodes": nodes, "cues": [DEFAULT]})
        )
        self.assertEqual(reference, "")
        self.assertEqual(image(nodes, cues, 2)[12], 254)
        nodes[1]["device"] = nodes[0]["device"]
        with self.assertRaisesRegex(ValueError, "unique device"):
            image(nodes, cues, 3)


class Maintenance(unittest.TestCase):
    def test_only_successful_releases_enter_restorable_history(self):
        with tempfile.TemporaryDirectory() as root:
            releases = Releases(self.client, Path(root))
            node = {"id": 1, "x": 0, "y": 0, "active": True, "device": self.mac}
            project = {"nodes": [node], "cues": [DEFAULT.copy()]}
            releases.publish(project, False, lambda _: None)
            node["x"] = 1
            releases.publish(project, False, lambda _: None)
            node["device"] = "020000000099"
            with self.assertRaisesRegex(ValueError, "Not recently seen"):
                releases.publish(project, False, lambda _: None)
            restored = Releases(self.client, Path(root)).previous()
            self.assertEqual(restored["nodes"][0]["x"], 0)
            self.assertEqual(restored["nodes"][0]["device"], self.mac)

    def setUp(self):
        self.key = os.urandom(32)
        self.mac = "020000000003"
        self.token = secrets.token_hex(16)
        self.staged = self.released = 0
        self.received = []
        fixture = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                data = self.rfile.read(int(self.headers["Content-Length"]))
                token = fixture.token
                if self.path == "/ota":
                    data = ota_cipher(fixture.key, token, data)
                digest = hashlib.sha256(data).hexdigest()
                signed = f"{token} {self.path} {digest}".encode()
                if (
                    self.headers["X-Auth"]
                    != hmac.digest(fixture.key, signed, "sha256").hex()
                ):
                    self.send_error(403)
                    return
                fixture.received.append((self.path, data))
                if self.path == "/stage":
                    fixture.staged = int.from_bytes(data[4:12], "little")
                if self.path == "/release":
                    fixture.released = int.from_bytes(data, "little")
                fixture.token = secrets.token_hex(16)
                fixture.announce()
                self.send_response(200)
                self.end_headers()
                self.wfile.write(digest.encode())

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.client = Fleet(self.key, 0, self.server.server_port)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.announce()
        self.client.wait(self.mac, lambda n: True)

    def announce(self):
        data = (
            f"PP1 {self.mac} 0.2.0 0 {self.released} {self.staged} 0 25 {self.token} "
            f"0 0 0101010101010101 {'ab' * 32} -"
        ).encode()
        packet = data + b" " + hmac.digest(self.key, data, "sha256").hex().encode()
        self.assertIsNone(presence(os.urandom(32), packet, "127.0.0.1"))
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.sendto(packet, ("127.0.0.1", self.client.sock.getsockname()[1]))

    def tearDown(self):
        self.client.close()
        self.server.shutdown()
        self.server.server_close()

    def test_stage_and_commit_then_ota(self):
        blob = image(
            [{"id": 1, "x": 0, "y": 0, "active": True, "device": self.mac}],
            [DEFAULT],
            12,
        )
        self.assertEqual(
            self.client.rollout(blob, [self.mac], False, lambda _: None), 1
        )
        self.assertEqual(
            self.received, [("/stage", blob), ("/release", struct.pack("<Q", 12))]
        )
        data = os.urandom(3123)
        self.client.command(self.mac, "/ota", data)
        self.assertEqual(self.received[-1], ("/ota", data))

    def test_missing_devices_do_not_silently_become_a_single_device_release(self):
        for allow in (True, False):
            with self.assertRaises(ValueError):
                self.client.rollout(
                    bytes(20), [self.mac, "020000000002"], allow, lambda _: None
                )
        self.assertFalse(self.received)

    def test_large_release_checks_known_firmware_before_staging(self):
        nodes = []
        extend(nodes, 40)
        for node in nodes:
            node["device"] = f"{node['id']:012x}"
        nodes[-1]["device"] = self.mac
        blob = image(nodes, [DEFAULT], 12)
        node = self.client.snapshot()[self.mac]
        for version in ("0.3.1", "unknown"):
            snapshot = {self.mac: replace(node, version=version)}
            with patch.object(self.client, "snapshot", return_value=snapshot):
                with self.assertRaisesRegex(ValueError, "require firmware 0.3.2"):
                    self.client.rollout(blob, [n["device"] for n in nodes], True, lambda _: None)
        self.assertFalse(self.received)
