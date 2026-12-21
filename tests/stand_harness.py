import ctypes as c
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PIXELS = 12

_lib = None
_build = None

Read = c.CFUNCTYPE(c.c_size_t, c.c_char_p, c.c_void_p, c.c_size_t)
Write = c.CFUNCTYPE(c.c_bool, c.c_char_p, c.c_void_p, c.c_size_t)
SaveLevel = c.CFUNCTYPE(c.c_bool, c.c_uint8)
SaveNumber = c.CFUNCTYPE(c.c_bool, c.c_uint16)
Commit = c.CFUNCTYPE(c.c_bool)


class Reply(c.Structure):
    _fields_ = [
        ("t1", c.c_int64), ("t4", c.c_int64),
        ("t2", c.c_double), ("t3", c.c_double), ("number", c.c_double),
        ("identify", c.c_double), ("level", c.c_double), ("start", c.c_double),
        ("test_id", c.c_double), ("test_ttl", c.c_double),
        ("image", c.c_char_p), ("size", c.c_size_t),
        ("boot", c.c_char_p), ("test_boot", c.c_char_p),
        ("test", c.c_char_p), ("test_size", c.c_size_t), ("new_connection", c.c_bool),
    ]


def library():
    global _lib, _build
    if _lib is None:
        _build = tempfile.TemporaryDirectory()
        path = Path(_build.name) / "stand.so"
        subprocess.run(
            [
                "cc", "-shared", "-fPIC", "-std=c11", "-Wall", "-Wextra", "-Werror",
                str(ROOT / "firmware/main/stand.c"),
                "-L" + str(ROOT / "firmware"), "-lphosphor",
                "-Wl,-rpath," + str(ROOT / "firmware"),
                "-o", str(path),
            ],
            check=True,
        )
        lib = c.CDLL(str(path))
        lib.stand_size.restype = c.c_size_t
        lib.stand_storage_size.restype = c.c_size_t
        lib.stand_restore.argtypes = [c.c_void_p, c.c_void_p, Read, c.c_int64]
        lib.stand_restore.restype = None
        lib.stand_prepare_reply.argtypes = [c.c_void_p, c.POINTER(Reply), SaveLevel]
        lib.stand_prepare_reply.restype = c.c_bool
        lib.stand_apply_reply.argtypes = [c.c_void_p, c.c_void_p, c.POINTER(Reply), c.c_int64]
        lib.stand_apply_reply.restype = None
        lib.stand_save_reply.argtypes = [c.c_void_p, Write, SaveNumber, Commit]
        lib.stand_save_reply.restype = c.c_bool
        lib.stand_init.argtypes = [c.c_void_p, c.c_char_p]
        lib.stand_release.argtypes = [c.c_void_p, c.c_char_p, c.c_size_t, c.c_int64, c.c_int64]
        lib.stand_release.restype = c.c_bool
        lib.stand_stop.argtypes = [c.c_void_p]
        lib.stand_device_test.argtypes = [c.c_void_p, c.c_char_p, c.c_char_p, c.c_uint32,
                                          c.c_char_p, c.c_size_t] + [c.c_int64] * 3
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
        lib.stand_addresses.argtypes = [c.c_void_p, c.c_bool, c.c_bool, c.c_int]
        lib.stand_poll_failed.argtypes = [c.c_void_p, c.c_bool]
        lib.stand_poll_answer.argtypes = [c.c_void_p, c.c_uint16, c.c_uint32, c.c_int64]
        lib.stand_poll_answer.restype = c.c_bool
        lib.stand_poll_body.argtypes = [c.c_void_p, c.c_int64, c.POINTER(PollStatus), c.c_char_p, c.c_size_t]
        lib.stand_poll_body.restype = c.c_size_t
        lib.stand_poll_wait.argtypes = [c.c_void_p, c.c_uint32]
        lib.stand_poll_wait.restype = c.c_int64
        lib.stand_identity.argtypes = [c.c_char_p, c.c_size_t, c.POINTER(c.c_uint16), c.c_char_p]
        lib.stand_identity.restype = c.c_bool
        lib.stand_wifi_size.restype = c.c_size_t
        lib.stand_wifi_init.argtypes = [c.c_void_p, c.c_bool, c.c_int64]
        lib.stand_wifi_scan_due.argtypes = [c.c_void_p, c.c_int64]
        lib.stand_wifi_scan_due.restype = c.c_bool
        lib.stand_wifi_scanned.argtypes = [c.c_void_p, c.c_bool, c.c_int64]
        lib.stand_wifi_scanned.restype = c.c_int
        lib.stand_wifi_address.argtypes = [c.c_void_p, c.c_bool, c.c_int64]
        lib.stand_wifi_check.argtypes = [c.c_void_p, c.c_int64]
        lib.stand_wifi_check.restype = c.c_int
        lib.stand_wifi_dropped.argtypes = [c.c_void_p, c.c_int64]
        lib.stand_wifi_dropped.restype = None
        lib.stand_wifi_connect_due.argtypes = [c.c_void_p, c.c_bool, c.c_bool, c.c_int64]
        lib.stand_wifi_connect_due.restype = c.c_bool
        lib.stand_hotspot.argtypes = [c.c_void_p]
        lib.stand_hotspot_channel.argtypes = [c.c_char_p, c.c_size_t]
        lib.stand_hotspot_channel.restype = c.c_uint8
        lib.stand_button.argtypes = [c.c_void_p, c.c_bool, c.c_int64]
        lib.stand_button.restype = c.c_bool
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
        ("network", c.c_int),
        ("ipv4", c.c_bool),
        ("ipv6_global", c.c_bool),
        ("dns", c.c_int),
    ]


