"""The draft the operator edits and the releases approved from it."""

import base64
import hashlib
import json

from .checks import is_count, is_int
from .plan import validate_plan
from .show import DEFAULT, checked_reference, engine_coordinates, image, loop_ms, preview_image
from .stands import seen

SCHEMA = """
CREATE TABLE IF NOT EXISTS draft (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    version INTEGER NOT NULL,
    places TEXT NOT NULL,
    cues TEXT NOT NULL,
    -- The landmark the room map's top edge faces; the map only, not released.
    top_edge TEXT NOT NULL DEFAULT ''
);
INSERT OR IGNORE INTO draft (id, version, places, cues) VALUES (1, 1, '[]', '[{cues}]');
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


def read_draft(db):
    row = db.execute("SELECT version, places, cues, top_edge FROM draft").fetchone()
    return {
        "version": row["version"],
        "places": json.loads(row["places"]),
        "cues": json.loads(row["cues"]),
        "top_edge": row["top_edge"],
    }


def checked_places(places):
    """Places as the draft stores them: number, x, y, active, place name, stand number."""
    validate_plan(places)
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


def checked_draft(body):
    """The places and cues of a draft the engine can play; raises ValueError otherwise."""
    places = checked_places(body.get("places"))
    cues = body.get("cues")
    if not isinstance(cues, list):
        raise ValueError("Cues must be a list.")
    try:
        preview_image(cues)
    except TypeError as e:
        raise ValueError(str(e)) from e
    return places, cues


def write_draft(db, body):
    """Replace the draft if `body` names its current version; return the new draft.

    Raises ValueError for an invalid draft and returns None for a stale version.
    """
    if not isinstance(body, dict) or not is_count(body.get("version")):
        raise ValueError("Send the draft with its version.")
    places, cues = checked_draft(body)
    # A draft sent without the room reference keeps the one stored.
    top_edge = checked_reference(body["top_edge"]) if "top_edge" in body else None
    updated = db.execute(
        "UPDATE draft SET version = version + 1, places = ?, cues = ?,"
        " top_edge = COALESCE(?, top_edge) WHERE version = ?",
        (json.dumps(places), json.dumps(cues), top_edge, body["version"]),
    )
    return read_draft(db) if updated.rowcount else None


def preview(body):
    """PP01 for the draft the page holds, its places standing in for stands.

    Raises ValueError for a draft the engine can't play.
    """
    if not isinstance(body, dict):
        raise ValueError("Send the draft's places and cues.")
    places, cues = checked_draft(body)
    nodes = [
        {"id": p["number"], "x": p["x"], "y": p["y"], "active": True}
        for p in places
        if p["active"]
    ]
    # With nothing included the plan stays dark, but the cue strip still plays.
    return image(nodes, cues, 0, preview=True) if nodes else preview_image(cues)


START_DELAY_US = 30_000_000


def review(db, now):
    """Each included place with its stand's state, and what blocks approval."""
    draft = read_draft(db)
    live = playing_release(db, now)
    differences = []
    if live:
        if draft["places"] != release_plan(live):
            differences.append("places and assignments")
        if draft["cues"] != json.loads(live["cues"]):
            differences.append("cues")
    return assignment_review(db, draft["places"], now) | {
        "version": draft["version"], "differences": differences,
    }


def assignment_review(db, plan, now):
    stands = {
        row["number"]: row
        for row in db.execute(
            "SELECT number, mac, last_seen FROM stands WHERE number IS NOT NULL"
        )
    }
    places, problems, holders = [], [], {}
    for p in plan:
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
            state = "seen" if seen(stand["last_seen"], now) else "not seen"
            holders.setdefault(p["stand"], []).append(p["number"])
        places.append(
            {"number": p["number"], "name": p["name"], "stand": p["stand"], "state": state}
        )
    if not places:
        problems.append("Include at least one place.")
    for number, held in holders.items():
        if len(held) > 1:
            listed = ", ".join(map(str, held[:-1])) + f" and {held[-1]}"
            problems.append(f"Stand {number} is assigned to places {listed}.")
    return {
        "places": places,
        "problems": problems,
        "approvable": not problems,
    }


def approve(db, version, now):
    """Approve the draft at `version` as the next release.

    Returns (status, body): 200 with the release, 409 for a stale version,
    422 when the review shows problems or the engine can't play the draft.
    """
    draft = read_draft(db)
    if version != draft["version"]:
        return 409, {"error": "The draft changed since the review."}
    return publish(db, draft, now)


