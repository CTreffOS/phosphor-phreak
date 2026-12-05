"""Stable stand names shared by the editor and provisioning tools."""

import hashlib

COLORS = """
Amber Blue Coral Golden Jade Lilac Ruby Silver
Apricot Aqua Ash Azure Berry Brass Bronze Cobalt
Copper Cream Cyan Denim Ebony Fern Flint Frost
Garnet Ginger Honey Indigo Ink Ivory Lemon Lime
Maple Marine Mint Moss Ochre Olive Onyx Opal
Orange Orchid Pearl Peach Pine Plum Poppy Quartz
Rose Rust Sable Sage Scarlet Sepia Slate Snow
Steel Teal Topaz Umber Violet Willow Wine Zinc
""".split()

LIGHTS = """
Beacon Comet Ember Flare Lantern Nova Spark Star
Arc Aurora Beam Blink Bloom Bolt Candle Corona
Crest Crown Dawn Dazzle Drift Dusk Echo Flash
Flicker Flux Forge Glare Gleam Glint Glow Glyph
Halo Haze Helix Kite Laser Lens Meteor Moon
Nimbus Orbit Photon Prism Pulse Quasar Ray Ring
Ripple Rocket Shard Shine Signal Sky Solar Spire
Sprite Streak Sun Tide Torch Trail Wave Wisp
""".split()


def friendly_name(mac, *, legacy=False):
    digest = hashlib.sha256(mac.lower().encode("ascii")).digest()
    color = COLORS[digest[0] % (8 if legacy else len(COLORS))]
    light = LIGHTS[digest[1] % (8 if legacy else len(LIGHTS))]
    return f"{color} {light}"


def network_name(mac, *, legacy=False):
    words = friendly_name(mac, legacy=legacy).replace(" ", "-")
    return f"Phosphor-{words}-{mac[-6:].upper()}"


def stand_label(mac, version):
    name = friendly_name(mac, legacy=version == "0.3.1")
    if not version:
        previous = friendly_name(mac, legacy=True)
        if previous != name:
            name = f"{name} / {previous}"
    return f"{name} ({mac})"


def setup_networks(mac):
    current = network_name(mac)
    previous = network_name(mac, legacy=True)
    return (current,) if current == previous else (current, previous)


if __name__ == "__main__":
    import json
    import sys
    from pathlib import Path

    tables = {"colors": COLORS, "lights": LIGHTS}
    Path(sys.argv[1]).write_text("".join(
        f"static const char *const {name}[] = {{{', '.join(map(json.dumps, words))}}};\n"
        for name, words in tables.items()
    ))