class PollStatus(c.Structure):
    """StandPollStatus in stand.h: what the shell adds to a poll body."""

    _fields_ = [
        ("firmware", c.c_char_p),
        ("build", c.c_char_p),
        ("boot_id", c.c_char_p),
        ("counter", c.c_uint32),
        ("rssi", c.c_int8),
        ("bssid", c.c_uint8 * 6),
        ("channel", c.c_uint8),
        ("free_heap", c.c_uint32),
        ("ipv4_address", c.c_char * 16),
        ("ipv6_address", c.c_char * 40),
    ]

    @classmethod
    def of(cls, firmware, build, boot_id, counter, rssi, bssid, channel, free_heap,
           ipv4_address="", ipv6_address=""):
        return cls(firmware.encode(), build.encode(), boot_id.encode(), counter, rssi,
                   (c.c_uint8 * 6)(*bssid), channel, free_heap, ipv4_address.encode(),
                   ipv6_address.encode())


class Stand:
    """One stand logic core. Times are µs: local from the stand's timer, Manager as Unix time."""

    # StandNetwork in stand.h.
    NETWORK_NONE, NETWORK_40C3, NETWORK_TEST = range(3)
    # StandDns in stand.h.
    DNS_NONE, DNS_DHCP, DNS_RA, DNS_DHCPV6 = range(4)

    def __init__(self, mac):
        self.lib = library()
        self.state = c.create_string_buffer(self.lib.stand_size())
        self.lib.stand_init(self.state, bytes.fromhex(mac))

    def restore(self, records):
        def read(key, dest, capacity):
            data = records.get(key, b"")
            if len(data) > capacity:
                return 0
            c.memmove(dest, data, len(data))
            return len(data)

        self.storage = c.create_string_buffer(self.lib.stand_storage_size())
        self.lib.stand_restore(self.state, self.storage, Read(read), 0)

    def answer(self, reply, flash):
        if not self.lib.stand_prepare_reply(self.storage, reply, SaveLevel(flash.save_level)):
            return False
        self.lib.stand_apply_reply(self.state, self.storage, reply, reply.t4)
        flash.saved = self.lib.stand_save_reply(
            self.storage, Write(flash.write), SaveNumber(flash.save_number), Commit(flash.commit)
        )
        return True

    def release(self, pp01, start_time, local):
        return self.lib.stand_release(self.state, pp01, len(pp01), start_time, local)

    def stop(self):
        self.lib.stand_stop(self.state)

    def device_test(self, boot, offered_boot, number, pp01, ttl, t1, local):
        self.lib.stand_device_test(self.state, boot.encode(), offered_boot.encode(), number,
                                   pp01, len(pp01 or b""), ttl, t1, local)

    def time_sample(self, t1, t2, t3, t4, new_connection=False):
        self.lib.stand_time_sample(self.state, t1, t2, t3, t4, new_connection)

    def manager_time(self, local):
        return self.lib.stand_manager_time(self.state, local)

    def next_frame(self, local):
        return self.lib.stand_next_frame(self.state, local)

    def identify(self, local):
        self.lib.stand_identify(self.state, local)

    def hotspot(self):
        self.lib.stand_hotspot(self.state)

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

    def addresses(self, ipv4, ipv6_global, dns):
        self.lib.stand_addresses(self.state, ipv4, ipv6_global, dns)

    def poll_failed(self, refused):
        self.lib.stand_poll_failed(self.state, refused)

    def poll_answer(self, number, identify, local):
        """The Manager's answer: True if the stand number changed and is to be stored."""
        return self.lib.stand_poll_answer(self.state, number, identify, local)

    def poll_body(self, local, status, capacity=1024):
        """The poll body at local time `local` as bytes, or None if it doesn't fit."""
        out = c.create_string_buffer(capacity)
        n = self.lib.stand_poll_body(self.state, local, c.byref(status), out, capacity)
        return out.raw[:n] if n else None

    def poll_wait(self, random):
        """µs from the last poll's outcome to the next poll; `random` is the jitter."""
        return self.lib.stand_poll_wait(self.state, random)

    def poll_fields(self, local):
        f = PollFields()
        self.lib.stand_poll_fields(self.state, local, c.byref(f))
        return f


