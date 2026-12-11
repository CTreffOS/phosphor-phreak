import ctypes as c
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections import deque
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
            queue = deque()
            sent = 0
            hooks = []
            callback = c.CFUNCTYPE(None, c.c_void_p, c.c_size_t)

            def add():
                i = len(nodes)
                path = Path(tmp) / f"node{i}.so"
                shutil.copy(lib, path)
                dev = c.CDLL(str(path))
                dev.active_version.restype = c.c_uint64

                def transmit(p, n):
                    nonlocal sent
                    sent += 1
                    queue.append((i, c.string_at(p, n)))

                hook = callback(transmit)
                dev.init(i + 1, hook)
                hooks.append(hook)
                nodes.append(dev)

            def step(ms, groups):
                for _ in range(ms // 25):
                    for dev in nodes:
                        dev.advance(25)
                    for _ in range(min(8, len(queue))):
                        src, packet = queue.popleft()
                        for group in groups:
                            if src not in group:
                                continue
                            for i in group:
                                if i != src:
                                    nodes[i].deliver(packet)

            places = [
                {"id": i, "x": i / 255, "y": 0, "active": True, "device": f"{i:012x}"}
                for i in range(1, 256)
            ]
            old = image(places[:5], [DEFAULT] * 16, 1)
            new = image(places, [dict(DEFAULT, seconds=2)] * 32, 2)
            for _ in range(4):
                add()
            for n in nodes[1:]:
                n.publish(old, len(old))
            self.assertFalse(any(n.running() for n in nodes))
            step(8000, [[1, 2, 3]])
            self.assertFalse(nodes[0].running())
            nodes[0].publish(old, len(old))
            step(1975, [[1, 2, 3]])
            self.assertFalse(nodes[0].running())
            step(2025, [[1, 2, 3]])
            self.assertTrue(nodes[0].running())
            self.assertGreaterEqual(nodes[0].clock_ms(), 2000)
            group_clock = nodes[1].clock_ms()
            step(8000, [[0, 1, 2, 3]])
            self.assertTrue(all(n.running() for n in nodes))
            self.assertLess(abs(nodes[1].clock_ms() - group_clock - 8000), 90)
            self.assertLess(abs(nodes[0].clock_ms() - nodes[1].clock_ms()), 90)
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

            fleet_show = image(places[:40], [dict(DEFAULT, seconds=2)], 3)
            for n in nodes:
                n.publish(fleet_show, len(fleet_show))
            while len(nodes) < 39:
                add()
                nodes[-1].publish(fleet_show, len(fleet_show))
            step(90000, [range(39)])
            self.assertTrue(all(n.running() for n in nodes))
            add()
            before_join = sent
            step(30000, [range(40)])
            self.assertTrue(all(n.active_version() == 3 and n.running() for n in nodes))
            leader_phase = nodes[0].clock_ms()
            for n in nodes:
                delta = (n.clock_ms() - leader_phase + 1000) % 2000 - 1000
                self.assertLess(abs(delta), 90)
            self.assertLess(sent - before_join, 2400)
            before = [n.beacon_count() for n in nodes]
            step(5000, [range(40)])
            beacons = [n.beacon_count() for n in nodes]
            self.assertGreaterEqual(beacons[0] - before[0], 8)
            self.assertLess(sum(beacons) - sum(before), 200)
            update = image(places[:40], [DEFAULT], 4)
            follower = nodes[-1]
            count = follower.beacon_count()
            follower.publish(update, len(update))
            step(25, [range(40)])
            self.assertEqual(follower.beacon_count(), count + 1)
