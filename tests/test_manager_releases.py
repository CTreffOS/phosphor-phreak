import base64
import hashlib
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_manager import ManagerTest, Stand

from manager.show import DEFAULT, image

OPERATOR = {"X-Manager": "1"}
SECOND = 1_000_000


class OperatorTest(ManagerTest):
    """A Manager whose clock the test moves, with an operator using the API."""

    def setUp(self):
        self.now = 1_800_000_000 * SECOND
        self.clock = lambda: self.now
        self.stands = {}
        super().setUp()

    def draft(self):
        return self.client.get("/api/draft").json()

    def polled(self, number, mac=None, **fields):
        """Stand `number` polls now; returns the stand."""
        mac = mac or f"{number:012x}"
        stand = self.stands.setdefault(mac, Stand(self.client, mac, number=number))
        response = stand.poll(**fields)
        self.assertEqual(response.json()["stand_number"], number)
        return stand

    def review(self):
        return self.client.get("/api/release/review").json()

    def approve(self, version=None):
        if version is None:
            version = self.draft()["version"]
        return self.client.post(
            "/api/release/approve", json={"version": version}, headers=OPERATOR
        )

    def put_draft(self, places, cues=None, version=None):
        if version is None:
            version = self.draft()["version"]
        return self.client.put(
            "/api/draft",
            json={"version": version, "places": places, "cues": cues or [DEFAULT]},
            headers=OPERATOR,
        )


def place(number, stand=None, name="", active=True, x=0.5, y=0.5):
    return {"number": number, "x": x, "y": y, "active": active, "name": name, "stand": stand}


class Draft(OperatorTest):
    def test_an_edit_saves_the_draft_and_raises_its_version(self):
        version = self.draft()["version"]

        response = self.put_draft([place(1, stand=3, name="Hackspace")])

        self.assertEqual(response.status_code, 200)
        draft = self.draft()
        self.assertEqual(draft["version"], version + 1)
        self.assertEqual(draft["places"], [place(1, stand=3, name="Hackspace")])
        self.assertEqual(draft["cues"], [DEFAULT])

    def test_an_edit_based_on_a_stale_version_is_refused(self):
        version = self.draft()["version"]
        self.put_draft([place(1)], version=version)

        response = self.put_draft([place(1, name="Lost")], version=version)

        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.draft()["places"], [place(1)])
        # The page reloads the current draft from the answer.
        self.assertEqual(response.json()["draft"], self.draft())

    def test_an_invalid_draft_is_refused(self):
        for case, places in enumerate((
            [place(2)],
            [place(1, x=1.5)],
            [place(1, stand=0)],
            [place(1, name="x" * 41)],
            [place(1, name="line\nbreak")],
            "places",
            [None],
        )):
            with self.subTest(case=case):
                self.assertEqual(self.put_draft(places).status_code, 400)
        self.assertEqual(self.put_draft([place(1)], cues=[{"effect": "Spin"}]).status_code, 400)
        self.assertEqual(self.put_draft([place(1)], version=2**70).status_code, 400)
        self.assertEqual(self.draft()["places"], [])


class Review(OperatorTest):
    def test_each_included_place_is_listed_with_its_stand_and_state(self):
        self.polled(1)
        self.polled(2)
        self.now += 31 * SECOND
        self.polled(1)
        self.put_draft(
            [
                place(1, stand=1, name="Hackspace"),
                place(2, stand=2),
                place(3, stand=3),
                place(4),
                place(5, stand=1, active=False),
            ]
        )

        review = self.review()

        self.assertEqual(
            review["places"],
            [
                {"number": 1, "name": "Hackspace", "stand": 1, "state": "seen"},
                {"number": 2, "name": "", "stand": 2, "state": "not seen"},
                {"number": 3, "name": "", "stand": 3, "state": "unassigned"},
                {"number": 4, "name": "", "stand": None, "state": "unassigned"},
            ],
        )

    def test_stands_not_seen_do_not_block_approval(self):
        self.polled(1)
        self.now += 60 * SECOND
        self.put_draft([place(1, stand=1)])

        review = self.review()

        self.assertTrue(review["approvable"])
        self.assertEqual(review["problems"], [])

    def test_an_unassigned_included_place_blocks_approval(self):
        self.put_draft([place(1), place(2, active=False)])

        review = self.review()

        self.assertFalse(review["approvable"])
        self.assertEqual(review["problems"], ["Place 1 has no stand."])

    def test_a_draft_with_no_included_place_cannot_be_approved(self):
        self.put_draft([place(1, stand=1, active=False)])

        review = self.review()

        self.assertFalse(review["approvable"])
        self.assertEqual(review["problems"], ["Include at least one place."])

    def test_a_stand_number_no_stand_holds_counts_as_unassigned(self):
        self.put_draft([place(1, stand=9)])

        review = self.review()

        self.assertFalse(review["approvable"])
        self.assertEqual(review["problems"], ["Place 1 has no stand: Stand 9 is not known."])

    def test_a_stand_assigned_twice_blocks_approval(self):
        self.polled(4)
        self.put_draft([place(1, stand=4), place(2, stand=4), place(3, stand=4, active=False)])

        review = self.review()

        self.assertFalse(review["approvable"])
        self.assertEqual(review["problems"], ["Stand 4 is assigned to places 1 and 2."])


