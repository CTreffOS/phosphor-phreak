import sys
import tempfile
import unittest
from dataclasses import replace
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
            rev, known, rows, playing = releases.playback(fleet.snapshot(), now[0])
            self.assertEqual(playing, 2)
            self.assertEqual([r[2] for r in rows[:2]], ["Playing", "Playing"])
            self.assertIn("Last seen", rows[2][2])
            self.assertNotEqual(known["project"]["nodes"], nodes)
            with tempfile.TemporaryDirectory() as fresh:
                snapshot = fleet.snapshot()
                fresh_laptop = Releases(fleet, Path(fresh))
                snapshot[a] = replace(snapshot[a], live=rev - 1, released=rev - 1)
                _, known, rows, playing = fresh_laptop.playback(snapshot, now[0])
                self.assertIsNone(known)
                self.assertEqual(playing, 2)
                snapshot[a] = replace(snapshot[a], live=rev + 1, released=rev, playing=False)
                self.assertEqual(releases.playback(snapshot, now[0])[0], rev)
            with self.assertRaisesRegex(ValueError, "Not recently seen"):
                releases.publish(project, False, lambda _: None)
            with self.assertRaisesRegex(ValueError, "Reachable stands changed"):
                releases.publish(project, True, lambda _: None, approved={a, c})
            releases.publish(project, True, lambda _: None, approved={a, b})
            now[0] += 3
            fleet.toggle(c)
            self.assertEqual(fleet.light(c, engine), old)
            self.assertEqual(
                [r[2] for r in releases.playback(fleet.snapshot(), now[0])[2]],
                ["Playing"] * 3,
            )
            previous = releases.previous()
            releases.publish(previous, True, lambda _: None, approved={a, b, c})
            self.assertNotEqual(previous["nodes"], nodes)

    def test_change_during_staging_and_lost_activation_reply(self):
        fleet = SimulatedFleet()
        a, b, c = fleet.stands
        project = {"nodes": [{"id": i, "device": mac, "active": True, "x": 0, "y": 0}
                             for i, mac in enumerate(fleet.stands, 1)], "cues": [DEFAULT]}
        fleet.toggle(c)
        with tempfile.TemporaryDirectory() as tmp:
            releases = Releases(fleet, Path(tmp))
            def rejoin(message):
                if message.startswith("Staging 2"):
                    fleet.toggle(c)
            with self.assertRaisesRegex(ValueError, "Reachable stands changed"):
                releases.publish(project, True, rejoin, approved={a, b})
            self.assertFalse(any(n.released for n in fleet.snapshot().values()))
            self.assertEqual(releases.last_delivery["delivery"],
                             {a: "Staged only", b: "Staged only", c: "Not contacted"})
            fleet.toggle(c)
            command = fleet.command
            def lose_reply(mac, path, body=b""):
                if mac == b and path == "/release":
                    raise TimeoutError()
                command(mac, path, body)
            fleet.command = lose_reply
            releases.publish(project, True, lambda _: None, approved={a, b})
            self.assertEqual(releases.entries[-1]["delivery"], {
                a: "Release confirmed", b: "Activation unconfirmed", c: "Not contacted",
            })
            first = releases.entries[-1]["project"]
            project["nodes"][0]["x"] = 1
            def lost_after_accept(mac, path, body=b""):
                command(mac, path, body)
                if path == "/release":
                    raise TimeoutError()
            fleet.command = lost_after_accept
            releases.publish(project, True, lambda _: None, approved={a, b})
            restarted = Releases(fleet, Path(tmp))
            self.assertFalse(restarted.can_restore)
            fleet.toggle(c)
            peer_report = {c: fleet.snapshot()[c]}
            _, known, rows, playing = restarted.playback(peer_report, fleet.clock())
            self.assertEqual((len(rows), playing), (3, 1))
            self.assertEqual(known["delivery"][c], "Not contacted")
            self.assertTrue(restarted.can_restore)
            fleet.toggle(c)
            self.assertEqual(restarted.playback(fleet.snapshot(), fleet.clock())[3], 2)
            self.assertEqual(restarted.previous(), first)
            self.assertEqual(restarted.last_delivery["delivery"][a], "Confirmed by later report")

            def quit_during_activation(mac, path, body=b""):
                command(mac, path, body)
                if path == "/release":
                    raise SystemExit()
            fleet.command = quit_during_activation
            with self.assertRaises(SystemExit):
                restarted.publish(first, True, lambda _: None, approved={a, b})
            recovered = Releases(fleet, Path(tmp))
            self.assertGreaterEqual(recovered.playback(fleet.snapshot(), fleet.clock())[3], 1)
            self.assertEqual(recovered.previous(), project)
