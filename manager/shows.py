"""The draft the operator edits and the releases approved from it."""

import base64
import hashlib
import json
import struct

from plan import decode
from show import DEFAULT, image, preview_image

SCHEMA = """
CREATE TABLE IF NOT EXISTS draft (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    version INTEGER NOT NULL,
    places TEXT NOT NULL,
    cues TEXT NOT NULL
);
INSERT OR IGNORE INTO draft VALUES (1, 1, '[]', '[{cues}]');
CREATE TABLE IF NOT EXISTS releases (
    revision INTEGER PRIMARY KEY,
    approved INTEGER NOT NULL,
    start_time INTEGER NOT NULL,
    pp01 BLOB NOT NULL,
    sha256 TEXT NOT NULL,
    places TEXT NOT NULL,
    cues TEXT NOT NULL
);
-- The highest revision used or reported by a stand; never reused.
CREATE TABLE IF NOT EXISTS revision (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    highest INTEGER NOT NULL
);
INSERT OR IGNORE INTO revision VALUES (1, 0);
""".replace("{cues}", json.dumps(DEFAULT))

MAX_PLACE_NAME = 40


def is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def read_draft(db):
    row = db.execute("SELECT version, places, cues FROM draft").fetchone()
    return {
        "version": row["version"],
        "places": json.loads(row["places"]),
        "cues": json.loads(row["cues"]),
    }


def checked_places(places):
    """Places as the draft stores them: number, x, y, active, place name, stand number."""
    if not isinstance(places, list):
        raise ValueError("Places must be a list.")
    if places:
        nodes = [
            {k: p.get(k) for k in ("x", "y", "active")} | {"id": p.get("number")}
            if isinstance(p, dict)
            else None
            for p in places
        ]
        decode(json.dumps({"format": "fleet-room/1", "nodes": nodes}))
    checked = []
    for p in places:
        name, stand = p.get("name", ""), p.get("stand")
        if not isinstance(name, str) or len(name) > MAX_PLACE_NAME or not (
            name.isprintable()
        ):
            raise ValueError(f"Invalid place name for place {p['number']}.")
        if stand is not None and (not is_int(stand) or stand < 1):
            raise ValueError(f"Invalid stand number for place {p['number']}.")
        checked.append(
            {
                "number": p["number"],
                "x": p["x"],
                "y": p["y"],
                "active": p["active"],
                "name": name,
                "stand": stand,
            }
        )
    return checked


def write_draft(db, body):
    """Replace the draft if `body` names its current version; return the new draft.

    Raises ValueError for an invalid draft and returns None for a stale version.
    """
    if not isinstance(body, dict) or not is_int(body.get("version")):
        raise ValueError("Send the draft with its version.")
    places = checked_places(body.get("places"))
    cues = body.get("cues")
    if not isinstance(cues, list):
        raise ValueError("Cues must be a list.")
    try:
        preview_image(cues)
    except TypeError as e:
        raise ValueError(str(e)) from e
    updated = db.execute(
        "UPDATE draft SET version = version + 1, places = ?, cues = ? WHERE version = ?",
        (json.dumps(places), json.dumps(cues), body["version"]),
    )
    return read_draft(db) if updated.rowcount else None


SEEN_WITHIN_US = 30_000_000
START_DELAY_US = 30_000_000


def review(db, now):
    """Each included place with its stand's state, and what blocks approval."""
    draft = read_draft(db)
    stands = {
        row["number"]: row
        for row in db.execute(
            "SELECT number, mac, last_seen FROM stands WHERE number IS NOT NULL"
        )
    }
    places, problems, holders = [], [], {}
    for p in draft["places"]:
        if not p["active"]:
            continue
        stand = stands.get(p["stand"])
        if stand is None:
            state = "unassigned"
            problems.append(
                f"Place {p['number']} has no stand."
                if p["stand"] is None
                else f"Place {p['number']} has no stand: Stand {p['stand']} is not known."
            )
        else:
            seen = stand["last_seen"] is not None and now - stand["last_seen"] <= SEEN_WITHIN_US
            state = "seen" if seen else "not seen"
            holders.setdefault(p["stand"], []).append(p["number"])
        places.append(
            {"number": p["number"], "name": p["name"], "stand": p["stand"], "state": state}
        )
    for number, held in holders.items():
        if len(held) > 1:
            listed = ", ".join(map(str, held[:-1])) + f" and {held[-1]}"
            problems.append(f"Stand {number} is assigned to places {listed}.")
    return {
        "version": draft["version"],
        "places": places,
        "problems": problems,
        "approvable": not problems,
    }