def identity(record):
    """The identity record's (stand number, key), or None if it isn't valid."""
    number, key = c.c_uint16(), c.create_string_buffer(32)
    if not library().stand_identity(record, len(record), c.byref(number), key):
        return None
    return number.value, key.raw


def usb_wifi(record, saved=None):
    decode = library().stand_usb_wifi
    decode.argtypes = [c.c_char_p, c.c_size_t, c.c_char_p, c.c_char_p, c.c_char_p]
    decode.restype = c.c_bool
    tag = c.create_string_buffer((saved or {}).get("tag", bytes(7)), 7)
    ssid, password = c.create_string_buffer(33), c.create_string_buffer(64)
    if decode(record, len(record), tag, ssid, password):
        if saved is not None:
            saved["tag"] = tag.raw
        return ssid.value, password.value


def hotspot_channel(heard):
    """The hotspot's channel, given the primary channels of the access points heard."""
    return library().stand_hotspot_channel(bytes(heard), len(heard))


class Wifi:
    """The network choice (StandWifi in stand.h). Times are local µs."""

    def __init__(self, has_test, local):
        self.lib = library()
        self.state = c.create_string_buffer(self.lib.stand_wifi_size())
        self.lib.stand_wifi_init(self.state, has_test, local)

    def scan_due(self, local):
        return self.lib.stand_wifi_scan_due(self.state, local)

    def scanned(self, sees_40c3, local):
        """A scan finished: the network to join now, or NETWORK_NONE to stay."""
        return self.lib.stand_wifi_scanned(self.state, sees_40c3, local)

    def address(self, addressed, local):
        self.lib.stand_wifi_address(self.state, addressed, local)

    def check(self, local):
        """The network to switch to now, or NETWORK_NONE to stay."""
        return self.lib.stand_wifi_check(self.state, local)

    def dropped(self, local):
        self.lib.stand_wifi_dropped(self.state, local)

    def connect_due(self, local, *, associated=False, scanning=False):
        return self.lib.stand_wifi_connect_due(self.state, associated, scanning, local)


class Button(c.Structure):
    """The BOOT button (StandButton in stand.h), all zero at boot."""

    _fields_ = [("pressed_at", c.c_int64), ("pressed", c.c_bool)]

    def read(self, pressed, local):
        """Whether the gesture that opens the hotspot just ended."""
        return library().stand_button(c.byref(self), pressed, local)
