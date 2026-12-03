"""Print one stand's setup hotspot credentials on the provisioning computer."""
import argparse
import hmac
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "editor"))
from stand_name import network_name

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("mac", help="Stand's Wi-Fi station MAC")
parser.add_argument("--key", type=Path, default=Path("fleet.key"))
args = parser.parse_args()
mac = args.mac.replace(":", "").lower()
if not re.fullmatch("[0-9a-f]{12}", mac):
    parser.error("Expected a 6-byte MAC.")
key = bytes.fromhex(args.key.read_text().strip())
if len(key) != 32:
    parser.error("Expected a 32-byte fleet key.")
print("Network:", network_name(mac))
print("Firmware 0.3.0 network:", "Phosphor-" + mac[-6:].upper())
print("Password:", hmac.digest(key, ("wifi-setup:" + mac).encode(), "sha256")[:8].hex())
print("Setup page: http://192.168.4.1/")
