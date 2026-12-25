"""Compact show images for stand playback and Timeline previews."""

import ctypes as c
import re
from pathlib import Path

from .plan import MAX_PLACES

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


class Assignment(c.Structure):
    _fields_ = [("mac", c.c_uint8 * 6), ("x", c.c_uint8), ("y", c.c_uint8)]


RGBW = c.c_uint8 * 4


def rgbw(value):
    if not re.fullmatch("[0-9a-fA-F]{8}", value):
        raise ValueError
    return RGBW.from_buffer_copy(bytes.fromhex(value))


class Cue(c.Structure):
    _fields_ = [
        ("duration_ds", c.c_uint16),
        ("effect", c.c_uint8),
        ("direction", c.c_uint8),
        ("width", c.c_uint8),
        ("base", RGBW),
        ("accent", RGBW),
    ]


engine = c.CDLL(str(Path(__file__).resolve().parents[1] / "firmware/libphosphor.so"))
engine.pp_max_image.restype = c.c_size_t
engine.pp_duration_ds.argtypes = [c.c_double]
engine.pp_duration_ds.restype = c.c_uint16
engine.pp_encode.argtypes = [
    c.c_uint64, c.POINTER(Assignment), c.c_size_t, c.POINTER(Cue), c.c_size_t,
    c.POINTER(c.c_uint8), c.c_size_t,
]
engine.pp_encode.restype = c.c_size_t
engine.pp_length.argtypes = [c.c_char_p, c.c_size_t]
engine.pp_length.restype = c.c_uint32


def engine_coordinates(place):
    return [round(place[k] * 255) for k in ("x", "y")]


def image(nodes, cues, revision, preview=False):
    if not 1 <= len(cues) <= 32:
        raise ValueError("Use 1 to 32 cues.")
    places = []
    assigned = set()
    for n in nodes:
        if not n["active"]:
            continue
        device = f"{n['id']:012x}" if preview else n.get("device", "")
        if not MAC.fullmatch(device) or device in assigned:
            raise ValueError(f"Assign a unique device to place {n['id']}.")
        assigned.add(device)
        mac = (c.c_uint8 * 6).from_buffer_copy(bytes.fromhex(device))
        x, y = bytes(engine_coordinates(n))
        places.append(Assignment(mac, x, y))
    if not places:
        raise ValueError("Include at least one place in the show.")
    if len(assigned) > MAX_PLACES:
        raise ValueError(f"Include at most {MAX_PLACES} places in the show.")
    if not 0 <= revision < 1 << 64:
        raise ValueError("Invalid show revision.")
    timeline = []
    for q in cues:
        if not isinstance(q, dict):
            raise TypeError("Invalid cue.")
        try:
            if not isinstance(q["seconds"], (int, float)):
                raise ValueError
            duration = engine.pp_duration_ds(float(q["seconds"]))
            width = round(q["width"] * 255 / 100)
            if not duration or not 1 <= width <= 255:
                raise ValueError
            timeline.append(
                Cue(
                    duration,
                    EFFECTS.index(q["effect"]),
                    DIRECTIONS.index(q["direction"]),
                    width,
                    rgbw(q["base"]),
                    rgbw(q["accent"]),
                )
            )
        except (KeyError, ValueError, TypeError, OverflowError) as e:
            raise ValueError(
                "Check cue duration, width, direction and RGBW colors."
            ) from e
    data = (c.c_uint8 * engine.pp_max_image())()
    size = engine.pp_encode(
        revision, (Assignment * len(places))(*places), len(places),
        (Cue * len(timeline))(*timeline), len(timeline), data, len(data),
    )
    if not size:
        raise ValueError("Invalid show.")
    return bytes(memoryview(data)[:size])


def loop_ms(blob):
    length = engine.pp_length(blob, len(blob))
    if not length:
        raise ValueError("Invalid show.")
    return length


def checked_reference(reference):
    """The landmark the room map's top edge faces, such as "Stage"; may be empty."""
    if not isinstance(reference, str) or len(reference) > 40 or not reference.isprintable():
        raise ValueError("Invalid room reference.")
    return reference


def preview_image(cues):
    """Validate and compile a timeline without requiring provisioned stands."""
    return image([{"id": 1, "active": True, "x": 0, "y": 0}], cues, 1, True)
