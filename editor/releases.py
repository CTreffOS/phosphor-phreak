"""A fleet's durable release history. Draft edits never mutate a saved release."""

import copy
import hashlib
import json

from fleet import revision
from show import image


class Releases:
    def __init__(self, fleet, directory):
        self.fleet = fleet
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / (hashlib.sha256(fleet.key).hexdigest()[:16] + ".json")
        self.entries = json.loads(self.path.read_text()) if self.path.exists() else []

    def previous(self):
        if len(self.entries) < 2:
            raise ValueError("No previous release to restore.")
        return copy.deepcopy(self.entries[-2]["project"])

    def publish(self, project, allow_missing, progress):
        snapshot = copy.deepcopy(project)
        rev = revision(self.fleet)
        blob = image(snapshot["nodes"], snapshot["cues"], rev)
        targets = [n["device"] for n in snapshot["nodes"] if n["active"]]
        count = self.fleet.rollout(blob, targets, allow_missing, progress)
        entries = (self.entries + [{"revision": rev, "project": snapshot}])[-2:]
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(entries))
        tmp.replace(self.path)
        self.entries = entries
        return f"Release secured on {count}/{len(targets)} devices."

    def readiness(self, nodes, cues, snapshot, now):
        rev = max(
            [self.entries[-1]["revision"] if self.entries else 0]
            + [n.released for n in snapshot.values()]
        )
        try:
            expected = hashlib.sha256(image(nodes, cues, rev)).hexdigest()
        except ValueError:
            expected = None
        for place in nodes:
            if not place["active"]:
                continue
            mac = place.get("device")
            n = snapshot.get(mac)
            if not n:
                state = "Not seen" if mac else "Not assigned"
            elif now - n.seen >= 4:
                state = f"Last seen {int(now - n.seen)}s ago"
            elif n.incompatible:
                state = "Firmware update required"
            elif not rev or n.live != rev:
                state = "Waiting for released show"
            elif expected != n.fingerprint:
                state = "Draft differs from live show"
            elif not n.playing:
                state = "Waiting for sync"
            else:
                state = "Ready"
            yield place["id"], mac, state, n.version if n else ""
