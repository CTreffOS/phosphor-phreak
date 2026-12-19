import hmac
import json
import os
import sqlite3
import time
from pathlib import Path

from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

from show import MAC

# The stand shows its number in at most 6 bits.
MAX_STAND_NUMBER = 63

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


def now_us():
    return time.time_ns() // 1000


def is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def read_fleet_key(path):
    key = bytes.fromhex(Path(path).read_text().strip())
    if len(key) != 32:
        raise ValueError(f"{path}: expected a 32-byte fleet key in hex.")
    return key


def open_database(path):
    db = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript(SCHEMA)
    return db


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
    db.execute(
        "INSERT INTO stands (mac, number, renumbered) VALUES (?, ?, ?)"
        " ON CONFLICT (mac) DO UPDATE"
        " SET number = excluded.number, renumbered = excluded.renumbered",
        (mac, number, int(not adoptable)),
    )
    return number


def save_status(db, mac, body, seen):
    def text(key):
        value = body.get(key)
        return value if isinstance(value, str) else None

    def revision(key):
        value = body.get(key)
        return value if is_int(value) else None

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


def malformed():
    return JSONResponse({"error": "malformed poll"}, status_code=400)


def refused():
    return JSONResponse({"error": "refused"}, status_code=403)


def create_app(database=None, fleet_key_file=None):
    database = database or os.environ.get("MANAGER_DATABASE", "/data/manager.sqlite3")
    fleet_key = read_fleet_key(
        fleet_key_file or os.environ.get("MANAGER_FLEET_KEY", "/run/secrets/fleet_key")
    )
    db = open_database(database)
    # Highest counter seen per (MAC, boot ID); in memory only, by design.
    counters = {}
    # The latest full poll per stand, by MAC.
    polls = {}

    def stand_key(mac):
        return hmac.digest(fleet_key, mac.encode("ascii"), "sha256")

    async def poll(request):
        t2 = now_us()
        raw = await request.body()
        try:
            body = json.loads(raw)
            mac = body["mac"]
        except (ValueError, TypeError, KeyError, RecursionError):
            return malformed()
        if not isinstance(mac, str) or not MAC.fullmatch(mac):
            return malformed()
        signature = request.headers.get("X-Stand-Signature", "").lower()
        expected = hmac.digest(stand_key(mac), raw, "sha256").hex()
        if not hmac.compare_digest(signature.encode(), expected.encode()):
            return refused()
        boot_id, counter = body.get("boot_id"), body.get("counter")
        if not isinstance(boot_id, str) or not is_int(counter):
            return malformed()
        if counter <= counters.get((mac, boot_id), -1):
            return refused()
        counters[mac, boot_id] = counter
        db.execute("BEGIN")
        try:
            number = stand_number(db, mac, body.get("stand_number"))
            save_status(db, mac, body, t2)
            (identify,) = db.execute(
                "SELECT identify FROM stands WHERE mac = ?", (mac,)
            ).fetchone()
        except BaseException:
            db.execute("ROLLBACK")
            raise
        db.execute("COMMIT")
        polls[mac] = body
        return JSONResponse(
            {"t2": t2, "t3": now_us(), "stand_number": number, "identify": identify}
        )

    app = Starlette(routes=[Route("/stand/v1/poll", poll, methods=["POST"])])
    app.state.polls = polls
    return app
