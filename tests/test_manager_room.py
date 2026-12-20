"""The draft API as the Room tab uses it."""

import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_manager_releases import OPERATOR, OperatorTest, place


class RoomGeometry(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "needs Node.js")
    def test_room_grid_and_drag_after_resize(self):
        subprocess.run(["node", Path(__file__).with_name("room_geometry.mjs")], check=True)


class RoomEdits(OperatorTest):
    def test_a_room_holds_up_to_255_places(self):
        places = [place(n, x=(n % 16) / 16, y=(n // 16) / 16) for n in range(1, 256)]
        self.assertEqual(self.put_draft(places).status_code, 200)

        too_many = places + [place(256)]

        self.assertEqual(self.put_draft(too_many).status_code, 400)
        self.assertEqual(len(self.draft()["places"]), 255)

    def test_an_excluded_place_keeps_its_name_and_stand(self):
        self.put_draft([place(1, stand=3, name="Hackspace", active=False)])

        self.assertEqual(
            self.draft()["places"], [place(1, stand=3, name="Hackspace", active=False)]
        )

    def put_reference(self, top_edge):
        draft = self.draft()
        return self.client.put(
            "/api/draft",
            json={"version": draft["version"], "places": draft["places"],
                  "cues": draft["cues"], "top_edge": top_edge},
            headers=OPERATOR,
        )

    def test_the_room_map_names_what_its_top_edge_faces(self):
        self.assertEqual(self.draft()["top_edge"], "")

        self.assertEqual(self.put_reference("Stage").status_code, 200)

        self.assertEqual(self.draft()["top_edge"], "Stage")

    def test_a_draft_sent_without_the_room_reference_keeps_it(self):
        self.put_reference("Main entrance")

        self.put_draft([place(1)])

        self.assertEqual(self.draft()["top_edge"], "Main entrance")

    def test_an_invalid_room_reference_is_refused(self):
        self.put_reference("Stage")
        for bad in ("x" * 41, "Stage\n", 3, None):
            with self.subTest(bad=bad):
                self.assertEqual(self.put_reference(bad).status_code, 400)
        self.assertEqual(self.draft()["top_edge"], "Stage")

    def test_the_room_reference_outlasts_a_release_and_a_reset(self):
        self.put_draft([place(1, stand=1)])
        self.put_reference("Stage")
        self.polled(1)
        self.assertEqual(self.approve().status_code, 200)

        self.client.post("/api/draft/reset", json={}, headers=OPERATOR)

        self.assertEqual(self.draft()["top_edge"], "Stage")


if __name__ == "__main__":
    unittest.main()
