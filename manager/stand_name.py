"""Stable stand names and the firmware's generated word tables."""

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


def friendly_name(mac):
    digest = hashlib.sha256(mac.lower().encode("ascii")).digest()
    color = COLORS[digest[0] % len(COLORS)]
    light = LIGHTS[digest[1] % len(LIGHTS)]
    return f"{color} {light}"


def network_name(mac):
    words = friendly_name(mac).replace(" ", "-")
    return f"Phosphor-{words}-{mac[-6:].upper()}"


if __name__ == "__main__":
    import json
    import sys
    from pathlib import Path

    tables = {"colors": COLORS, "lights": LIGHTS}
    Path(sys.argv[1]).write_text("".join(
        f"static const char *const {name}[] = {{{', '.join(map(json.dumps, words))}}};\n"
        for name, words in tables.items()
    ))
