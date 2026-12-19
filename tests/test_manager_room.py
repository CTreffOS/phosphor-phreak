"""The draft API as the Room tab uses it."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_manager_releases import OperatorTest, place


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


if __name__ == "__main__":
    unittest.main()