FAST = {**DEFAULT, "effect": "Solid", "seconds": 4.0}


class RoomTest(OperatorTest):
    """Two stands that have polled, and a room with a place for each."""

    def setUp(self):
        super().setUp()
        self.first = self.polled(1, mac="a0b1c2d3e4f5")
        self.second = self.polled(2, mac="a0b1c2d3e4f6")

    def expected_image(self, revision, cues=None):
        nodes = [
            {"id": 1, "x": 0.25, "y": 0.5, "active": True, "device": "a0b1c2d3e4f5"},
            {"id": 2, "x": 0.75, "y": 0.5, "active": True, "device": "a0b1c2d3e4f6"},
        ]
        return image(nodes, cues or [DEFAULT], revision)

    def room(self, cues=None):
        self.put_draft(
            [place(1, stand=1, name="Hackspace", x=0.25), place(2, stand=2, x=0.75)],
            cues=cues,
        )


class Approval(RoomTest):
    def test_a_release_starts_30_s_after_approval_when_nothing_plays(self):
        self.room()
        approved = self.now

        response = self.approve()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["revision"], 1)
        self.assertEqual(response.json()["start_time"], approved + 30 * SECOND)

    def test_a_stand_whose_stored_revision_differs_receives_the_release(self):
        self.room()
        self.approve()

        release = self.first.poll(stored_revision=None).json()["release"]

        pp01 = self.expected_image(1)
        self.assertEqual(release["revision"], 1)
        self.assertEqual(release["start_time"], self.now + 30 * SECOND)
        self.assertEqual(base64.b64decode(release["pp01"]), pp01)
        self.assertEqual(release["sha256"], hashlib.sha256(pp01).hexdigest())

    def test_a_stand_that_stores_the_release_gets_no_copy(self):
        self.room()
        self.approve()

        self.assertNotIn("release", self.first.poll(stored_revision=1).json())

    def test_a_stand_with_no_place_receives_the_release_too(self):
        self.room()
        self.approve()
        spare = self.polled(3)

        self.assertEqual(spare.poll(stored_revision=None).json()["release"]["revision"], 1)

    def test_no_release_is_sent_before_the_first_approval(self):
        self.assertNotIn("release", self.first.poll(stored_revision=None).json())

    def test_approval_is_refused_while_the_review_shows_problems(self):
        self.put_draft([place(1, stand=1), place(2)])

        response = self.approve()

        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["problems"], ["Place 2 has no stand."])
        self.assertNotIn("release", self.first.poll().json())

    def test_approval_of_a_draft_that_changed_since_review_is_refused(self):
        self.room()
        version = self.draft()["version"]
        self.room(cues=[FAST])

        self.assertEqual(self.approve(version).status_code, 409)

    def test_a_draft_the_engine_cannot_play_is_refused(self):
        self.put_draft([place(1, active=False)])

        response = self.approve()

        self.assertEqual(response.status_code, 422)

    def test_the_release_keeps_its_own_copy_of_the_room(self):
        self.room()
        self.approve()
        self.put_draft([place(1, stand=2, name="Moved")])

        (release,) = self.client.get("/api/releases").json()

        self.assertEqual(release["revision"], 1)
        self.assertEqual(release["approved"], self.now)
        self.assertEqual(release["start_time"], self.now + 30 * SECOND)
        self.assertEqual(release["sha256"], hashlib.sha256(self.expected_image(1)).hexdigest())
        self.assertEqual(
            release["places"],
            [
                place(1, stand=1, name="Hackspace", x=0.25) | {"mac": "a0b1c2d3e4f5"},
                place(2, stand=2, x=0.75) | {"mac": "a0b1c2d3e4f6"},
            ],
        )
        self.assertEqual(release["cues"], [DEFAULT])

    def test_the_revision_follows_the_highest_one_a_stand_reports(self):
        self.first.poll(stored_revision=41, playing=40)
        self.second.poll(stored_revision=None, playing=50)
        self.room()

        self.assertEqual(self.approve().json()["revision"], 51)
        self.assertEqual(self.approve().json()["revision"], 52)


