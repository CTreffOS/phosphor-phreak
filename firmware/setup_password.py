"""Print one stand's setup hotspot credentials on the provisioning computer."""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "editor"))
from stand_name import setup_networks
if __package__:
    from .setup_credentials import load_key, setup_password
else:
    from setup_credentials import load_key, setup_password

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("mac", help="Stand's Wi-Fi station MAC")
parser.add_argument("--key", type=Path, default=Path("fleet.key"))
args = parser.parse_args()
mac = args.mac.replace(":", "").lower()
if not re.fullmatch("[0-9a-f]{12}", mac):
    parser.error("Expected a 6-byte MAC.")
try:
    key = load_key(args.key)
except ValueError as error:
    parser.error(str(error))
current, *previous = setup_networks(mac)
print("Network:", current)
for name in previous:
    print("Firmware 0.3.1 network:", name)
print("Password:", setup_password(key, mac))
print("Setup page: http://192.168.4.1/")
