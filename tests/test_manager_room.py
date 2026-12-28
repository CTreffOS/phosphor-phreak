"""The draft API as the Room tab uses it."""

import base64
import sys
import unittest
from io import BytesIO
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_manager_releases import OPERATOR, SECOND, OperatorTest, place


class RoomEdits(OperatorTest):
    def test_map_is_public_and_independent_of_the_draft(self):
        draft = self.draft()
        url = "/api/public/map"
        self.assertEqual(self.client.get(url).status_code, 204)
        data = BytesIO()
        Image.new("RGB", (20, 10)).save(data, "JPEG", comment=b"private metadata")
        body = {"image": base64.b64encode(data.getvalue()).decode()}
        self.assertEqual(self.client.post("/api/map", json=body).status_code, 403)
        self.assertEqual(self.client.post("/api/map", json=body, headers=OPERATOR).status_code, 200)
        response = self.client.get(url)
        self.assertEqual(response.headers["content-type"], "image/png")
        self.assertNotIn(b"private metadata", response.content)
        self.assertEqual(Image.open(BytesIO(response.content)).size, (20, 10))
        headers = {"If-None-Match": response.headers["etag"]}
        for invalid in [{}, {"image": "bad"}, {"image": "YWJj"}]:
            self.assertEqual(self.client.post("/api/map", json=invalid, headers=OPERATOR).status_code, 400)
        self.assertEqual(self.client.get(url, headers=headers).status_code, 304)
        self.assertEqual(self.client.post("/api/map", json={"image": None}, headers=OPERATOR).status_code, 200)
        self.assertEqual(self.client.get(url, headers=headers).status_code, 204)
        self.assertEqual(self.draft(), draft)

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

    def test_public_room_follows_the_landmark_without_a_new_release(self):
        self.put_draft([place(1, stand=1, x=0), place(2, stand=2, x=1)])
        self.polled(1)
        self.polled(2)
        self.assertEqual(self.approve().status_code, 200)
        self.now += 30 * SECOND
        self.polled(2, playing=1, stored_revision=1)
        self.put_reference("Stage")
        playing = self.client.get("/api/public/live").json()["playing"]
        self.assertEqual(playing["top_edge"], "Stage")
        self.assertEqual(playing["positions"], [[0, 128, False], [255, 128, True]])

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
