import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_manager import ROOT, ManagerTest, Stand, stand_key
from test_manager_releases import OPERATOR, SECOND, OperatorTest, place

STATIC = ROOT / "manager" / "static"


class StandList(OperatorTest):
    def listed(self):
        response = self.client.get("/api/stands")
        self.assertEqual(response.status_code, 200)
        # Manager time, so the page can tell how long ago a stand was seen.
        self.assertEqual(response.json()["now"], self.now)
        return response.json()["stands"]

    def test_a_polling_stand_is_listed_with_what_it_reported(self):
        self.polled(
            3,
            mac="a0b1c2d3e4f5",
            firmware="0.5.0",
            build="9f3add0",
            network="40C3",
            ipv4=False,
            ipv6_global=True,
            rssi=-61,
            free_heap=81234,
            clock={"offset": 1200, "ppm": 3.5, "rtt": 40000},
        )

        (stand,) = self.listed()
        self.assertEqual(stand["number"], 3)
        self.assertFalse(stand["renumbered"])
        self.assertEqual(stand["mac"], "a0b1c2d3e4f5")
        self.assertEqual(stand["name"], "Scarlet Comet")
        self.assertEqual(stand["boot_id"], "boot-1")
        self.assertEqual(stand["last_seen"], self.now)
        self.assertEqual(stand["state"], "seen")
        self.assertEqual(stand["firmware"], "0.5.0")
        self.assertEqual(stand["build"], "9f3add0")
        self.assertEqual(stand["network"], "40C3")
        self.assertFalse(stand["ipv4"])
        self.assertTrue(stand["ipv6_global"])
        self.assertEqual(stand["rssi"], -61)
        self.assertEqual(stand["free_heap"], 81234)
        self.assertEqual(stand["clock"], {"offset": 1200, "ppm": 3.5, "rtt": 40000})

    def test_each_stand_lists_its_setup_hotspot_and_password(self):
        self.client.post(
            "/api/provision", json={"mac": "a0b1c2d3e4f5"}, headers=OPERATOR
        )

        (stand,) = self.listed()
        # The password is the first 8 bytes of HMAC-SHA256(stand key,
        # "hotspot") in hex, as the firmware derives it (wifi_setup.c).
        self.assertEqual(
            stand["hotspot"],
            {"ssid": "Phosphor-Scarlet-Comet-D3E4F5", "password": "7de60137cd057a8d"},
        )

    def test_a_stand_silent_for_30_s_stays_listed_as_not_seen(self):
        self.polled(3)
        self.now += 30 * SECOND
        self.assertEqual(self.listed()[0]["state"], "seen")

        self.now += 1

        (stand,) = self.listed()
        self.assertEqual(stand["state"], "not seen")
        self.assertEqual(stand["number"], 3)

    def test_a_provisioned_stand_that_never_polled_is_not_seen(self):
        self.client.post(
            "/api/provision", json={"mac": "a0b1c2d3e4f5"}, headers=OPERATOR
        )

        (stand,) = self.listed()
        self.assertEqual(stand["number"], 1)
        self.assertEqual(stand["state"], "not seen")
        self.assertIsNone(stand["last_seen"])
        # It hasn't told what it plays.
        self.assertIsNone(stand["plays"])

    def test_a_known_stand_whose_polls_are_refused_is_listed_as_refused(self):
        stand = self.polled(3)
        self.now += 31 * SECOND
        stand.send(stand.body(), key=stand_key("ffffffffffff"))

        self.assertEqual(self.listed()[0]["state"], "refused")

        self.now += 5 * SECOND
        stand.poll()
        self.assertEqual(self.listed()[0]["state"], "seen")

    def test_a_replayed_poll_marks_a_silent_stand_refused(self):
        stand = self.polled(3)
        raw = stand.body()
        stand.send(raw)
        self.now += 31 * SECOND
        stand.send(raw)

        self.assertEqual(self.listed()[0]["state"], "refused")

    def test_refused_junk_doesnt_flag_a_stand_that_is_seen(self):
        # Anyone can post to /stand/ with a known MAC; a stand that polls stays fine.
        stand = self.polled(3)
        self.now += 5 * SECOND
        stand.send(stand.body(), key=stand_key("ffffffffffff"))

        self.assertEqual(self.listed()[0]["state"], "seen")

    def test_a_stand_refused_long_ago_and_silent_since_is_not_seen(self):
        stand = self.polled(3)
        self.now += 31 * SECOND
        stand.send(stand.body(), key=stand_key("ffffffffffff"))
        self.now += 31 * SECOND

        self.assertEqual(self.listed()[0]["state"], "not seen")

    def test_a_refused_poll_from_an_unknown_mac_is_not_listed(self):
        stand = Stand(self.client, "a0b1c2d3e4f5")
        stand.send(stand.body(), key=stand_key("ffffffffffff"))

        self.assertEqual(self.listed(), [])

    def test_problem_stands_come_first_then_by_stand_number(self):
        self.polled(5, mac="000000000005")
        refused = self.polled(6, mac="000000000006")
        self.now += 31 * SECOND
        for number in (1, 2, 4):
            self.polled(number, mac=f"{number:012x}")
        # This stand reports number 2, which is taken: it becomes stand 3, renumbered.
        Stand(self.client, "000000000007", number=2).poll()
        refused.send(refused.body(), key=stand_key("ffffffffffff"))

        listed = [
            (s["number"], s["state"], s["renumbered"], s["problem"]) for s in self.listed()
        ]

        self.assertEqual(
            listed,
            [
                (3, "seen", True, True),
                (5, "not seen", False, True),
                (6, "refused", False, True),
                (1, "seen", False, False),
                (2, "seen", False, False),
                (4, "seen", False, False),
            ],
        )

    def test_assignments_in_the_draft_give_no_place(self):
        # Only an approved release changes the room (story 29).
        self.polled(3)
        self.put_draft([place(1, stand=3, name="Hackspace")])

        self.assertIsNone(self.listed()[0]["place"])

    def test_a_stand_shows_its_place_in_the_release_it_plays(self):
        self.polled(3)
        self.polled(4)
        self.put_draft([place(1, stand=3, name="Hackspace"), place(2, stand=4)])
        first = self.approve().json()["revision"]
        self.now += 30 * SECOND
        # A newer release, not started yet, swaps the two stands.
        self.put_draft([place(1, stand=4, name="Hackspace"), place(2, stand=3)])
        self.approve()
        self.polled(3, stored_revision=first + 1, playing=first)
        self.polled(4, stored_revision=first, playing=first)

        listed = {s["number"]: s["place"] for s in self.listed()}

        self.assertEqual(
            listed,
            {3: {"number": 1, "name": "Hackspace"}, 4: {"number": 2, "name": ""}},
        )

    def test_a_stand_waiting_for_start_shows_its_place_in_that_release(self):
        self.polled(3)
        self.put_draft([place(1, stand=3, name="Hackspace")])
        revision = self.approve().json()["revision"]
        self.polled(3, stored_revision=revision, playing=None)

        self.assertEqual(self.listed()[0]["place"], {"number": 1, "name": "Hackspace"})

    def test_a_stand_playing_a_release_shows_its_revision(self):
        self.polled(3, stored_revision=8, playing=7)

        self.assertEqual(self.listed()[0]["plays"], {"release": 7})

    def test_a_stand_without_a_release_shows_the_offline_animation(self):
        self.polled(3, stored_revision=None, playing=None)

        self.assertEqual(self.listed()[0]["plays"], "offline animation")

    def test_a_stand_holding_a_release_before_its_start_time_is_waiting(self):
        self.polled(3)
        self.put_draft([place(1, stand=3)])
        revision = self.approve().json()["revision"]
        self.now += 10 * SECOND
        self.polled(3, stored_revision=revision, playing=None)

        self.assertEqual(self.listed()[0]["plays"], "waiting for start")

        # The list tells what the stand reported: it was waiting then.
        self.now += 20 * SECOND
        self.assertEqual(self.listed()[0]["plays"], "waiting for start")
        self.polled(3, stored_revision=revision, playing=None)
        self.assertEqual(self.listed()[0]["plays"], "offline animation")

    def test_a_stand_without_a_place_in_the_coming_release_isnt_waiting(self):
        self.polled(3)
        self.polled(4)
        self.put_draft([place(1, stand=3)])
        revision = self.approve().json()["revision"]
        self.polled(4, stored_revision=revision, playing=None)

        stand = {s["number"]: s for s in self.listed()}[4]
        self.assertEqual(stand["plays"], "offline animation")
        self.assertIsNone(stand["place"])

    def test_a_stand_stays_listed_after_a_manager_restart(self):
        self.polled(3, firmware="0.5.0", rssi=-61)
        self.client = self.start()

        (stand,) = self.listed()
        self.assertEqual(stand["number"], 3)
        self.assertEqual(stand["firmware"], "0.5.0")
        self.assertIsNone(stand["rssi"])


