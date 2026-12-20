from .show import DEFAULT, DIRECTIONS


def fade(seconds, start, end):
    return dict(DEFAULT, effect="Fade", seconds=seconds, base=start, accent=end)


def hold(seconds, color):
    return dict(DEFAULT, effect="Solid", seconds=seconds, base=color, accent=color)


def pulse(seconds, base, accent, direction, width):
    return dict(DEFAULT, seconds=seconds, base=base, accent=accent,
                direction=DIRECTIONS[direction], width=width)


PRESETS = {
    "Phosphor parade": [
        pulse(2, "071c0500", "86ff3400", 0, 32),
        pulse(2, "071c0500", "ef6bff00", 1, 32),
        fade(2, "071c0500", "6e197f00"),
        pulse(3, "6e197f00", "000000ff", 2, 45),
        fade(3, "6e197f00", "071c0500"),
    ],
    "Aurora": [
        fade(6, "09146000", "00db9100"),
        fade(5, "00db9100", "007ac900"),
        fade(7, "007ac900", "a71bef00"),
        fade(6, "a71bef00", "09146000"),
    ],
    "Ping pong": [
        pulse(1.5, "04021b00", "00eaff00", 0, 22),
        pulse(1.5, "04021b00", "ff387300", 1, 22),
    ],
    "Golden hour": [
        fade(5, "39052f00", "ff410000"),
        fade(5, "ff410000", "ad410086"),
        hold(3, "ad410086"),
        fade(7, "ad410086", "39052f00"),
    ],
    "Four winds": [
        pulse(3, "00132000", color, direction, 48)
        for color, direction in (("25ffb000", 0), ("43aaff00", 2),
                                 ("ae4cff00", 1), ("ff765000", 3))
    ],
    "Embers": [
        pulse(4, "46070000", "ff600018", 3, 60),
        pulse(2, "46070000", "ee290000", 3, 24),
        pulse(4, "46070000", "ff9b0030", 3, 42),
    ],
    "Moonrise": [
        fade(8, "01051800", "224fb02a"),
        pulse(8, "224fb02a", "609bff80", 3, 75),
        fade(8, "224fb02a", "01051800"),
    ],
    "Warm breath": [
        fade(4, "00000012", "000000de"),
        fade(6, "000000de", "00000012"),
    ],
    "RGBW check": [
        hold(2, color) for color in ("ff000000", "00ff0000", "0000ff00", "000000ff")
    ],
}
