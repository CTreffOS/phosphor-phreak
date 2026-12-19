"""Load the stand logic core (firmware/main/stand.c) on the host with ctypes.

The core is compiled into a shared library that links the native engine, so
frames come from the same `engine.rs` the firmware uses.
"""

import ctypes as c
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PIXELS = 12

_lib = None
_build = None


def library():
    global _lib, _build
    if _lib is None:
        _build = tempfile.TemporaryDirectory()
        path = Path(_build.name) / "stand.so"
        subprocess.run(
            [
                "cc", "-shared", "-fPIC", "-std=c11", "-Wall", "-Wextra", "-Werror",
                str(ROOT / "firmware/main/stand.c"),
                "-L" + str(ROOT / "editor"), "-lphosphor",
                "-Wl,-rpath," + str(ROOT / "editor"),
                "-o", str(path),
            ],
            check=True,
        )
        lib = c.CDLL(str(path))
        lib.stand_size.restype = c.c_size_t
        lib.stand_init.argtypes = [c.c_void_p, c.c_char_p]
        lib.stand_release.argtypes = [c.c_void_p, c.c_char_p, c.c_size_t, c.c_int64, c.c_int64]
        lib.stand_release.restype = c.c_bool
        lib.stand_stop.argtypes = [c.c_void_p]
        lib.stand_time_sample.argtypes = [c.c_void_p] + [c.c_int64] * 4 + [c.c_bool]
        lib.stand_manager_time.argtypes = [c.c_void_p, c.c_int64]
        lib.stand_manager_time.restype = c.c_int64
        lib.stand_next_frame.argtypes = [c.c_void_p, c.c_int64]
        lib.stand_next_frame.restype = c.c_int64
        lib.stand_identify.argtypes = [c.c_void_p, c.c_int64]
        lib.stand_set_level.argtypes = [c.c_void_p, c.c_uint8]
        lib.stand_frame.argtypes = [c.c_void_p, c.c_int64, c.c_char_p]
        lib.stand_poll_fields.argtypes = [c.c_void_p, c.c_int64, c.POINTER(PollFields)]
        lib.stand_boot_identity.argtypes = [c.c_void_p, c.c_uint16, c.c_bool, c.c_uint16, c.c_int64]
        lib.stand_network.argtypes = [c.c_void_p, c.c_int]
        lib.stand_poll_failed.argtypes = [c.c_void_p, c.c_bool]
        lib.stand_poll_answer.argtypes = [c.c_void_p, c.c_uint16, c.c_uint32, c.c_int64]
        lib.stand_poll_answer.restype = c.c_bool
        _lib = lib
    return _lib


class PollFields(c.Structure):
    _fields_ = [
        ("playing", c.c_uint64),
        ("stored", c.c_uint64),
        ("clock_offset", c.c_int64),
        ("clock_rtt", c.c_int64),
        ("clock_ppb", c.c_int32),
        ("stand_number", c.c_uint16),
    ]


class Stand:
    """One stand logic core. Times are µs: local from the stand's timer, Manager as Unix time."""

    # StandNetwork in stand.h.
    NETWORK_NONE, NETWORK_40C3, NETWORK_TEST = range(3)

    def __init__(self, mac):
        self.lib = library()
        self.state = c.create_string_buffer(self.lib.stand_size())
        self.lib.stand_init(self.state, bytes.fromhex(mac))

    def release(self, pp01, start_time, local):
        return self.lib.stand_release(self.state, pp01, len(pp01), start_time, local)

    def stop(self):
        self.lib.stand_stop(self.state)

    def time_sample(self, t1, t2, t3, t4, new_connection=False):
        self.lib.stand_time_sample(self.state, t1, t2, t3, t4, new_connection)

    def manager_time(self, local):
        return self.lib.stand_manager_time(self.state, local)

    def next_frame(self, local):
        return self.lib.stand_next_frame(self.state, local)

    def identify(self, local):
        self.lib.stand_identify(self.state, local)

    def level(self, percent):
        self.lib.stand_set_level(self.state, percent)

    def frame(self, local):
        """The strip at local time `local`: 12 pixels of (g, r, b, w)."""
        out = c.create_string_buffer(PIXELS * 4)
        self.lib.stand_frame(self.state, local, out)
        raw = out.raw
        return [tuple(raw[i:i + 4]) for i in range(0, len(raw), 4)]

    def boot_identity(self, provisioned, has_key, stored, local):
        self.lib.stand_boot_identity(self.state, provisioned, has_key, stored, local)

    def network(self, network):
        self.lib.stand_network(self.state, network)

    def poll_failed(self, refused):
        self.lib.stand_poll_failed(self.state, refused)

    def poll_answer(self, number, identify, local):
        """The Manager's answer: True if the stand number changed and is to be stored."""
        return self.lib.stand_poll_answer(self.state, number, identify, local)

    def poll_fields(self, local):
        f = PollFields()
        self.lib.stand_poll_fields(self.state, local, c.byref(f))
        return f
