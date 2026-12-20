#!/usr/bin/env python3
"""Provision a stand over USB: register it with the Manager, then flash it.

Reads the stand's MAC, gets its stand number and key from the Manager, and
writes a verified signed bundle plus an identity record in one esptool run. NVS
(the stored release, test network and brightness) is never flashed. With
--wifi the stand imports a new test network on first boot.
"""

import argparse
import base64
import getpass
import json
import os
import struct
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zlib
from pathlib import Path

DEFAULT_MANAGER = "https://manager.phosphor-phreak.de"
# The basicauth user in front of the Manager; the password is the operator's.
MANAGER_USER = "operator"
# Plain HTTP only to a Manager on this computer, for testing.
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
# The stand shows its number in at most 6 bits.
MAX_STAND_NUMBER = 63

IDENTITY_OFFSET = 0x11000
IDENTITY_SIZE = 0x1000
IDENTITY_VERSION = 1
NVS = range(0x9000, 0xF000)


def identity_record(number, key, wifi=None):
    """Keep the original identity intact; optional Wi-Fi starts at byte 64."""
    record = struct.pack("<4sBB32s", b"PPID", IDENTITY_VERSION, number, key)
    record += struct.pack("<I", zlib.crc32(record))
    if wifi:
        # Distinguish an intentional reflash of the same network from a reboot.
        profile = struct.pack("<4s33s64s7s", b"PPW1", *wifi, os.urandom(7))
        record = record.ljust(64, b"\xff") + profile + struct.pack("<I", zlib.crc32(profile))
    return record + b"\xff" * (IDENTITY_SIZE - len(record))


