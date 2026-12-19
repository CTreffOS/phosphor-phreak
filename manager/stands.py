"""Stands: their numbers, keys and last reported status."""

from .checks import is_count, is_int

# The stand shows its number in at most 6 bits.
MAX_STAND_NUMBER = 63

# A stand polls every 5 s; one silent this long is "not seen".
SEEN_WITHIN_US = 30_000_000

SCHEMA = """
CREATE TABLE IF NOT EXISTS stands (
    mac TEXT PRIMARY KEY,
    number INTEGER UNIQUE,
    renumbered INTEGER NOT NULL DEFAULT 0,
    identify INTEGER NOT NULL DEFAULT 0,
    last_seen INTEGER,
    firmware TEXT,
    build TEXT,
    boot_id TEXT,
    stored_revision INTEGER,
    playing_revision INTEGER
);
"""


def lowest_free_number(db):
    number = 1
    for (taken,) in db.execute(
        "SELECT number FROM stands WHERE number IS NOT NULL ORDER BY number"
    ):
        if taken != number:
            break
        number += 1
    return number


def stand_number(db, mac, reported):
    """The Manager's stand number for a genuine stand, assigning one if needed.

    A known MAC keeps the Manager's number. An unknown MAC has its reported
    number adopted if no other stand holds it and it can be displayed. Any
    other stand, including a known MAC that lost its number to another,
    gets the lowest free number and is flagged renumbered.
    """
    row = db.execute("SELECT number FROM stands WHERE mac = ?", (mac,)).fetchone()
    if row and row["number"] is not None:
        return row["number"]
    adoptable = (
        row is None
        and is_int(reported)
        and 1 <= reported <= MAX_STAND_NUMBER
        and not db.execute(
            "SELECT 1 FROM stands WHERE number = ?", (reported,)
        ).fetchone()
    )
    number = reported if adoptable else lowest_free_number(db)
    assign(db, mac, number, renumbered=not adoptable)
    return number


def assign(db, mac, number, renumbered):
    db.execute(
        "INSERT INTO stands (mac, number, renumbered) VALUES (?, ?, ?)"
        " ON CONFLICT (mac) DO UPDATE"
        " SET number = excluded.number, renumbered = excluded.renumbered",
        (mac, number, int(renumbered)),
    )


def save_status(db, mac, body, seen):
    def text(key):
        value = body.get(key)
        return value if isinstance(value, str) else None

    def revision(key):
        value = body.get(key)
        return value if is_count(value) else None

    db.execute(
        "UPDATE stands SET last_seen = ?, firmware = ?, build = ?, boot_id = ?,"
        " stored_revision = ?, playing_revision = ? WHERE mac = ?",
        (
            seen,
            text("firmware"),
            text("build"),
            text("boot_id"),
            revision("stored_revision"),
            revision("playing"),
            mac,
        ),
    )


def identify(db, mac):
    """Raise the stand's Identify counter; return it, or None for an unknown stand."""
    row = db.execute(
        "UPDATE stands SET identify = identify + 1 WHERE mac = ? RETURNING identify", (mac,)
    ).fetchone()
    return row and row["identify"]


class Refused(Exception):
    """A provisioning request the operator has to change."""


def provision(db, mac, number=None, replace=False):
    """Register a stand for USB provisioning and return its stand number.

    A known MAC keeps its number and a new one gets the lowest free number.
    A requested number held by another MAC is refused unless `replace` is
    set: then that MAC loses it and is renumbered if it ever polls again.
    The stand will show the number it gets here, so it isn't renumbered.
    """
    if number is None:
        row = db.execute("SELECT number FROM stands WHERE mac = ?", (mac,)).fetchone()
        number = row["number"] if row and row["number"] is not None else None
        if number is None:
            number = lowest_free_number(db)
            if number > MAX_STAND_NUMBER:
                raise Refused(f"All {MAX_STAND_NUMBER} stand numbers are taken.")
    else:
        holder = db.execute("SELECT mac FROM stands WHERE number = ?", (number,)).fetchone()
        if holder and holder["mac"] != mac:
            if not replace:
                raise Refused(
                    f"Stand {number} is another stand ({holder['mac']}). "
                    "Use replace to give its number to this one."
                )
            db.execute("UPDATE stands SET number = NULL WHERE mac = ?", (holder["mac"],))
    assign(db, mac, number, renumbered=False)
    return number


# What a stand reported in its latest poll, as the stand list shows it.
REPORTED = ("network", "ipv4", "ipv6_global", "rssi", "free_heap", "clock")


def seen(last_seen, now):
    return last_seen is not None and now - last_seen <= SEEN_WITHIN_US


def state(row, refused_at, now):
    if refused_at is not None and (row["last_seen"] is None or refused_at > row["last_seen"]):
        return "refused"
    return "seen" if seen(row["last_seen"], now) else "not seen"


def plays(row):
    """What the stand plays, as of its latest poll; None before its first."""
    if row["last_seen"] is None:
        return None
    if row["playing_revision"] is not None:
        return {"release": row["playing_revision"]}
    if row["stored_start"] is not None and row["stored_start"] > row["last_seen"]:
        return "waiting for start"
    return "offline animation"


def listing(db, polls, refusals, places, now):
    """Every stand the Manager knows, with its place and what it last reported.

    `places` holds each stand's place by MAC.
    `refusals` holds when each stand's latest poll was refused; a stand is
    refused until a poll is accepted again.
    """
    stands = []
    for row in db.execute(
        "SELECT stands.*, releases.start_time AS stored_start FROM stands"
        " LEFT JOIN releases ON releases.revision = stands.stored_revision"
    ):
        poll = polls.get(row["mac"], {})
        stands.append(
            {
                "number": row["number"],
                "renumbered": bool(row["renumbered"]),
                "mac": row["mac"],
                "boot_id": row["boot_id"],
                "place": places.get(row["mac"]),
                "last_seen": row["last_seen"],
                "state": state(row, refusals.get(row["mac"]), now),
                "plays": plays(row),
                "firmware": row["firmware"],
                "build": row["build"],
            }
            | {key: poll.get(key) for key in REPORTED}
        )
    # Problems first (not seen, refused, renumbered), each part by stand number.
    stands.sort(
        key=lambda s: (
            s["state"] == "seen" and not s["renumbered"],
            s["number"] is None,
            s["number"] or 0,
        )
    )
    return stands