def publish(db, draft, now):
    reviewed = assignment_review(db, draft["places"], now)
    if reviewed["problems"]:
        return 422, {"error": "Fix the problems first.", "problems": reviewed["problems"]}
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
    length = loop_ms(playing["pp01"]) * 1000
    loops = -(-(earliest - playing["start_time"]) // length)
    return playing["start_time"] + loops * length


def note_revisions(db, *reported):
    """Keep the revision counter above any revision a stand reports."""
    for revision in reported:
        if is_count(revision):
            db.execute(
                "UPDATE revision SET highest = ? WHERE highest < ?", (revision, revision)
            )


def current_release(db):
    """The newest release: the one every stand should hold."""
    return db.execute("SELECT * FROM releases ORDER BY revision DESC LIMIT 1").fetchone()


def release_plan(release):
    return [
        {k: v for k, v in p.items() if k != "mac"} for p in json.loads(release["places"])
    ]


def restore_review(db, source, now):
    if not is_count(source):
        return 400, {"error": "Send the release revision."}
    old = db.execute("SELECT places, cues FROM releases WHERE revision = ?", (source,)).fetchone()
    if not old:
        return 404, {"error": "No such release."}
    live = current_release(db)
    if live["start_time"] > now:
        return 409, {"error": "Wait for the pending release to start, then review again."}

    current = {p["number"]: p for p in json.loads(live["places"])}
    places = release_plan(old)
    changes = []
    for p in places:
        number = p["number"]
        match = current.pop(number, None)
        p["stand"] = match["stand"] if match and match["active"] else None
        if match and match["name"] != p["name"]:
            before, after = match["name"] or "(unnamed)", p["name"] or "(unnamed)"
            changes.append(f"Place {number} renamed from {before} to {after}.")
        if p["active"] and p["stand"] is None:
            changes.append(f"Place {number} has no live assignment.")
        if not p["active"] and match and match["active"]:
            changes.append(f"Place {number} will be excluded.")
    for p in current.values():
        name = f" ({p['name']})" if p["name"] else ""
        changes.append(f"Place {p['number']}{name} will be removed.")
    return 200, {
        "restore": source, "live": live["revision"], "places": places,
        "cues": json.loads(old["cues"]), "changes": changes,
        "stands": [n for n, in db.execute(
            "SELECT number FROM stands WHERE number IS NOT NULL ORDER BY number"
        )],
    }


def approve_restore(db, body, now):
    # Rebuild from immutable history; only assignment repairs come from the page.
    code, candidate = restore_review(db, body["restore"], now)
    if code != 200:
        return code, candidate
    if not is_count(body.get("live")) or body["live"] != candidate["live"]:
        return 409, {"error": "The live release changed. Review the restore again."}
    repairs = body.get("repairs")
    included = {str(p["number"]): p for p in candidate["places"] if p["active"]}
    if not isinstance(repairs, dict) or not repairs.keys() <= included.keys():
        return 400, {"error": "Send assignments for included places only."}
    for number, stand in repairs.items():
        if stand is not None and (not is_int(stand) or stand < 1):
            return 400, {"error": "Invalid stand number."}
        included[number]["stand"] = stand
    return publish(db, candidate, now)


def reset_draft(db):
    """Set the draft to the current release's room and cues; None if there's none.

    The room reference stays: releases don't carry it.
    """
    release = current_release(db)
    if release is None:
        return None
    places = release_plan(release)
    db.execute(
        "UPDATE draft SET version = version + 1, places = ?, cues = ?",
        (json.dumps(places), release["cues"]),
    )
    return read_draft(db)


def playback(row, encoded):
    return {
        "revision": row["revision"],
        "start_time": row["start_time"],
        "pp01": base64.b64encode(encoded).decode("ascii"),
    }


def pending_release(db, now):
    newest = current_release(db)
    return newest if newest and newest["start_time"] > now else None


def live(db, now):
    """What the room plays at `now`, and the release that starts next, if any."""

    def view(row):
        return row and playback(row, row["pp01"]) | {"places": json.loads(row["places"])}

    pending = pending_release(db, now)
    return {"now": now, "playing": view(playing_release(db, now)), "next": view(pending)}


def public_live(db, now):
    pending = pending_release(db, now)
    feed = {"now": now, "next_start": pending and pending["start_time"]}
    row = playing_release(db, now)
    if row is None:
        return feed | {"playing": None, "preview": base64.b64encode(preview_image([DEFAULT])).decode("ascii")}
    places = [p for p in json.loads(row["places"]) if p["active"]]
    confirmed = {
        stand["mac"] for stand in db.execute(
            "SELECT mac, last_seen FROM stands WHERE playing_revision = ?", (row["revision"],)
        ) if seen(stand["last_seen"], now)
    }
    preview = preview_image(json.loads(row["cues"]))
    positions = [(*engine_coordinates(p), p["mac"] in confirmed) for p in places]
    return feed | {"playing": playback(row, preview) | {
        "top_edge": db.execute("SELECT top_edge FROM draft").fetchone()["top_edge"],
        "positions": positions,
        "confirmed": sum(reported for _, _, reported in positions),
    }}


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


def status(db, now):
    """The newest release, what plays, and how many stands store the newest release."""
    newest = current_release(db)
    playing = playing_release(db, now)
    (stands,) = db.execute("SELECT COUNT(*) FROM stands WHERE number IS NOT NULL").fetchone()
    picked_up = 0
    if newest:
        (picked_up,) = db.execute(
            "SELECT COUNT(*) FROM stands WHERE number IS NOT NULL AND stored_revision = ?",
            (newest["revision"],),
        ).fetchone()
    return {
        "now": now,
        "release": newest
        and {k: newest[k] for k in ("revision", "approved", "start_time")},
        "playing": playing and playing["revision"],
        "picked_up": picked_up,
        "stands": stands,
    }