class Restore(RoomTest):
    def setUp(self):
        super().setUp()
        self.room()
        self.now = self.approve().json()["start_time"]
        self.put_draft([place(1, 2, "New"), place(2, 1, active=False),
                        place(3, 1, "Hackspace")], [FAST])
        self.live_start = self.approve().json()["start_time"]

    def restore_review(self):
        return self.client.post("/api/release/restore/review", json={"restore": 1},
                                headers=OPERATOR)

    def restore(self, repairs, live=2):
        return self.client.post("/api/release/approve", headers=OPERATOR,
                                json={"restore": 1, "live": live, "repairs": repairs})

    def test_an_intervening_approval_requires_fresh_review_even_after_start(self):
        self.now = self.live_start
        baseline = self.restore_review().json()["live"]
        next_release = self.approve().json()
        self.assertEqual(self.restore({"2": 1}, baseline).status_code, 409)
        self.now = next_release["start_time"]
        self.assertEqual(self.restore({"2": 1}, baseline).status_code, 409)
        fresh = self.restore_review().json()["live"]
        self.assertEqual(self.restore({"2": 1}, fresh).json()["revision"], 4)
        self.assertEqual(self.restore({"2": 1}, fresh).status_code, 409)

    def test_repairs_are_validated_and_only_used_for_a_fresh_release(self):
        self.now = self.live_start
        history = self.client.get("/api/releases").json()
        draft = self.put_draft([place(1, name="Experiment")]).json()
        for repairs in ({}, {"2": 2}, {"2": 99}):
            self.assertEqual(self.restore(repairs).status_code, 422)
        for repairs in ({"2": True}, {"3": 1}, []):
            self.assertEqual(self.restore(repairs).status_code, 400)
        restored = self.restore({"2": 1}).json()
        self.assertEqual(restored["revision"], 3)
        self.assertEqual(restored["start_time"], self.now + 32 * SECOND)
        newest, *prior = self.client.get("/api/releases").json()
        self.assertEqual(prior, history)
        self.assertEqual(newest["places"], [
            place(1, 2, "Hackspace", x=0.25) | {"mac": "a0b1c2d3e4f6"},
            place(2, 1, x=0.75) | {"mac": "a0b1c2d3e4f5"},
        ])
        self.assertEqual(newest["cues"], [DEFAULT])
        self.assertEqual(self.draft(), draft)
        self.now = restored["start_time"]
        self.assertEqual(self.review()["differences"], ["places and assignments"])
        self.put_draft([place(1, 2, "Hackspace", x=0.25), place(2, 1, x=0.75)], [FAST])
        self.assertEqual(self.review()["differences"], ["cues"])
        self.client.post("/api/draft/reset", json={}, headers=OPERATOR)
        self.assertEqual(self.review()["differences"], [])

    def test_review_waits_then_matches_live_included_places_by_number_only(self):
        history = self.client.get("/api/releases").json()
        draft = self.draft()
        self.client.close()
        self.client = self.start()  # Review existing Stage 1 history after reopening.
        self.assertEqual(len(history), 2)
        self.assertEqual(self.restore_review().status_code, 409)
        self.now = self.live_start
        review = self.restore_review().json()
        self.assertEqual(review["live"], 2)
        self.assertEqual(review["places"], [place(1, 2, "Hackspace", x=0.25),
                                            place(2, x=0.75)])
        self.assertEqual(review["cues"], [DEFAULT])
        self.assertEqual(review["changes"], [
            "Place 1 renamed from New to Hackspace.",
            "Place 2 has no live assignment.",
            "Place 3 (Hackspace) will be removed.",
        ])
        self.assertEqual(review["stands"], [1, 2])
        self.assertEqual(self.draft(), draft)
        self.assertEqual(self.client.get("/api/releases").json(), history)

    def test_restoring_an_exclusion_warns_and_does_not_assign_the_excluded_mac(self):
        self.now = self.live_start
        self.room()
        self.now = self.approve().json()["start_time"]
        review = self.client.post("/api/release/restore/review", headers=OPERATOR,
                                  json={"restore": 2}).json()
        self.assertIn("Place 2 will be excluded.", review["changes"])
        response = self.client.post("/api/release/approve", headers=OPERATOR,
                                    json={"restore": 2, "live": 3, "repairs": {"3": 2}})
        self.assertEqual(response.status_code, 200)
        restored = self.client.get("/api/releases").json()[0]
        self.assertEqual(restored["places"][1], place(2, 2, active=False))


