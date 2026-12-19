import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_manager import Stand, stand_key
from test_manager_releases import OPERATOR, OperatorTest, place


class Provision(OperatorTest):
    def provision(self, mac, **fields):
        return self.client.post(
            "/api/provision", json={"mac": mac, **fields}, headers=OPERATOR
        )

    def test_a_new_stand_gets_the_lowest_free_number_and_its_own_key(self):
        self.polled(1)
        self.polled(3)

        response = self.provision("a0b1c2d3e4f5")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(), {"number": 2, "key": stand_key("a0b1c2d3e4f5").hex()}
        )

    def test_a_new_stand_is_listed_as_never_seen(self):
        self.provision("a0b1c2d3e4f5")
        self.put_draft([place(1, stand=1)])

        self.assertEqual(self.review()["places"][0]["state"], "not seen")
        self.assertIsNone(self.stored("a0b1c2d3e4f5")["last_seen"])

    def test_a_known_stand_keeps_its_number(self):
        self.polled(5, mac="a0b1c2d3e4f5")

        self.assertEqual(self.provision("a0b1c2d3e4f5").json()["number"], 5)

    def test_a_requested_free_number_is_given(self):
        self.polled(5, mac="a0b1c2d3e4f5")

        self.assertEqual(self.provision("a0b1c2d3e4f5", number=9).json()["number"], 9)
        self.assertEqual(self.provision("a0b1c2d3e4f6", number=5).json()["number"], 5)

    def test_a_requested_number_another_stand_holds_is_refused(self):
        self.polled(5, mac="a0b1c2d3e4f5")

        response = self.provision("a0b1c2d3e4f6", number=5)

        self.assertEqual(response.status_code, 409)
        self.assertNotIn("key", response.json())
        self.assertEqual(self.stored("a0b1c2d3e4f5")["number"], 5)
        self.assertIsNone(self.stored("a0b1c2d3e4f6"))

    def test_replace_moves_the_number_and_renumbers_the_old_stand_when_it_polls(self):
        self.polled(1)
        old = self.polled(5, mac="a0b1c2d3e4f5")

        response = self.provision("a0b1c2d3e4f6", number=5, replace=True)

        self.assertEqual(response.json()["number"], 5)
        self.assertEqual(old.poll().json()["stand_number"], 2)
        self.assertTrue(self.stored("a0b1c2d3e4f5")["renumbered"])

    def test_reprovisioning_clears_the_renumbered_flag(self):
        self.polled(1)
        moved = Stand(self.client, "a0b1c2d3e4f5", number=1)
        moved.poll()
        self.assertTrue(self.stored("a0b1c2d3e4f5")["renumbered"])

        self.assertEqual(self.provision("a0b1c2d3e4f5").json()["number"], 2)
        self.assertFalse(self.stored("a0b1c2d3e4f5")["renumbered"])

    def test_numbers_end_at_63(self):
        for number in range(1, 64):
            self.provision(f"{number:012x}")

        self.assertEqual(self.provision("a0b1c2d3e4f5").status_code, 409)
        self.assertEqual(self.provision("a0b1c2d3e4f5", number=64).status_code, 400)

    def test_an_invalid_request_is_refused(self):
        for fields in (
            {"mac": "A0:B1:C2:D3:E4:F5"},
            {"mac": "a0b1c2d3e4f5", "number": 0},
            {"mac": "a0b1c2d3e4f5", "number": "5"},
            {"mac": "a0b1c2d3e4f5", "replace": "yes"},
        ):
            with self.subTest(fields=fields):
                response = self.client.post("/api/provision", json=fields, headers=OPERATOR)
                self.assertEqual(response.status_code, 400)

    def test_provisioning_is_an_operator_change(self):
        response = self.client.post("/api/provision", json={"mac": "a0b1c2d3e4f5"})

        self.assertEqual(response.status_code, 403)


if __name__ == "__main__":
    unittest.main()
