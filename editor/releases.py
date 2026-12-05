"""A fleet's durable release history. Draft edits never mutate a saved release."""

import copy
import hashlib
import json
import threading

from fleet import revision
from show import image


class Releases:
    def __init__(self, fleet, directory):
        self.fleet = fleet
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / (hashlib.sha256(fleet.key).hexdigest()[:16] + ".json")
        self.entries = json.loads(self.path.read_text()) if self.path.exists() else []
        self.lock = threading.Lock()
        self.failed_staging = None
        self.activating = None

    @property
    def last_delivery(self):
        if self.failed_staging:
            return self.failed_staging
        return self.entries[-1] if self.entries else None

    @property
    def confirmed(self):
        return [entry for entry in self.entries if not entry.get("pending")]

    @property
    def can_restore(self):
        return len(self.confirmed) >= 2

    def previous(self):
        confirmed = self.confirmed
        if len(confirmed) < 2:
            raise ValueError("No previous release to restore.")
        return copy.deepcopy(confirmed[-2]["project"])

    def save_history(self, entries):
        confirmed = [entry for entry in entries if not entry.get("pending")]
        latest = confirmed[-1]["revision"] if confirmed else 0
        entries = confirmed[-2:] + [entry for entry in entries if entry["revision"] > latest]
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(entries))
        tmp.replace(self.path)
        self.entries = entries

    def publish(self, project, allow_missing, progress, *, approved=None):
        snapshot = copy.deepcopy(project)
        rev = max(revision(self.fleet), self.entries[-1]["revision"] + 1 if self.entries else 1)
        blob = image(snapshot["nodes"], snapshot["cues"], rev)
        targets = [n["device"] for n in snapshot["nodes"] if n["active"]]
        delivery = {}
        entry = {"revision": rev, "project": snapshot}

        def persist_activation(reachable):
            outcomes = {mac: "Activation unconfirmed" if mac in reachable else "Not contacted"
                        for mac in targets}
            with self.lock:
                self.save_history(self.entries + [dict(entry, delivery=outcomes, pending=True)])
                self.activating = rev
                self.failed_staging = None

        try:
            count = self.fleet.rollout(blob, targets, allow_missing, progress,
                                       approved=approved, delivery=delivery,
                                       before_activation=persist_activation)
        except Exception:
            with self.lock:
                self.activating = None
                if delivery and "Activation unconfirmed" not in delivery.values():
                    self.failed_staging = dict(entry, delivery=delivery)
                    if self.entries and self.entries[-1]["revision"] == rev:
                        self.save_history(self.entries[:-1])
            raise
        with self.lock:
            self.activating = None
            self.save_history(self.entries[:-1] + [dict(entry, delivery=delivery, pending=not count)])
        if not count:
            return "Activation unconfirmed on every contacted stand. Check playback reports."
        return f"Release confirmed on {count} of {len(targets)} stands."

    def playback(self, snapshot, now):
        with self.lock:
            updated = []
            for entry in self.entries:
                if entry["revision"] == self.activating:
                    updated.append(entry)
                    continue
                delivery = entry.get("delivery", {})
                reports = [mac for mac in delivery if mac in snapshot
                           and self.fleet.reachable(snapshot[mac])
                           and snapshot[mac].released == entry["revision"]]
                late = {mac: "Confirmed by later report" for mac in reports
                        if delivery[mac] == "Activation unconfirmed"}
                if late or (entry.get("pending") and reports):
                    entry = dict(entry, pending=False, delivery=delivery | late)
                updated.append(entry)
            if updated != self.entries:
                self.save_history(updated)
        confirmed = self.confirmed
        latest = confirmed[-1] if confirmed else None
        rev = max([latest["revision"] if latest else 0] +
                  [n.released for n in snapshot.values()])
        known = latest if latest and latest["revision"] == rev else None
        if known:
            project = known["project"]
            places = [(p["id"], p["device"]) for p in project["nodes"] if p["active"]]
            expected = hashlib.sha256(image(project["nodes"], project["cues"], rev)).hexdigest()
        else:
            places = [(None, mac) for mac in sorted(snapshot)]
            expected = None
        rows = []
        playing = 0
        for place, mac in places:
            n = snapshot.get(mac)
            if not n:
                state = "Not seen"
            elif not self.fleet.reachable(n):
                state = f"Last seen {max(0, int(now - n.seen))}s ago"
            elif n.incompatible:
                state = "Firmware update required"
            elif not known and n.live and n.playing:
                state = f"Playing release {n.live}"
                playing += 1
            elif n.live and n.live != rev and n.playing:
                state = f"Playing release {n.live}"
            elif not rev or n.live != rev:
                state = "Waiting for released show"
            elif expected and expected != n.fingerprint:
                state = "Different show reported"
            elif not n.playing:
                state = "Playback not confirmed"
            else:
                state = "Playing"
                playing += 1
            rows.append((place, mac, state, n.version if n else ""))
        return rev, known, rows, playing