class Reset(RoomTest):
    def reset(self):
        return self.client.post("/api/draft/reset", json={}, headers=OPERATOR)

    def test_reset_brings_back_the_current_releases_room_and_cues(self):
        self.room(cues=[FAST])
        self.approve()
        self.put_draft([place(1, stand=2, name="Experiment")], cues=[DEFAULT])
        version = self.draft()["version"]

        response = self.reset()

        self.assertEqual(response.status_code, 200)
        draft = self.draft()
        self.assertEqual(draft["version"], version + 1)
        self.assertEqual(
            draft["places"],
            [place(1, stand=1, name="Hackspace", x=0.25), place(2, stand=2, x=0.75)],
        )
        self.assertEqual(draft["cues"], [FAST])

    def test_reset_uses_the_newest_release_even_before_it_starts(self):
        self.room()
        self.approve()
        self.room(cues=[FAST])
        self.approve()
        self.put_draft([place(1)])

        self.reset()

        self.assertEqual(self.draft()["cues"], [FAST])

    def test_reset_without_a_release_changes_nothing(self):
        self.room()
        before = self.draft()

        self.assertEqual(self.reset().status_code, 409)
        self.assertEqual(self.draft(), before)


class StartTime(RoomTest):
    def release_playing(self, seconds):
        """Release 1, a loop of `seconds`, starts at T + 30 s; returns T."""
        self.room(cues=[{**FAST, "seconds": seconds}])
        approved = self.now
        self.approve()
        return approved

    def test_a_release_starts_on_the_first_loop_end_at_least_30_s_out(self):
        t = self.release_playing(4.0)
        self.now = t + 31 * SECOND
        self.room()

        # Loops of 4 s end at T+30, T+34, ... The first at or after T+61 is T+62.
        self.assertEqual(self.approve().json()["start_time"], t + 62 * SECOND)

    def test_a_loop_end_exactly_30_s_out_is_taken(self):
        t = self.release_playing(5.0)
        self.now = t + 30 * SECOND
        self.room()

        self.assertEqual(self.approve().json()["start_time"], t + 60 * SECOND)

    def test_a_newer_approval_replaces_a_pending_release(self):
        t = self.release_playing(4.0)
        self.now = t + 10 * SECOND
        self.room(cues=[FAST])

        replacement = self.approve().json()

        self.assertEqual(replacement["revision"], 2)
        self.assertEqual(replacement["start_time"], t + 40 * SECOND)
        self.assertEqual(self.first.poll(stored_revision=1).json()["release"]["revision"], 2)
        first, second = self.client.get("/api/releases").json()[::-1]
        self.assertIs(first["replaced"], True)
        self.assertIs(second["replaced"], False)

    def test_a_replacement_is_timed_by_what_plays_not_by_the_pending_release(self):
        t = self.release_playing(4.0)
        self.now = t + 31 * SECOND
        self.room(cues=[{**FAST, "seconds": 7.0}])
        self.approve()  # pending, starts at T + 62 s
        self.now = t + 40 * SECOND
        self.room()

        # Still on release 1's loop: the first end at or after T+70 is T+70.
        self.assertEqual(self.approve().json()["start_time"], t + 70 * SECOND)

    def test_a_replaced_release_never_plays(self):
        t = self.release_playing(4.0)
        self.now = t + 10 * SECOND
        self.room(cues=[{**FAST, "seconds": 3.0}])
        self.approve()  # replaces release 1, starts at T + 40 s
        self.now = t + 35 * SECOND
        self.room()

        # Nothing plays yet: release 1 was replaced and release 2 hasn't started.
        self.assertEqual(self.approve().json()["start_time"], t + 65 * SECOND)