class Identify(OperatorTest):
    def identify(self, mac, headers=OPERATOR):
        return self.client.post(f"/api/stands/{mac}/identify", json={}, headers=headers)

    def test_identify_raises_the_counter_the_stand_gets_on_its_next_poll(self):
        stand = self.polled(3, mac="a0b1c2d3e4f5")
        self.assertEqual(stand.poll().json()["identify"], 0)

        response = self.identify("a0b1c2d3e4f5")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"identify": 1})
        self.assertEqual(stand.poll().json()["identify"], 1)
        self.identify("a0b1c2d3e4f5")
        self.assertEqual(stand.poll().json()["identify"], 2)

    def test_identify_raises_only_that_stands_counter(self):
        self.polled(3, mac="a0b1c2d3e4f5")
        other = self.polled(4, mac="b0b1c2d3e4f5")

        self.identify("a0b1c2d3e4f5")

        self.assertEqual(other.poll().json()["identify"], 0)

    def test_identify_for_an_unknown_stand_is_not_found(self):
        self.assertEqual(self.identify("a0b1c2d3e4f5").status_code, 404)

    def test_identify_without_the_manager_header_is_rejected(self):
        stand = self.polled(3, mac="a0b1c2d3e4f5")

        response = self.identify("a0b1c2d3e4f5", headers={})

        self.assertEqual(response.status_code, 403)
        self.assertEqual(stand.poll().json()["identify"], 0)

    def test_identify_without_json_is_rejected(self):
        stand = self.polled(3, mac="a0b1c2d3e4f5")

        response = self.client.post(
            "/api/stands/a0b1c2d3e4f5/identify", content=b"", headers=OPERATOR
        )

        self.assertEqual(response.status_code, 415)
        self.assertEqual(stand.poll().json()["identify"], 0)


