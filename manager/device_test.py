"""One temporary draft snapshot, independent of the release history."""

import base64

from show import image
from stand_name import friendly_name

from . import shows, stands
from .checks import is_count, is_int

OFFER = 15_000_000
DURATION = 120_000_000

SCHEMA = """
CREATE TABLE IF NOT EXISTS device_test (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slot INTEGER UNIQUE DEFAULT 1 CHECK (slot = 1),
    mac TEXT NOT NULL, boot TEXT NOT NULL, counter INTEGER NOT NULL,
    place INTEGER NOT NULL, pp01 BLOB NOT NULL,
    deadline INTEGER NOT NULL, expires INTEGER NOT NULL,
    confirmed INTEGER DEFAULT 0, ending INTEGER DEFAULT 0
);
"""


def current(db, now):
    return db.execute(
        "SELECT d.*, s.last_seen, s.number FROM device_test d JOIN stands s USING(mac)"
        " WHERE expires > ?", (now,)
    ).fetchone()


def targets(db, polls, now):
    result = []
    updating = db.execute("SELECT mac FROM firmware_download WHERE file IS NOT NULL"
                          " ORDER BY id DESC LIMIT 1").fetchone()
    for row in db.execute("SELECT * FROM stands WHERE number IS NOT NULL ORDER BY number"):
        poll = polls.get(row["mac"], {})
        if (stands.seen(row["last_seen"], now) and is_count(poll.get("counter"))
                and is_count(poll.get("test_seen"))
                and is_count(poll.get("test_remaining")) and not poll.get("updating")
                and (not updating or updating["mac"] != row["mac"])):
            result.append({"number": row["number"], "mac": row["mac"],
                           "name": friendly_name(row["mac"])})
    return result


def status(db, polls, now):
    d = current(db, now)
    test = None
    if d:
        deadline = d["deadline"]
        state = "confirmed" if d["confirmed"] else "pending"
        if not stands.seen(d["last_seen"], now) or (not d["confirmed"] and now >= deadline):
            state = "unreachable"
        test = dict(id=d["id"], mac=d["mac"], number=d["number"], name=friendly_name(d["mac"]),
                    place=d["place"], state=state, ending=bool(d["ending"]),
                    remaining=(deadline if state == "pending" else d["expires"]) - now)
    return {"targets": targets(db, polls, now), "test": test}


def issue(db, polls, body, now):
    if not isinstance(body, dict) or not is_int(body.get("place")):
        raise ValueError("Choose a draft place.")
    places, cues = shows.checked_draft(body)
    place = next((p for p in places if p["number"] == body["place"]), None)
    if not place:
        raise ValueError("Choose a draft place.")
    mac = body.get("mac")
    if not any(t["mac"] == mac for t in targets(db, polls, now)):
        raise stands.Refused("Choose a reachable, compatible stand that isn't updating.")
    d = current(db, now)
    if d and d["mac"] != mac:
        raise stands.Refused("Wait for the other device test to end.")
    pp01 = image([place | {"active": True, "device": mac}], cues, 0)
    poll = polls[mac]
    deadline = now + OFFER
    newest = shows.current_release(db)
    if newest and now < newest["start_time"] < deadline:
        deadline = newest["start_time"]
    db.execute(
        "INSERT OR REPLACE INTO device_test(mac, boot, counter, place, pp01, deadline, expires)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (mac, poll["boot_id"], poll["counter"], place["number"], pp01, deadline, deadline + DURATION),
    )


def delivery(db, body, now):
    d = current(db, now)
    if not d or d["mac"] != body["mac"]:
        return None
    seen, remaining = body.get("test_seen"), body.get("test_remaining")
    if not is_count(seen) or not is_count(remaining) or not is_count(body["counter"]):
        return None
    answer = {"id": d["id"], "boot_id": body["boot_id"]}
    if body["boot_id"] != d["boot"]:
        # A different boot could be a delayed pre-restart poll. Require
        # acknowledgement of this specific withdrawal before freeing the slot.
        if seen == d["id"] and not remaining:
            db.execute("DELETE FROM device_test")
            return None
        return answer
    if body["counter"] <= d["counter"]:
        return None
    db.execute("UPDATE device_test SET counter = ?", (body["counter"],))
    if seen == d["id"]:
        if not remaining:
            db.execute("DELETE FROM device_test")
            return None
        db.execute("UPDATE device_test SET confirmed = 1, expires = min(expires, ?)",
                   (now + remaining,))
        if not d["ending"]:
            return None
    ttl = d["deadline"] - now
    if not d["ending"] and ttl > 0 and not d["confirmed"]:
        answer.update(ttl=ttl, pp01=base64.b64encode(d["pp01"]).decode())
    return answer
