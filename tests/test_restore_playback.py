"""Restored releases travel through normal signed polls and the native renderer."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_manager_releases import OPERATOR, OperatorTest, place
from test_stand_poll import RED, SECOND, Shell, solid


class RestorePlayback(OperatorTest):
    def test_replacement_and_late_peer_play_the_restored_second_cue_together(self):
        old = Shell(self)
        peer = Shell(self, mac="a0b1c2d3e4f6")
        replacement = Shell(self, mac="a0b1c2d3e4f7")
        for stand in (old, peer, replacement):
            stand.poll()
            stand.poll()
        self.put_draft([place(1, 1), place(2, 2)], [solid(RED), solid("000000ff")])
        self.now = self.approve().json()["start_time"]
        self.put_draft([place(1, 3, "Moved"), place(2, 2)], [solid("0000ff00")])
        self.now = self.approve().json()["start_time"]
        self.client.post("/api/stands/brightness", json={"brightness": 50}, headers=OPERATOR)
        replacement.poll()
        peer.poll()
        response = self.client.post("/api/release/approve", headers=OPERATOR,
                                    json={"restore": 1, "live": 2, "repairs": {}})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get("/api/stands").json()["brightness"], 50)
        start = response.json()["start_time"]
        replacement.poll()
        old.poll()
        self.now = start - SECOND
        self.assertEqual(replacement.core.frame(replacement.local()), [(0, 0, 127, 0)] * 12)
        self.now = start + SECOND
        self.assertEqual(replacement.core.frame(replacement.local()), [(0, 127, 0, 32)] * 12)
        self.now = start + 8 * SECOND
        peer.poll()
        self.now += SECOND  # Let the late stand finish its fade into the current cue.
        white = [(0, 0, 0, 127)] * 12
        self.assertEqual(peer.core.frame(peer.local()), white)
        self.assertEqual(replacement.core.frame(replacement.local()), white)
        self.assertNotEqual(old.core.frame(old.local()), white)
