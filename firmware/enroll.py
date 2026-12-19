#!/usr/bin/env python3
"""Watch a NetworkManager Wi-Fi interface and enroll Phosphor setup hotspots."""

import argparse
import getpass
import hmac
from dataclasses import dataclass, field
import http.client
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import time
from urllib.parse import urlencode
import uuid
import warnings

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "editor"))
from stand_name import setup_networks


def load_key(path):
    key = bytes.fromhex(path.read_text().strip())
    if len(key) != 32:
        raise ValueError("Expected a 32-byte fleet key.")
    return key


def setup_password(key, mac):
    """The old firmware's setup hotspot password (retired with this script)."""
    return hmac.digest(key, ("wifi-setup:" + mac).encode(), "sha256")[:8].hex()


@dataclass(frozen=True)
class Hotspot:
    mac: str
    bssid: str
    ssid: str


@dataclass(frozen=True)
class TargetNetwork:
    ssid: str
    password: str = field(repr=False)
    channel: int


def nm(*args, secret=None):
    result = subprocess.run(
        ["nmcli", "--wait", "30", *args], input=secret, text=True,
        capture_output=True, env={**os.environ, "LC_ALL": "C"}, timeout=40,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "NetworkManager command failed.")
    return result.stdout.strip()


def candidates(scan):
    for line in scan.splitlines():
        match = re.fullmatch(r"((?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}):([^:]*):(.*)", line)
        if not match:
            continue
        bssid, security, ssid = match.groups()
        if "WPA2" not in security.split() or "802.1X" in security:
            continue
        # ESP32-C3 fleet firmware uses the station MAC plus one in the last
        # octet for the AP interface (including ff -> 00 without a carry).
        ap = bytes.fromhex(bssid.replace(":", ""))
        mac = (ap[:-1] + bytes([(ap[-1] - 1) % 256])).hex()
        if ssid in setup_networks(mac):
            yield Hotspot(mac, bssid, ssid)


class SubmissionUnconfirmed(RuntimeError):
    pass


class SubmissionRejected(RuntimeError):
    pass


class SetupConnection(http.client.HTTPConnection):
    def __init__(self, iface):
        super().__init__("192.168.4.1", timeout=6)
        self.iface = iface

    def connect(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, os.fsencode(self.iface))
            sock.settimeout(self.timeout)
            sock.connect((self.host, self.port))
        except BaseException:
            sock.close()
            raise
        self.sock = sock


def submit(iface, target):
    conn = SetupConnection(iface)
    try:
        conn.request("GET", "/")
        page = conn.getresponse()
        body = page.read(16384)
        token = re.search(rb'name="token" value="([0-9a-f]{32})"', body)
        if page.status != 200 or not token or b'action="/wifi"' not in body:
            raise RuntimeError("Stand did not return its Wi-Fi setup form.")
        data = urlencode(dict(ssid=target.ssid, password=target.password, channel=target.channel,
                              token=token[1].decode()))
        try:
            conn.request("POST", "/wifi", data, {"Content-Type": "application/x-www-form-urlencoded"})
            response = conn.getresponse()
            if response.status != 200:
                raise SubmissionRejected(f"Stand rejected the settings (HTTP {response.status}).")
        except (OSError, http.client.HTTPException) as error:
            raise SubmissionUnconfirmed("Connection lost while submitting settings.") from error
    finally:
        conn.close()


class RestoreError(RuntimeError):
    pass


