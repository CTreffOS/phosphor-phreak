"""Stands: their numbers, keys and last reported status."""

import hmac
import json
from functools import cache
from ipaddress import ip_address

from .checks import is_count, is_int
from .stand_name import friendly_name, network_name

# The stand shows its number in at most 6 bits.
MAX_STAND_NUMBER = 63

# A stand polls every 5 s; one silent this long is "not seen".
SEEN_WITHIN_US = 30_000_000

SCHEMA = """
CREATE TABLE IF NOT EXISTS fleet (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    brightness INTEGER NOT NULL CHECK (brightness BETWEEN 0 AND 100)
);
INSERT OR IGNORE INTO fleet VALUES (1, 25);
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
    playing_revision INTEGER,
    adjustment INTEGER NOT NULL DEFAULT 100 CHECK (adjustment BETWEEN 0 AND 100)
);
"""


def brightness(db):
    return db.execute("SELECT brightness FROM fleet").fetchone()[0]


def valid_level(level):
    return is_int(level) and 0 <= level <= 100


def effective_brightness(fleet, adjustment):
    """Round to the nearest whole percent for the stand's level field."""
    return (fleet * adjustment + 50) // 100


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


def save_status(db, mac, body, seen_at):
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
            seen_at,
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
    """An operator request conflicts with the current Manager or stand state."""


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


def reported_address(value, version):
    if not isinstance(value, str) or "%" in value:
        return None
    try:
        address = ip_address(value)
    except ValueError:
        return None
    return str(address) if address.version == version and not address.is_unspecified else None


def hotspot_password(key):
    """The WPA2 password of a stand's setup hotspot, from its key, as the
    firmware derives it (firmware/main/wifi_setup.c): 16 hex digits."""
    return hmac.digest(key, b"hotspot", "sha256")[:8].hex()


def seen(last_seen, now):
    return last_seen is not None and now - last_seen <= SEEN_WITHIN_US


def state(row, refused_at, now):
    """Seen, refused, or not seen.

    Anyone can post to /stand/ with a known MAC, so a refusal only counts
    for a stand that isn't seen otherwise, and only while it's recent.
    """
    if seen(row["last_seen"], now):
        return "seen"
    return "refused" if seen(refused_at, now) else "not seen"


def listing(db, polls, refusals, now, stand_key):
    """Every stand the Manager knows, with what it plays where and what it last reported,
    and its setup hotspot; `stand_key` gives a stand's key from its MAC.

    `polls` holds each stand's latest poll and `refusals` when its latest
    poll was refused, by MAC. Problem stands (not seen, refused,
    renumbered) come first, each part by stand number.
    """

    @cache
    def places(revision):
        """Each included place in a release, by MAC."""
        row = db.execute("SELECT places FROM releases WHERE revision = ?", (revision,))
        row = row.fetchone()
        held = json.loads(row["places"]) if row else []
        return {p["mac"]: {"number": p["number"], "name": p["name"]} for p in held if p["active"]}

    def plays(row):
        """What the stand plays and at which place, as of its latest poll."""
        mac = row["mac"]
        if row["last_seen"] is None:
            return None, None
        if row["playing_revision"] is not None:
            return {"release": row["playing_revision"]}, places(row["playing_revision"]).get(mac)
        start = row["stored_start"]
        place = places(row["stored_revision"]).get(mac) if start is not None else None
        if place and start > row["last_seen"]:
            return "waiting for start", place
        return "offline animation", None

    fleet = brightness(db)
    stands = []
    for row in db.execute(
        "SELECT stands.*, releases.start_time AS stored_start FROM stands"
        " LEFT JOIN releases ON releases.revision = stands.stored_revision"
    ):
        poll = polls.get(row["mac"], {})
        level = effective_brightness(fleet, row["adjustment"])
        status = "pending"
        if poll and not valid_level(poll.get("level")):
            status = "unsupported"
        elif poll.get("level") == level:
            status = "confirmed"
        playing, place = plays(row)
        stand_state = state(row, refusals.get(row["mac"]), now)
        stands.append(
            {
                "number": row["number"],
                "adjustment": row["adjustment"],
                "effective_brightness": level,
                "brightness_status": status,
                "name": friendly_name(row["mac"]),
                "renumbered": bool(row["renumbered"]),
                "problem": stand_state != "seen" or bool(row["renumbered"]),
                "mac": row["mac"],
                "boot_id": row["boot_id"],
                "place": place,
                "plays": playing,
                "last_seen": row["last_seen"],
                "state": stand_state,
                "firmware": row["firmware"],
                "build": row["build"],
                "ipv4_address": reported_address(poll.get("ipv4_address"), 4),
                "ipv6_address": reported_address(poll.get("ipv6_address"), 6),
                "hotspot": {
                    "ssid": network_name(row["mac"]),
                    "password": hotspot_password(stand_key(row["mac"])),
                },
            }
            | {key: poll.get(key) for key in REPORTED}
        )
    stands.sort(key=lambda s: (not s["problem"], s["number"] is None, s["number"] or 0))
    return stands