def approve(db, version, now):
    """Approve the draft at `version` as the next release.

    Returns (status, body): 200 with the release, 409 for a stale version,
    422 when the review shows problems or the engine can't play the draft.
    """
    found = review(db, now)
    if version != found["version"]:
        return 409, {"error": "The draft changed since the review."}
    if found["problems"]:
        return 422, {"error": "Fix the problems first.", "problems": found["problems"]}
    draft = read_draft(db)
    macs = dict(
        db.execute("SELECT number, mac FROM stands WHERE number IS NOT NULL").fetchall()
    )
    # Each included place gets its stand's MAC, which the stands play by.
    places = [
        p | ({"mac": macs[p["stand"]]} if p["active"] else {}) for p in draft["places"]
    ]
    revision = db.execute("SELECT highest FROM revision").fetchone()[0] + 1
    nodes = [
        {"id": p["number"], "x": p["x"], "y": p["y"], "active": p["active"]}
        | ({"device": p["mac"]} if "mac" in p else {})
        for p in places
    ]
    try:
        pp01 = image(nodes, draft["cues"], revision)
    except (ValueError, TypeError) as e:
        return 422, {"error": str(e), "problems": [str(e)]}
    release = {
        "revision": revision,
        "approved": now,
        "start_time": start_time(db, now),
        "sha256": hashlib.sha256(pp01).hexdigest(),
    }
    db.execute("UPDATE revision SET highest = ?", (revision,))
    db.execute(
        "INSERT INTO releases VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            revision,
            now,
            release["start_time"],
            pp01,
            release["sha256"],
            json.dumps(places),
            json.dumps(draft["cues"]),
        ),
    )
    return 200, release


def loop_us(pp01):
    """The loop length of a PP01 image, the way the engine adds up its cues."""
    places, cues = pp01[12], pp01[13]
    offset = 14 + places * 8
    return sum(
        struct.unpack_from("<H", pp01, offset + i * 13 + 1)[0] * 100_000
        for i in range(cues)
    )


# A release is replaced when a newer one was approved before it started.
NOT_REPLACED = """NOT EXISTS (
    SELECT 1 FROM releases newer
    WHERE newer.revision > releases.revision AND newer.approved < releases.start_time
)"""


def playing_release(db, now):
    return db.execute(
        f"SELECT * FROM releases WHERE start_time <= ? AND {NOT_REPLACED}"
        " ORDER BY revision DESC LIMIT 1",
        (now,),
    ).fetchone()


def start_time(db, now):
    """The first loop end of what plays at least 30 s out, or 30 s out if nothing plays.

    A pending release doesn't count: the new one replaces it.
    """
    earliest = now + START_DELAY_US
    playing = playing_release(db, now)
    if playing is None:
        return earliest
    length = loop_us(playing["pp01"])
    loops = -(-(earliest - playing["start_time"]) // length)
    return playing["start_time"] + loops * length


def note_revisions(db, *reported):
    """Keep the revision counter above any revision a stand reports."""
    for revision in reported:
        # PP01 holds the revision in 64 bits; SQLite integers are signed.
        if is_int(revision) and 0 < revision < 2**62:
            db.execute(
                "UPDATE revision SET highest = ? WHERE highest < ?", (revision, revision)
            )


def current_release(db):
    """The newest release: the one every stand should hold."""
    return db.execute("SELECT * FROM releases ORDER BY revision DESC LIMIT 1").fetchone()


def reset_draft(db):
    """Set the draft to the current release's room and cues; None if there's none."""
    release = current_release(db)
    if release is None:
        return None
    places = [
        {k: v for k, v in p.items() if k != "mac"} for p in json.loads(release["places"])
    ]
    db.execute(
        "UPDATE draft SET version = version + 1, places = ?, cues = ?",
        (json.dumps(places), release["cues"]),
    )
    return read_draft(db)


def delivery(db, stored_revision):
    """The release for a stand's poll response, or None if it holds it already."""
    release = current_release(db)
    if release is None or release["revision"] == stored_revision:
        return None
    return {
        "revision": release["revision"],
        "start_time": release["start_time"],
        "sha256": release["sha256"],
        "pp01": base64.b64encode(release["pp01"]).decode("ascii"),
    }


def history(db):
    return [
        {
            "revision": row["revision"],
            "approved": row["approved"],
            "start_time": row["start_time"],
            "sha256": row["sha256"],
            "places": json.loads(row["places"]),
            "cues": json.loads(row["cues"]),
            "replaced": not row["kept"],
        }
        for row in db.execute(
            f"SELECT *, {NOT_REPLACED} AS kept FROM releases ORDER BY revision DESC"
        )
    ]
