#!/usr/bin/env python3
"""Provision a stand over USB: register it with the Manager, then flash it.

Reads the stand's MAC, gets its stand number and key from the Manager, and
writes the firmware build plus an identity record in one esptool run. NVS
(the stored release, test network and brightness) is left untouched.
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
import urllib.request
import zlib
from pathlib import Path

DEFAULT_MANAGER = "https://manager.phosphor-phreak.de"
DEFAULT_BUILD = Path(__file__).resolve().parent / "build"
# The basicauth user in front of the Manager; the password is the operator's.
USER = "operator"

IDENTITY_OFFSET = 0x11000
IDENTITY_SIZE = 0x1000
IDENTITY_VERSION = 1
NVS = range(0x9000, 0xF000)


def identity_record(number, key):
    """The raw identity partition: magic, version, stand number, key, CRC32, then 0xFF."""
    record = struct.pack("<4sBB32s", b"PPID", IDENTITY_VERSION, number, key)
    record += struct.pack("<I", zlib.crc32(record))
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

    def connection(self, port):
        args = ["--chip", self.chip]
        if port:
            args += ["--port", port]
        return args + ["--before", self.before]

    def write_flash(self, port, identity_file):
        files = self.files | {IDENTITY_OFFSET: identity_file}
        return (
            self.connection(port)
            + ["--after", self.after]
            + ([] if self.stub else ["--no-stub"])
            + ["write-flash", *self.write_flash_args]
            + [a for offset in sorted(files) for a in (hex(offset), str(files[offset]))]
        )


def read_mac(esptool, build, port):
    output = esptool(build.connection(port) + ["--after", "no-reset", "read-mac"])
    for label in ("BASE MAC:", "MAC:"):
        for line in output.splitlines():
            if line.startswith(label):
                mac = line[len(label) :].strip().replace(":", "").lower()
                if len(mac) == 12:
                    return mac
    raise SystemExit("esptool didn't report the stand's MAC.")


def register(manager, password, mac, number, replace):
    """Ask the Manager for the stand's number and key; stop if it can't answer."""
    body = {"mac": mac}
    if number is not None:
        body["number"] = number
    if replace:
        body["replace"] = True
    credentials = base64.b64encode(f"{USER}:{password}".encode()).decode()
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
        with urllib.request.urlopen(request, timeout=20) as response:
            answer = json.load(response)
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
    except (urllib.error.URLError, OSError, ValueError) as e:
        reason = getattr(e, "reason", e)
        raise SystemExit(f"Can't reach the Manager at {manager}: {reason}. Nothing was flashed.")
    key = bytes.fromhex(answer["key"])
    if len(key) != 32 or not 1 <= answer["number"] <= 63:
        raise SystemExit("The Manager's answer doesn't look right. Nothing was flashed.")
    return answer["number"], key


def provision_one(args, password, esptool):
    build = Build(args.build)
    mac = read_mac(esptool, build, args.port)
    print(f"Stand MAC {mac}: registering with the Manager...", flush=True)
    number, key = register(args.manager, password, mac, args.number, args.replace)
    with tempfile.TemporaryDirectory() as folder:
        identity = Path(folder) / "identity.bin"
        with os.fdopen(os.open(identity, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            f.write(identity_record(number, key))
        esptool(build.write_flash(args.port, identity))
    print(f"Stand {number}: check the strip, put the sticker on")


def main(argv=None, *, esptool=run_esptool, ask=getpass.getpass, wait=input, environ=os.environ):
    parser = argparse.ArgumentParser(
        description="Provision a stand over USB: register it with the Manager, then flash it."
    )
    parser.add_argument("--manager", default=DEFAULT_MANAGER, help="Manager URL")
    parser.add_argument("--port", help="serial port (esptool finds it if left out)")
    parser.add_argument("--number", type=int, choices=range(1, 64), metavar="N",
                        help="give the stand this stand number (1-63)")
    parser.add_argument("--replace", action="store_true",
                        help="with --number: take the number from the stand that holds it")
    parser.add_argument("--loop", action="store_true",
                        help="provision one stand after another")
    parser.add_argument("--build", type=Path, default=DEFAULT_BUILD,
                        help="ESP-IDF build directory")
    args = parser.parse_args(argv)
    if args.replace and args.number is None:
        parser.error("--replace needs --number.")
    if args.loop and args.number is not None:
        parser.error("--number gives one stand its number; it can't be used with --loop.")
    # Kept in memory only, never written anywhere.
    password = environ.get("MANAGER_PASSWORD") or ask("Manager password: ")
    provision_one(args, password, esptool)
    while args.loop:
        try:
            wait("Plug in the next stand and press Enter (Ctrl+C to stop). ")
        except (KeyboardInterrupt, EOFError):
            print()
            return
        provision_one(args, password, esptool)


if __name__ == "__main__":
    main()