def run_esptool(args):
    """Run esptool, showing its output as it goes, and return that output."""
    process = subprocess.Popen(
        [sys.executable, "-m", "esptool", *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    assert process.stdout is not None
    output = []
    for line in process.stdout:
        print(line, end="", flush=True)
        output.append(line)
    if process.wait():
        raise SystemExit(f"esptool failed (exit code {process.returncode}).")
    return "".join(output)


def esptool_option(value):
    # ESP-IDF writes esptool's old underscore spellings.
    return value.replace("_", "-")


class Build:
    """The firmware build as `idf.py build` describes it in flasher_args.json."""

    def __init__(self, directory):
        self.directory = Path(directory)
        path = self.directory / "flasher_args.json"
        try:
            args = json.loads(path.read_text())
            config = self.directory / "config/sdkconfig.json"
            if config.exists() and json.loads(config.read_text()).get("SECURE_SIGNED_ON_UPDATE_NO_SECURE_BOOT"):
                raise SystemExit("Signed build: use python -m firmware.upgrade on a provisioned stand.")
        except (OSError, ValueError) as e:
            raise SystemExit(f"Can't read {path}: build the firmware first ({e}).")
        extra = args["extra_esptool_args"]
        self.chip = extra["chip"]
        self.before = esptool_option(extra["before"])
        self.after = esptool_option(extra["after"])
        self.stub = extra.get("stub", True)
        self.write_flash_args = [
            esptool_option(a) if a.startswith("--") else a for a in args["write_flash_args"]
        ]
        self.files = {
            int(offset, 16): self.directory / name
            for offset, name in args["flash_files"].items()
        }
        for offset, file in self.files.items():
            end = offset + file.stat().st_size
            if offset < NVS.stop and end > NVS.start:
                raise SystemExit(f"{file.name} would overwrite NVS; check the partition table.")
            if offset < IDENTITY_OFFSET + IDENTITY_SIZE and end > IDENTITY_OFFSET:
                raise SystemExit(f"{file.name} would overwrite the identity record.")

    def connection_args(self, port):
        args = ["--chip", self.chip]
        if port:
            args += ["--port", port]
        return args + ["--before", self.before]

    def write_flash(self, port, identity_file):
        files = self.files | {IDENTITY_OFFSET: identity_file}
        return (
            self.connection_args(port)
            + ["--after", self.after]
            + ([] if self.stub else ["--no-stub"])
            + ["write-flash", *self.write_flash_args]
            + [a for offset in sorted(files) for a in (hex(offset), str(files[offset]))]
        )


class BundleBuild(Build):
    """A verified bundle's fixed write plan, without artifact-supplied options."""

    def __init__(self, bundle, directory):
        self.chip, self.before, self.after, self.stub = "esp32c3", "default-reset", "hard-reset", True
        self.write_flash_args = ["--flash-mode", "keep", "--flash-size", "keep", "--flash-freq", "keep"]
        self.files = {}
        for entry in bundle["manifest"]["files"]:
            path = Path(directory) / entry["name"]
            path.write_bytes(bundle["files"][entry["name"]])
            self.files[entry["address"]] = path
        marker = Path(directory) / "recovery.bin"
        marker.write_bytes(b"\xff" * 4096)
        self.files[0x12000] = marker


def read_mac(esptool, build, port):
    output = esptool(build.connection_args(port) + ["--after", "no-reset", "read-mac"])
    for label in ("BASE MAC:", "MAC:"):
        for line in output.splitlines():
            if line.startswith(label):
                mac = line[len(label) :].strip().replace(":", "").lower()
                if len(mac) == 12:
                    return mac
    raise SystemExit("esptool didn't report the stand's MAC.")


class NoRedirects(urllib.request.HTTPRedirectHandler):
    """Never carry the password to another address."""

    def redirect_request(self, *args):
        return None


def checked_answer(answer):
    """The stand number and key from the Manager's answer, or None if it's not one."""
    try:
        number, key = answer["number"], bytes.fromhex(answer["key"])
    except (TypeError, KeyError, ValueError):
        return None
    if type(number) is not int or not 1 <= number <= MAX_STAND_NUMBER or len(key) != 32:
        return None
    return number, key


def register(manager, password, mac, number, replace):
    """Ask the Manager for the stand's number and key; stop if it can't answer."""
    body = {"mac": mac}
    if number is not None:
        body["number"] = number
    if replace:
        body["replace"] = True
    credentials = base64.b64encode(f"{MANAGER_USER}:{password}".encode()).decode()
    request = urllib.request.Request(
        manager.rstrip("/") + "/api/provision",
        data=json.dumps(body).encode(),
        method="POST",
        headers={
            "Content-Type": "application/json",
            "X-Manager": "1",
            "Authorization": f"Basic {credentials}",
        },
    )
    try:
        with urllib.request.build_opener(NoRedirects).open(request, timeout=20) as response:
            body = response.read()
    except urllib.error.HTTPError as e:
        with e:
            if e.code == 401:
                raise SystemExit("The Manager refused the password. Nothing was flashed.")
            try:
                reason = json.load(e).get("error", "")
            except (ValueError, AttributeError):
                reason = ""
        hint = " Add --replace to move the number to this stand." if e.code == 409 and number else ""
        raise SystemExit(f"The Manager refused (HTTP {e.code}): {reason}{hint} Nothing was flashed.")
    except (urllib.error.URLError, OSError) as e:
        reason = getattr(e, "reason", e)
        raise SystemExit(f"Can't reach the Manager at {manager}: {reason}. Nothing was flashed.")
    try:
        registered = checked_answer(json.loads(body))
    except (ValueError, RecursionError):
        registered = None
    if registered is None:
        raise SystemExit("The Manager's answer doesn't look right. Nothing was flashed.")
    return registered


def provision_one(args, password, esptool, wifi):
    from firmware.bundle import load

    try:
        bundle = load(args.bundle, args.public_key.read_bytes())
    except (OSError, ValueError) as error:
        raise SystemExit(str(error)) from None
    with tempfile.TemporaryDirectory() as folder:
        build = BundleBuild(bundle, folder)
        mac = read_mac(esptool, build, args.port)
        print(f"Stand MAC {mac}: registering with the Manager...", flush=True)
        number, key = register(args.manager, password, mac, args.number, args.replace)
        identity = Path(folder) / "identity.bin"
        with os.fdopen(os.open(identity, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            f.write(identity_record(number, key, wifi))
        esptool(build.write_flash(args.port, identity))
    print(f"Stand {number}: check the strip, put the sticker on")


def main(argv=None, *, esptool=run_esptool, ask=getpass.getpass, wait=input, environ=os.environ):
    parser = argparse.ArgumentParser(
        description="Provision a stand over USB: register it with the Manager, then flash it."
    )
    parser.add_argument("--manager", default=DEFAULT_MANAGER, help="Manager URL")
    parser.add_argument("--port", help="serial port (esptool finds it if left out)")
    parser.add_argument("--number", type=int, choices=range(1, MAX_STAND_NUMBER + 1),
                        metavar="N", help=f"give the stand stand number N (1-{MAX_STAND_NUMBER})")
    parser.add_argument("--replace", action="store_true",
                        help="with --number: take the number from the stand that holds it")
    parser.add_argument("--loop", action="store_true",
                        help="provision one stand after another")
    parser.add_argument("--wifi", action="store_true",
                        help="prompt once to replace the saved WPA2 test network")
    parser.add_argument("--bundle", type=Path, required=True, help="complete signed firmware bundle ZIP")
    parser.add_argument("--public-key", type=Path, required=True, help="trusted RSA-3072 public PEM")
    args = parser.parse_args(argv)
    if args.replace and args.number is None:
        parser.error("--replace needs --number.")
    if args.loop and args.number is not None:
        parser.error("--number gives one stand its number; it can't be used with --loop.")
    url = urllib.parse.urlsplit(args.manager)
    if url.scheme != "https" and not (url.scheme == "http" and url.hostname in LOCAL_HOSTS):
        parser.error("--manager must be an https:// URL (http:// only on this computer).")
    # Kept in memory only, never written anywhere.
    password = environ.get("MANAGER_PASSWORD") or ask("Manager password: ")
    wifi = None
    if args.wifi:
        ssid = wait("Test network SSID: ").encode()
        if not 1 <= len(ssid) <= 32 or b"\0" in ssid:
            raise SystemExit("Test network SSID must be 1–32 UTF-8 bytes without NUL.")
        secret = ask("Test network password: ").encode()
        if not 8 <= len(secret) <= 63 or b"\0" in secret:
            raise SystemExit("Test network password must be 8–63 UTF-8 bytes without NUL.")
        wifi = ssid, secret
    while True:
        try:
            provision_one(args, password, esptool, wifi)
        except SystemExit as failure:
            if not args.loop:
                raise
            print(failure)
        if not args.loop:
            return
        try:
            wait("Plug in the next stand and press Enter (Ctrl+C to stop). ")
        except (KeyboardInterrupt, EOFError):
            print()
            return


if __name__ == "__main__":
    main()
