"""Generate local provisioning settings without embedding them in show files."""

import argparse
import json
import os
import secrets
from pathlib import Path

import yaml

p = argparse.ArgumentParser()
p.add_argument("--channel", required=True, type=int, choices=range(1, 12))
p.add_argument("--secrets", type=Path, default=Path("secrets.yaml"))
p.add_argument("--key", type=Path, default=Path("fleet.key"))
a = p.parse_args()
s = yaml.safe_load(a.secrets.read_text())

if not a.key.exists():
    with os.fdopen(
        os.open(a.key, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w"
    ) as f:
        f.write(secrets.token_hex(32) + "\n")
key = bytes.fromhex(a.key.read_text().strip())
if len(key) != 32:
    raise SystemExit("Expected a 32-byte fleet key.")
ssid, pw = s["wifi_ssid"], s["wifi_password"]
if not (1 <= len(ssid.encode()) <= 32 and len(pw.encode()) <= 63):
    raise SystemExit("Invalid Wi-Fi credentials.")
path = Path(__file__).parent / "main/provision.h"
with os.fdopen(
    os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w"
) as header:
    header.write(
        f"#define AP_SSID {json.dumps(ssid, ensure_ascii=False)}\n"
        f"#define AP_PASS {json.dumps(pw, ensure_ascii=False)}\n"
        f"#define CHANNEL {a.channel}\n"
        "static const unsigned char key[32]={" + ",".join(map(str, key)) + "};\n"
    )
