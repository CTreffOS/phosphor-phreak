"""In-memory stand transport. Release policy and show rendering stay shared."""

import hashlib
import struct
import threading
import time
from dataclasses import dataclass, replace

from fleet import Fleet, Node


@dataclass
class Stand:
    presence: Node
    online: bool = True
    staged: bytes = b""
    live: bytes = b""
    trial: bytes = b""
    started: float = 0
    blink_until: float = 0
    trial_until: float = 0


def assignment(blob, mac):
    for offset in range(14, 14 + 8 * blob[12], 8):
        if blob[offset : offset + 6].hex() == mac:
            return tuple(v / 255 for v in blob[offset + 6 : offset + 8])


class SimulatedFleet:
    rollout = Fleet.rollout
    key = bytes(32)

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.RLock()
        self.stands = {}
        for i in range(3):
            mac = f"0200000000{i + 1:02x}"
            self.stands[mac] = Stand(
                Node(
                    mac,
                    "",
                    "sim",
                    0,
                    0,
                    0,
                    False,
                    25,
                    "",
                    0,
                    False,
                    "",
                    "",
                    "-",
                    clock(),
                )
            )

    def close(self):
        pass

    def reachable(self, node):
        return self.stands[node.mac].online

    def snapshot(self):
        with self.lock:
            result = {}
            for mac, s in self.stands.items():
                if s.online:
                    s.presence = replace(s.presence, seen=self.clock())
                if s.trial and self.clock() < s.trial_until:
                    result[mac] = replace(s.presence, playing=False)
                else:
                    result[mac] = s.presence
            return result

    def wait(self, mac, predicate, timeout=8):
        with self.lock:
            s = self.stands[mac]
            if not s.online or not predicate(s.presence):
                raise ValueError(f"{mac}: no recent confirmation.")
            return s.presence

    def adopt(self, s, blob, start):
        s.live, s.started, s.trial = blob, start, b""
        rev = int.from_bytes(blob[4:12], "little")
        s.presence = replace(
            s.presence,
            live=rev,
            released=rev,
            playing=assignment(blob, s.presence.mac) is not None,
            fingerprint=hashlib.sha256(blob).hexdigest(),
        )

    def toggle(self, mac):
        with self.lock:
            s = self.stands[mac]
            s.online = not s.online
            if s.online:
                peers = [p for p in self.stands.values() if p.online and p.live]
                if peers:
                    newest = max(peers, key=lambda p: p.presence.released)
                    for peer in self.stands.values():
                        if (
                            peer.online
                            and peer.presence.released < newest.presence.released
                        ):
                            self.adopt(peer, newest.live, newest.started)
                level = max(
                    (p.presence for p in self.stands.values() if p.online),
                    key=lambda n: n.setting,
                )
                for p in self.stands.values():
                    if p.online:
                        p.presence = replace(
                            p.presence, level=level.level, setting=level.setting
                        )

    def command(self, mac, path, body=b"", timeout=12):
        with self.lock:
            self.wait(mac, lambda _: True)
            s = self.stands[mac]
            if path == "/stage":
                s.staged = body
                s.presence = replace(
                    s.presence, staged=int.from_bytes(body[4:12], "little")
                )
            elif path in ("/test", "/release"):
                if not s.staged or s.staged[4:12] != body:
                    raise ValueError("Show has not been staged.")
                if path == "/test":
                    s.trial = s.staged
                    s.trial_until = self.clock() + 120
                else:
                    start = next(
                        (p.started for p in self.stands.values() if p.live == s.staged),
                        self.clock(),
                    )
                    self.adopt(s, s.staged, start)
            elif path == "/resume":
                s.trial = b""
            elif path == "/identify":
                s.blink_until = self.clock() + 3
            elif path == "/level":
                version, level = struct.unpack("<QB", body)
                for p in self.stands.values():
                    if p.online:
                        p.presence = replace(p.presence, level=level, setting=version)
            else:
                raise ValueError("Unsupported simulated command.")

    def light(self, mac, renderer):
        with self.lock:
            s = self.stands[mac]
            now = self.clock()
            if not s.online:
                return (0.15, 0.19, 0.15)
            if s.blink_until > now:
                return (1, 1, 1) if int(now * 6) % 2 else (0.1, 0.1, 0.1)
            testing = s.trial and s.trial_until > now
            blob = s.trial if testing else s.live
            pos = assignment(blob, mac) if blob else None
            if not pos:
                return (0.28, 0.32, 0.26)
            start = s.trial_until - 120 if testing else s.started
            return renderer.rgb(blob, *pos, int((now - start) * 1000), s.presence.level)
