"""Smoke-test the local PR image with disposable keys and a fresh named volume."""

import base64
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from test_manager_bundles import API, OPERATOR, bundle


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True).strip()


@contextmanager
def manager(volume, keys):
    container = docker("run", "-d", "-p", "127.0.0.1::8000", "-v", f"{volume}:/data",
                       "-v", f"{keys}:/run/secrets:ro", "phosphor-manager-check")
    try:
        address = docker("port", container, "8000/tcp")
        subprocess.run(["curl", "--retry", "10", "--retry-all-errors", "--retry-delay", "1",
                        "-fsS", "-o", "/dev/null", f"http://{address}/"], check=True)
        with httpx.Client(base_url=f"http://{address}") as client:
            yield client
    finally:
        docker("rm", "-f", container)


def check(volume, keys):
    key = rsa.generate_private_key(65537, 3072)
    keys.chmod(0o755)
    (keys / "fleet_key").write_text(bytes(range(32)).hex())
    (keys / "firmware_public.pem").write_bytes(key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
    with manager(volume, keys) as client:
        assert client.get(API).json() == []
        for path in ("/static/engine.wasm", "/static/usb/esptool.js",
                     "/fonts/Hack-Regular.ttf", "/fonts/Jersey10-Regular.ttf"):
            assert client.get(path).raise_for_status().content
        data, _, files = bundle(key)
        response = client.post(API, headers=OPERATOR, json={"bundle": base64.b64encode(data).decode()})
        identity = response.raise_for_status().json()
    with manager(volume, keys) as client:
        assert client.get(API).json() == [identity]
        for name, content in files.items():
            assert client.get(f"{API}/{identity['sha256']}/bundle/{name}").content == content


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        volume = docker("volume", "create")
        try:
            check(volume, Path(folder))
        finally:
            docker("volume", "rm", volume)