class ReleaseStatus(RoomTest):
    def status(self):
        return self.client.get("/api/release/status").json()

    def test_before_the_first_approval_there_is_no_release(self):
        self.assertEqual(
            self.status(),
            {"now": self.now, "release": None, "playing": None, "picked_up": 0, "stands": 2},
        )

    def test_an_approved_release_is_pending_until_its_start_time_then_plays(self):
        self.room()
        approved = self.now
        self.approve()

        pending = self.status()
        self.now = approved + 30 * SECOND
        started = self.status()

        release = {"revision": 1, "approved": approved, "start_time": approved + 30 * SECOND}
        self.assertEqual(pending["release"], release)
        self.assertIsNone(pending["playing"])
        self.assertEqual(started["release"], release)
        self.assertEqual(started["playing"], 1)

    def test_a_pending_release_shows_while_the_previous_one_plays(self):
        self.room()
        self.approve()
        self.now += 40 * SECOND
        self.room(cues=[FAST])
        self.approve()

        status = self.status()

        self.assertEqual(status["release"]["revision"], 2)
        self.assertEqual(status["playing"], 1)

    def test_stands_that_store_the_newest_release_are_counted(self):
        self.room()
        self.approve()
        self.first.poll(stored_revision=None)
        self.second.poll(stored_revision=None)
        self.assertEqual(self.status()["picked_up"], 0)

        self.first.poll(stored_revision=1)
        self.polled(3).poll(stored_revision=1)  # a stand with no place counts too

        status = self.status()
        self.assertEqual((status["picked_up"], status["stands"]), (2, 3))

    def test_a_replacing_approval_is_the_release_while_the_first_still_plays(self):
        self.room()
        self.approve()
        self.now += 40 * SECOND
        self.room(cues=[FAST])
        self.approve()
        self.room()
        self.approve()

        status = self.status()

        self.assertEqual((status["release"]["revision"], status["playing"]), (3, 1))

    def test_a_stand_that_lost_its_number_is_not_counted(self):
        self.room()
        self.approve()
        self.first.poll(stored_revision=1)
        self.client.post(
            "/api/provision",
            json={"mac": "a0b1c2d3e4f9", "number": 1, "replace": True},
            headers=OPERATOR,
        )

        status = self.status()

        self.assertEqual((status["picked_up"], status["stands"]), (0, 2))

    def test_a_stand_still_storing_an_older_release_is_not_counted(self):
        self.room()
        self.approve()
        self.first.poll(stored_revision=1)
        self.room(cues=[FAST])
        self.approve()

        self.assertEqual(self.status()["picked_up"], 0)


class OperatorChanges(OperatorTest):
    def test_a_change_without_the_manager_header_is_refused(self):
        body = {"version": self.draft()["version"], "places": [], "cues": [DEFAULT]}

        response = self.client.put("/api/draft", json=body)

        self.assertEqual(response.status_code, 403)

    def test_every_change_needs_the_manager_header(self):
        for method, path in (
            ("PUT", "/api/draft"),
            ("POST", "/api/draft/reset"),
            ("POST", "/api/release/approve"),
            ("POST", "/api/release/restore/review"),
        ):
            with self.subTest(path=path):
                response = self.client.request(method, path, json={"version": 1})
                self.assertEqual(response.status_code, 403)

    def test_a_change_that_is_not_json_is_refused(self):
        response = self.client.put(
            "/api/draft",
            content=b"version=1",
            headers=OPERATOR | {"Content-Type": "application/x-www-form-urlencoded"},
        )

        self.assertEqual(response.status_code, 415)

    def test_no_cors_headers_are_sent(self):
        origin = {"Origin": "https://example.org"}
        responses = [
            self.client.get("/api/draft", headers=origin),
            self.client.options(
                "/api/draft",
                headers=origin | {"Access-Control-Request-Method": "PUT"},
            ),
        ]
        for response in responses:
            self.assertFalse(
                [h for h in response.headers if h.lower().startswith("access-control-")]
            )


if __name__ == "__main__":
    unittest.main()
