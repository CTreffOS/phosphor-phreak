import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "editor"))
from releases import Releases
from show import DEFAULT, Renderer
from simulation import SimulatedFleet


class Rehearsal(unittest.TestCase):
    def test_reposition_then_rejoin_without_reissuing_release(self):
        now = [10.0]
        fleet = SimulatedFleet(lambda: now[0])
        a, b, c = fleet.stands
        nodes = [
            {"id": i + 1, "x": x, "y": 0, "active": True, "device": m}
            for i, (m, x) in enumerate(zip((a, b, c), (0, 0.5, 1)))
        ]
        project = {"nodes": nodes, "cues": [DEFAULT.copy()]}
        with tempfile.TemporaryDirectory() as tmp:
            releases = Releases(fleet, Path(tmp))
            releases.publish(project, False, lambda _: None)
            engine = Renderer()
            now[0] += 3
            self.assertNotEqual(fleet.light(b, engine), fleet.light(c, engine))
            old = fleet.light(b, engine)
            fleet.toggle(c)
            nodes[2]["x"], nodes[1]["x"] = nodes[1]["x"], nodes[2]["x"]
            with self.assertRaisesRegex(ValueError, "Not recently seen"):
                releases.publish(project, False, lambda _: None)
            releases.publish(project, True, lambda _: None)
            now[0] += 3
            fleet.toggle(c)
            self.assertEqual(fleet.light(c, engine), old)
            self.assertEqual(
                [
                    r[2]
                    for r in releases.readiness(
                        nodes, project["cues"], fleet.snapshot(), now[0]
                    )
                ],
                ["Ready"] * 3,
            )
