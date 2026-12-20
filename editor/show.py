"""Portable show documents and the compact image played by both renderers."""

import ctypes
import json
import re
import struct
from pathlib import Path

from plan import MAX_PLACES, decode

EFFECTS = ("Solid", "Fade", "Pulse")
DIRECTIONS = ("Left to right", "Right to left", "Top to bottom", "Bottom to top")
DEFAULT = {
    "effect": "Pulse",
    "seconds": 6.0,
    "direction": "Left to right",
    "width": 23,
    "base": "000000b8",
    "accent": "9f3add00",
}
MAC = re.compile(r"[0-9a-f]{12}")


def image(nodes, cues, revision, preview=False):
    if not 1 <= len(cues) <= 32:
        raise ValueError("Use 1 to 32 cues.")
    places = bytearray()
    assigned = set()
    for n in nodes:
        if not n["active"]:
            continue
        device = f"{n['id']:012x}" if preview else n.get("device", "")
        if not MAC.fullmatch(device) or device in assigned:
            raise ValueError(f"Assign a unique device to place {n['id']}.")
        assigned.add(device)
        places.extend(
            bytes.fromhex(device) + bytes(round(n[k] * 255) for k in ("x", "y"))
        )
    if not places:
        raise ValueError("Include at least one place in the show.")
    if len(assigned) > MAX_PLACES:
        raise ValueError(f"Include at most {MAX_PLACES} places in the show.")
    data = (
        bytearray(struct.pack("<4sQBB", b"PP01", revision, len(assigned), len(cues)))
        + places
    )
    for q in cues:
        if not isinstance(q, dict):
            raise TypeError("Invalid cue.")
        try:
            duration = round(q["seconds"] * 10)
            width = round(q["width"] * 255 / 100)
            if not 1 <= duration <= 36000 or not 1 <= width <= 255:
                raise ValueError
            for k in ("base", "accent"):
                if not re.fullmatch("[0-9a-fA-F]{8}", q[k]):
                    raise ValueError
            data.extend(
                struct.pack(
                    "<BHBB",
                    EFFECTS.index(q["effect"]),
                    duration,
                    DIRECTIONS.index(q["direction"]),
                    width,
                )
            )
            data.extend(bytes.fromhex(q["base"] + q["accent"]))
        except (KeyError, ValueError, TypeError, OverflowError) as e:
            raise ValueError(
                "Check cue duration, width, direction and RGBW colors."
            ) from e
    return bytes(data)


def loop_ms(blob):
    """The loop length of an image made by `image`, as the engine's `pp_length` adds it up."""
    places, cues = blob[12], blob[13]
    offset = 14 + places * 8
    return sum(
        struct.unpack_from("<H", blob, offset + i * 13 + 1)[0] * 100 for i in range(cues)
    )


def document(text):
    d = json.loads(text)
    if not isinstance(d, dict):
        raise TypeError("Expected a show project.")
    if d.get("format") == "fleet-room/1":
        return decode(text), [DEFAULT.copy()], ""
    if d.get("format") != "phosphor-show/1":
        raise ValueError("Unsupported project format.")
    nodes = decode(json.dumps({"format": "fleet-room/1", "nodes": d.get("nodes")}))
    for n in nodes:
        if "device" in n and (
            not isinstance(n["device"], str) or not MAC.fullmatch(n["device"])
        ):
            raise ValueError("Invalid device assignment.")
    cues = d.get("cues")
    if not isinstance(cues, list):
        raise TypeError("Missing timeline.")
    preview_image(cues)
    return nodes, cues, checked_reference(d.get("top_edge", ""))


def checked_reference(reference):
    """The landmark the room map's top edge faces, such as "Stage"; may be empty."""
    if not isinstance(reference, str) or len(reference) > 40 or not reference.isprintable():
        raise ValueError("Invalid room reference.")
    return reference


def preview_image(cues):
    """Validate and compile a timeline without requiring provisioned stands."""
    return image([{"id": 1, "active": True, "x": 0, "y": 0}], cues, 1, True)


class Renderer:
    def __init__(self):
        lib = ctypes.CDLL(str(Path(__file__).with_name("libphosphor.so")))
        self.sample = lib.pp_color
        self.sample.argtypes = [
            ctypes.c_char_p,
            ctypes.c_size_t,
            ctypes.c_uint8,
            ctypes.c_uint8,
            ctypes.c_uint32,
            ctypes.c_void_p,
        ]
        self.sample.restype = None
        self.pixel = (ctypes.c_uint8 * 4)()

    def rgb(self, blob, x, y, ms, brightness):
        self.sample(blob, len(blob), round(x * 255), round(y * 255), ms, self.pixel)
        r, g, b, w = self.pixel
        return tuple(
            min(255, c + w * t) / 255 * (brightness / 100) ** 0.45
            for c, t in zip((r, g, b), (1, 0.88, 0.65))
        )
