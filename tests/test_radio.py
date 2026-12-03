import ctypes as c
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "editor"))
from show import DEFAULT, image


class Radio(unittest.TestCase):
    def test_clock_holdover_group_merge_and_recovery_without_editor(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp) / "node.so"
            subprocess.run(
                [
                    "cc",
                    "-shared",
                    "-fPIC",
                    str(ROOT / "tests/radio_sim.c"),
                    "-L" + str(ROOT / "editor"),
                    "-lphosphor",
                    "-lcrypto",
                    "-Wl,-rpath," + str(ROOT / "editor"),
                    "-o",
                    lib,
                ],
                check=True,
            )
            nodes = []
            queue = []
            hooks = []
            callback = c.CFUNCTYPE(None, c.c_void_p, c.c_size_t)

            def add():
                i = len(nodes)
                path = Path(tmp) / f"node{i}.so"
                shutil.copy(lib, path)
                dev = c.CDLL(str(path))
                dev.active_version.restype = c.c_uint64
                hook = callback(lambda p, n: queue.append((i, c.string_at(p, n))))
                dev.init(i + 1, hook)
                hooks.append(hook)
                nodes.append(dev)

            def step(ms, groups):
                for _ in range(ms // 25):
                    for dev in nodes:
                        dev.advance(25)
                    while queue:
                        src, packet = queue.pop(0)
                        for group in groups:
                            if src not in group:
                                continue
                            for i in group:
                                if i != src:
                                    nodes[i].deliver(packet)

            places = [
                {"id": i, "x": i / 5, "y": 0, "active": True, "device": f"{i:012x}"}
                for i in range(1, 6)
            ]
            old = image(places, [DEFAULT] * 16, 1)
            new = image(places, [dict(DEFAULT, seconds=4)] * 16, 2)
            for _ in range(4):
                add()
            for n in nodes:
                n.publish(old, len(old))
            self.assertFalse(any(n.running() for n in nodes))
            step(5000, [[0, 1, 2, 3]])
            self.assertTrue(all(n.running() for n in nodes))
            clock = nodes[2].clock_ms()
            step(30000, [[0, 1], [2], [3]])
            self.assertEqual(nodes[2].clock_ms() - clock, 30000)
            # A newly released group and a stale group meet after a partition.
            nodes[0].publish(new, len(new))
            step(100000, [[0, 1], [2, 3]])
            self.assertEqual([n.active_version() for n in nodes], [2, 2, 1, 1])
            add()  # Never provisioned with a show, only the fleet key.
            step(12000, [[0, 1, 2, 3, 4]])
            self.assertTrue(all(n.active_version() == 2 and n.running() for n in nodes))
            clocks = [n.clock_ms() for n in nodes]
            self.assertLess(max(clocks) - min(clocks), 90)
