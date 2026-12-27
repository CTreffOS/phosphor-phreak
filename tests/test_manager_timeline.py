"""The preview images and the Live view the Timeline tab renders with the engine."""

import base64
import ctypes
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_manager_releases import OPERATOR, SECOND, OperatorTest, place

ENGINE = ctypes.CDLL(str(Path(__file__).resolve().parents[1] / "firmware" / "libphosphor.so"))
ENGINE.pp_length.argtypes = [ctypes.c_char_p, ctypes.c_size_t]
ENGINE.pp_length.restype = ctypes.c_uint32
ENGINE.pp_color.argtypes = [
    ctypes.c_char_p,
    ctypes.c_size_t,
    ctypes.c_uint8,
    ctypes.c_uint8,
    ctypes.c_uint32,
    ctypes.c_void_p,
]
ENGINE.pp_color.restype = None

SOLID = {
    "effect": "Solid",
    "seconds": 2.0,
    "direction": "Left to right",
    "width": 23,
    "base": "11223344",
    "accent": "00000000",
}


def color(pp01, x, y, ms):
    """The RGBW the engine renders from `pp01` at (x, y) in 0-255, `ms` into the loop."""
    out = (ctypes.c_uint8 * 4)()
    ENGINE.pp_color(pp01, len(pp01), x, y, ms, out)
    return bytes(out).hex()


def length(pp01):
    return ENGINE.pp_length(pp01, len(pp01))


class EngineInputs(unittest.TestCase):
    def test_missing_and_truncated_images_return_black(self):
        for data, size in [(None, 0), (None, 14), (b"PP01", 4), (bytes(14), 14)]:
            with self.subTest(data=data, size=size):
                out = (ctypes.c_uint8 * 4)(1, 2, 3, 4)
                self.assertEqual(ENGINE.pp_length(data, size), 0)
                ENGINE.pp_color(data, size, 0, 0, 0, out)
                self.assertEqual(bytes(out), bytes(4))


class Preview(OperatorTest):
    def preview(self, places, cues, headers=OPERATOR):
        return self.client.post(
            "/api/preview", json={"places": places, "cues": cues}, headers=headers
        )

    def test_the_preview_is_the_draft_the_page_holds_rendered_by_the_engine(self):
        second = {**SOLID, "seconds": 3.0, "base": "aabbccdd"}

        response = self.preview([place(1, x=0.25), place(2, x=0.75)], [SOLID, second])

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], "application/octet-stream")
        pp01 = response.content
        self.assertEqual(length(pp01), 5000)
        self.assertEqual(color(pp01, 64, 128, 1000), "11223344")
        # The second cue, white byte included, just before the loop ends.
        self.assertEqual(color(pp01, 64, 128, 4999), "aabbccdd")

    def test_a_room_with_no_included_place_still_previews_its_cues(self):
        for places in ([], [place(1, active=False)]):
            response = self.preview(places, [SOLID])

            self.assertEqual(response.status_code, 200)
            self.assertEqual(color(response.content, 0, 0, 0), "11223344")

    def test_previewing_leaves_the_stored_draft_alone(self):
        before = self.draft()

        self.preview([place(1)], [SOLID])

        self.assertEqual(self.draft(), before)

    def test_a_preview_without_the_operator_header_is_refused(self):
        response = self.preview([place(1)], [SOLID], headers={})

        self.assertEqual(response.status_code, 403)

    def test_a_cue_the_engine_cannot_play_is_refused(self):
        response = self.preview([place(1)], [{**SOLID, "seconds": 0}])

        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.json())


class Live(OperatorTest):
    """Stand 1 at place 1; the Live view shows what the room plays at Manager time."""

    def setUp(self):
        super().setUp()
        self.polled(1)

    def live(self):
        return self.client.get("/api/live").json()

    def release(self, base, x=0.25):
        self.put_draft([place(1, stand=1, name="Hackspace", x=x)], [{**SOLID, "base": base}])
        self.assertEqual(self.approve().status_code, 200)

    def test_before_any_release_nothing_plays(self):
        self.assertEqual(self.live(), {"now": self.now, "playing": None, "next": None})

    def test_public_view_only_shares_playing_colors_and_active_positions(self):
        mac = "a0b1c2d3e4f5"
        self.polled(2, mac)
        self.put_draft([place(1, stand=2, name="Private"), place(2, active=False)],
                       [{**SOLID, "base": "11223344"}])
        self.assertEqual(self.approve().status_code, 200)
        waiting = self.client.get("/api/public/live").json()
        self.assertNotEqual(base64.b64decode(waiting.pop("preview")), base64.b64decode(self.live()["next"]["pp01"]))
        self.assertEqual(waiting, {"now": self.now, "playing": None, "next_start": self.now + 30 * SECOND})
        self.now += 30 * SECOND
        self.release("aabbccdd")
        feed = self.client.get("/api/public/live").json()
        image = base64.b64decode(feed["playing"].pop("pp01"))
        self.assertNotIn(bytes.fromhex(mac), image)
        self.assertEqual(color(image, 128, 128, 0), "11223344")
        self.assertEqual(feed, {"now": self.now, "next_start": self.live()["next"]["start_time"], "playing": {
            "revision": 1, "start_time": self.now, "top_edge": "",
            "positions": [[128, 128, False]], "confirmed": 0,
        }})

    def test_only_recent_reports_from_assigned_stands_confirm_public_playback(self):
        self.release("11223344")
        self.now += 30 * SECOND
        self.polled(2, playing=1, stored_revision=1)
        self.assertEqual(self.client.get("/api/public/live").json()["playing"]["confirmed"], 0)
        self.polled(1, playing=1, stored_revision=1)
        playing = self.client.get("/api/public/live").json()["playing"]
        self.assertEqual(playing["confirmed"], 1)
        self.assertIs(playing["positions"][0][2], True)
        self.now += 31 * SECOND
        playing = self.client.get("/api/public/live").json()["playing"]
        self.assertEqual(playing["confirmed"], 0)
        self.assertIs(playing["positions"][0][2], False)

    def test_an_approved_release_is_next_until_its_start_time_then_plays(self):
        approved = self.now
        self.release("11223344")

        live = self.live()
        self.assertIsNone(live["playing"])
        self.assertEqual(live["next"]["revision"], 1)
        self.assertEqual(live["next"]["start_time"], approved + 30 * SECOND)

        self.now = approved + 30 * SECOND
        live = self.live()

        self.assertEqual(live["now"], self.now)
        self.assertIsNone(live["next"])
        playing = live["playing"]
        self.assertEqual(playing["revision"], 1)
        self.assertEqual(color(base64.b64decode(playing["pp01"]), 64, 128, 0), "11223344")
        self.assertEqual(
            [(p["number"], p["x"], p["name"], p["active"]) for p in playing["places"]],
            [(1, 0.25, "Hackspace", True)],
        )

    def test_a_pending_release_is_next_while_the_last_one_plays(self):
        approved = self.now
        self.release("11223344")
        self.now = approved + 31 * SECOND
        self.release("aabbccdd", x=0.75)

        live = self.live()

        self.assertEqual(live["playing"]["revision"], 1)
        self.assertEqual(live["next"]["revision"], 2)
        self.assertEqual(live["next"]["places"][0]["x"], 0.75)
        self.assertEqual(
            color(base64.b64decode(live["next"]["pp01"]), 191, 128, 0), "aabbccdd"
        )


if __name__ == "__main__":
    unittest.main()
