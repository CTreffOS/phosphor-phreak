import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KEY = bytes(range(32))


def admin_url(base, section=""):
    return base + "/admin" + (f"#{section}" if section else "")


@contextmanager
def manager():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    base = f"http://127.0.0.1:{port}"

    def request(path, method="GET", body=None, headers=None):
        raw = None if body is None else json.dumps(body).encode()
        hdr = {"Content-Type": "application/json", "X-Manager": "1"} | (headers or {})
        with urllib.request.urlopen(urllib.request.Request(base + path, data=raw, headers=hdr, method=method), timeout=5) as response:
            return json.load(response)

    with tempfile.TemporaryDirectory(prefix="manager-browser-") as temp:
        folder = Path(temp)
        (folder / "fleet-key").write_text(KEY.hex() + "\n")
        env = os.environ | {"MANAGER_DATABASE": str(folder / "manager.sqlite3"),
                            "MANAGER_FLEET_KEY": str(folder / "fleet-key")}
        python = os.environ.get("MANAGER_PYTHON", sys.executable)
        with (folder / "server.log").open("w+") as log:
            server = subprocess.Popen([python, "-m", "uvicorn", "--factory", "manager.app:create_app",
                                       "--workers", "1", "--host", "127.0.0.1", "--port", str(port)],
                                      cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
            try:
                for _ in range(100):
                    try:
                        draft = request("/api/draft")
                        break
                    except OSError:
                        if server.poll() is not None:
                            log.seek(0)
                            raise RuntimeError(log.read())
                        time.sleep(.1)
                else:
                    raise RuntimeError("Manager failed to start")
                yield base, request, draft
            finally:
                server.terminate()
                server.wait(timeout=10)
