"""Optional real proxy check: TRAEFIK_BIN=/path/to/traefik uv run --locked python -m unittest discover -s tests -p test_firmware_ci_proxy.py."""

import os
import socket
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.environ.get("TRAEFIK_BIN"), "Set TRAEFIK_BIN to exercise the real proxy.")
class UploadProxy(unittest.TestCase):
    def test_routes_without_basic_auth(self):
        class Upstream(BaseHTTPRequestHandler):
            def do_POST(self):
                self.send_response(209)
                self.end_headers()

            do_GET = do_POST
            do_HEAD = do_POST
            do_DELETE = do_POST

            def log_message(self, *_):
                pass

        upstream = ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
        worker = threading.Thread(target=upstream.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(upstream.server_close)
        self.addCleanup(worker.join)
        self.addCleanup(upstream.shutdown)
        labels = yaml.safe_load((ROOT / "compose.yaml").read_text())["services"]["manager"]["labels"]
        routers = {}
        for key, value in labels.items():
            prefix = "traefik.http.routers."
            if key.startswith(prefix):
                name, field = key[len(prefix):].split(".", 1)
                if field in ("rule", "service", "priority", "middlewares"):
                    routers.setdefault(name, {})[field] = value
        for router in routers.values():
            router["entryPoints"] = ["test"]
            if "priority" in router:
                router["priority"] = int(router["priority"])
            if "middlewares" in router:
                router["middlewares"] = router["middlewares"].split(",")
        # Disposable fixture from Traefik's Basic Auth documentation (test/test).
        middleware = {"phosphor-manager-auth": {"basicAuth": {
            "users": ["test:$apr1$H6uskkkW$IgXLP6ewTrSuBkTrqE8wj/"]}}}
        config = {"http": {"routers": routers, "middlewares": middleware, "services": {
            "phosphor-manager": {"loadBalancer": {"servers": [
                {"url": f"http://127.0.0.1:{upstream.server_port}"}]}}}}}
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        with tempfile.TemporaryDirectory() as folder:
            config_path = Path(folder) / "routes.yaml"
            config_path.write_text(yaml.safe_dump(config))
            with (Path(folder) / "proxy.log").open("w+") as log:
                process = subprocess.Popen(
                    [os.environ["TRAEFIK_BIN"], "--global.checknewversion=false",
                     "--global.sendanonymoususage=false", f"--entrypoints.test.address=127.0.0.1:{port}",
                     f"--providers.file.filename={config_path}"], stdout=log, stderr=subprocess.STDOUT)
                try:
                    for _ in range(100):
                        try:
                            urllib.request.urlopen(urllib.request.Request(
                                f"http://127.0.0.1:{port}/api/draft",
                                headers={"Host": "manager.phosphor-phreak.de"}), timeout=.1).close()
                        except urllib.error.HTTPError as error:
                            if error.code == 401:
                                error.close()
                                break
                            error.close()
                        except OSError:
                            if process.poll() is not None:
                                log.seek(0)
                                self.fail(log.read())
                        time.sleep(.05)
                    else:
                        log.seek(0)
                        self.fail(log.read())
                    for method, path, expected in [
                        ("GET", "/", 209),
                        ("GET", "/api/public/live", 209),
                        ("GET", "/api/public/map", 209),
                        ("POST", "/api/map", 401),
                        ("GET", "/static/ui/assets/live.js", 209),
                        ("HEAD", "/api/public/live", 209),
                        ("GET", "/favicon.svg", 209),
                        ("GET", "/fonts/Hack-Regular.ttf", 209),
                        ("GET", "/fonts/Jersey10-Regular.ttf", 209),
                        ("GET", "/static/engine.wasm", 209),
                        ("GET", "/static/ui/index.html", 401),
                        ("GET", "/static/usb/esptool.js", 401),
                        ("GET", "/api/draft", 401),
                        ("GET", "/admin", 401),
                        ("GET", "/api/live", 401),
                        ("GET", "/api/stands", 401),
                        ("POST", "/api/public/live", 401),
                        ("GET", "/api/public/live/extra", 401),
                        ("POST", "/api/ci/firmware-bundles", 209),
                        ("POST", "/stand/v1/poll", 209),
                        ("GET", "/api/ci/firmware-bundles", 401),
                        ("DELETE", "/api/ci/firmware-bundles", 401),
                        ("POST", "/api/ci/firmware-bundles/", 401),
                        ("POST", "/api/ci/firmware-bundles/extra", 401),
                        ("GET", "/api/firmware", 401),
                        ("POST", "/api/firmware", 401),
                        ("POST", "/api/provision", 401),
                        ("POST", "/api/firmware/rollout/start", 401),
                    ]:
                        with self.subTest(method=method, path=path):
                            request = urllib.request.Request(
                                f"http://127.0.0.1:{port}{path}", method=method,
                                headers={"Host": "manager.phosphor-phreak.de",
                                         "Authorization": "Bearer disposable-test-token"})
                            try:
                                response = urllib.request.urlopen(request, timeout=5)
                            except urllib.error.HTTPError as error:
                                response = error
                            with response:
                                self.assertEqual(response.status, expected)
                finally:
                    process.terminate()
                    process.wait(timeout=10)