def enroll(iface, hotspot, key, target):
    previous = nm("-g", "GENERAL.CON-UUID", "device", "show", iface)
    profile = str(uuid.uuid4())
    hotspot_key = setup_password(key, hotspot.mac)
    nm("connection", "add", "save", "no", "type", "wifi", "ifname", iface,
       "connection.uuid", profile, "con-name", hotspot.ssid + "-enrollment", "autoconnect", "no",
       "ssid", hotspot.ssid, "wifi.bssid", hotspot.bssid, "wifi-sec.key-mgmt", "wpa-psk",
       "wifi-sec.proto", "rsn", "wifi-sec.psk-flags", "2",
       "ipv4.never-default", "yes", "ipv6.method", "disabled")
    try:
        nm("connection", "up", "uuid", profile, "ifname", iface,
           "passwd-file", "/dev/stdin", secret=f"802-11-wireless-security.psk:{hotspot_key}\n")
        submit(iface, target)
        print(f"{hotspot.ssid}: settings accepted. Check Fleet on {target.ssid} to confirm the join.", flush=True)
    finally:
        try:
            nm("connection", "delete", "uuid", profile)
        except (RuntimeError, subprocess.SubprocessError) as error:
            raise RestoreError(f"Could not remove temporary Wi-Fi profile: {error}") from error
        finally:
            if previous and previous != "--":
                try:
                    nm("connection", "up", "uuid", previous, "ifname", iface)
                except (RuntimeError, subprocess.SubprocessError) as error:
                    raise RestoreError(f"Could not restore Wi-Fi on {iface}: {error}") from error


def valid_field(value, minimum, maximum):
    data = value.encode()
    return minimum <= len(data) <= maximum and all(b >= 32 and b != 127 for b in data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--interface", required=True, help="Wi-Fi device from nmcli device status")
    parser.add_argument("--ssid", required=True, help="target 2.4 GHz WPA2-Personal network")
    parser.add_argument("--channel", type=int, required=True, choices=range(1, 12))
    parser.add_argument("--key", type=Path, default=Path("fleet.key"), help="fleet.key file")
    args = parser.parse_args()
    if not valid_field(args.ssid, 1, 32):
        parser.error("Expected a network name of 1–32 bytes without ASCII control characters.")
    key = load_key(args.key)
    if nm("-g", "GENERAL.TYPE", "device", "show", args.interface) != "wifi":
        parser.error("Select a NetworkManager Wi-Fi interface.")
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            password = getpass.getpass(f"Password for {args.ssid}: ")
        except getpass.GetPassWarning:
            parser.error("Use a terminal that supports hidden password entry.")
    if not valid_field(password, 8, 63):
        parser.error("Expected a WPA2 password of 8–63 bytes without ASCII control characters.")
    watch(args.interface, key, TargetNetwork(args.ssid, password, args.channel))


def watch(iface, key, target):
    submissions = {}
    wait_for_departure = set()
    retry_after = {}
    print(f"Watching {iface} for setup hotspots. Press Ctrl+C to stop.", flush=True)
    while True:
        try:
            scan = nm("-t", "--escape", "no", "-f", "BSSID,SECURITY,SSID", "device",
                      "wifi", "list", "ifname", iface, "--rescan", "yes")
        except (RuntimeError, subprocess.SubprocessError) as error:
            print(f"Scan failed: {error} Retrying in 5 seconds.", file=sys.stderr)
            time.sleep(5)
            continue
        hotspots = list(candidates(scan))
        wait_for_departure.intersection_update(h.mac for h in hotspots)
        for hotspot in hotspots:
            mac = hotspot.mac
            if (submissions.get(mac, 0) >= 2 or mac in wait_for_departure
                    or time.monotonic() < retry_after.get(mac, 0)):
                continue
            print(f"{hotspot.ssid}: connecting to enroll {mac}.", flush=True)
            try:
                enroll(iface, hotspot, key, target)
            except RestoreError:
                raise
            except SubmissionUnconfirmed as error:
                print(f"{hotspot.ssid}: {error} Check Fleet for confirmation.", file=sys.stderr)
                wait_for_departure.add(mac)
            except SubmissionRejected as error:
                print(f"{hotspot.ssid}: {error}", file=sys.stderr)
            except (OSError, RuntimeError, subprocess.SubprocessError, http.client.HTTPException) as error:
                retry_after[mac] = time.monotonic() + 30
                print(f"{hotspot.ssid}: {error} Retrying in 30 seconds.", file=sys.stderr)
                break
            else:
                wait_for_departure.add(mac)
            submissions[mac] = submissions.get(mac, 0) + 1
            retry_after[mac] = time.monotonic() + 45
            if submissions[mac] == 2:
                print(f"{hotspot.ssid}: no further submissions this run.", flush=True)
            break
        time.sleep(5)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