class WebShell(ManagerTest):
    @unittest.skipUnless((STATIC / "ui/index.html").exists(), "build manager/frontend first")
    def test_the_page_serves_the_production_entry_point(self):
        response = self.client.get("/admin")

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers["content-type"].startswith("text/html"))
        self.assertIn('id="root"', response.text)
        self.assertRegex(response.text, r'src="/static/ui/assets/[^"]+\.js"')
        self.assertRegex(response.text, r'href="/static/ui/assets/[^"]+\.css"')
        self.assertEqual(response.headers["cache-control"], "no-cache")

    @unittest.skipUnless((STATIC / "ui/index.html").exists(), "build manager/frontend first")
    def test_every_file_the_page_links_is_served(self):
        for route, title in [("/", "Phosphor Phreak Live"), ("/admin", "Phosphor Phreak Manager")]:
            page = self.client.get(route).text
            self.assertIn(f"<title>{title}</title>", page)
            linked = re.findall(r'(?:href|src)="(/[^"]*)"', page)
            self.assertTrue(linked)
            for path in linked:
                with self.subTest(route=route, path=path):
                    self.assertEqual(self.client.get(path).status_code, 200)

    def test_the_bundled_fonts_are_served(self):
        for name in ("Hack-Regular.ttf", "Jersey10-Regular.ttf"):
            with self.subTest(font=name):
                response = self.client.get(f"/fonts/{name}")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.content, (ROOT / "manager" / "fonts" / name).read_bytes())

    def test_the_page_makes_no_third_party_requests(self):
        # Check authored sources. React's bundle also contains documentation URLs.
        frontend = ROOT / "manager" / "frontend"
        files = [*frontend.glob("*.html"), *(path for path in frontend.joinpath("src").rglob("*")
                                            if path.suffix in {".ts", ".tsx", ".css"})]
        self.assertTrue(files)
        for path in files:
            with self.subTest(file=path.name):
                self.assertNotRegex(path.read_text(), r"(?i)https?:|url\(\s*['\"]?//|['\"]//")


if __name__ == "__main__":
    unittest.main()
