import ctypes
from pathlib import Path


class Renderer:
    def __init__(self):
        lib = ctypes.CDLL(str(Path(__file__).resolve().parents[1] / "firmware" / "libphosphor.so"))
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
