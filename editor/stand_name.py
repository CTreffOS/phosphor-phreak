"""Stable stand names shared by the editor and provisioning tools."""

import hashlib


def friendly_name(mac):
    colors = ("Amber", "Blue", "Coral", "Golden", "Jade", "Lilac", "Ruby", "Silver")
    lights = ("Beacon", "Comet", "Ember", "Flare", "Lantern", "Nova", "Spark", "Star")
    digest = hashlib.sha256(mac.lower().encode("ascii")).digest()
    return f"{colors[digest[0] % len(colors)]} {lights[digest[1] % len(lights)]}"


def network_name(mac):
    return f"Phosphor-{friendly_name(mac).replace(' ', '-')}-{mac[-6:].upper()}"
