import hmac
import json
import os
import sqlite3
import time
from contextlib import contextmanager
from functools import wraps
from pathlib import Path

from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

from show import MAC

from . import shows
from .checks import is_count, is_int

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


def read_fleet_key(path):
    key = bytes.fromhex(Path(path).read_text().strip())
    if len(key) != 32:
        raise ValueError(f"{path}: expected a 32-byte fleet key in hex.")
    return key


def open_database(path):
    db = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript(SCHEMA + shows.SCHEMA)
    return db


@contextmanager
def transaction(db):
    db.execute("BEGIN")
    try:
        yield
    except BaseException:
        db.execute("ROLLBACK")
        raise
    db.execute("COMMIT")


def operator_change(handler):
    """Accept an operator change only as JSON with `X-Manager: 1`.

    A cross-site form or fetch can't set the header without a preflight,
    which this app never answers with CORS headers.
    """

    @wraps(handler)
    async def checked(request):
        if request.headers.get("X-Manager") != "1":
            return JSONResponse({"error": "Send X-Manager: 1."}, status_code=403)
        if request.headers.get("Content-Type", "").split(";")[0].strip() != (
            "application/json"
        ):
            return JSONResponse({"error": "Send JSON."}, status_code=415)
        try:
            body = json.loads(await request.body())
        except (ValueError, RecursionError):
            return JSONResponse({"error": "Send valid JSON."}, status_code=400)
        return await handler(request, body)

    return checked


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


def malformed():
    return JSONResponse({"error": "malformed poll"}, status_code=400)


def refused():
    return JSONResponse({"error": "refused"}, status_code=403)


def create_app(database=None, fleet_key_file=None, clock=None):
    """The Manager app; `clock` gives Manager time in Unix µs (tests set it)."""
    manager_now = clock or now_us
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
        t2 = manager_now()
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
        with transaction(db):
            number = stand_number(db, mac, body.get("stand_number"))
            save_status(db, mac, body, t2)
            (identify,) = db.execute(
                "SELECT identify FROM stands WHERE mac = ?", (mac,)
            ).fetchone()
            shows.note_revisions(db, body.get("stored_revision"), body.get("playing"))
            release = shows.delivery(db, body.get("stored_revision"))
        polls[mac] = body
        answer = {"stand_number": number, "identify": identify}
        if release:
            answer["release"] = release
        return JSONResponse({"t2": t2, "t3": manager_now()} | answer)

    async def get_draft(request):
        return JSONResponse(shows.read_draft(db))

    @operator_change
    async def put_draft(request, body):
        try:
            with transaction(db):
                draft = shows.write_draft(db, body)
        except ValueError as e:
            return JSONResponse({"error": str(e)}, status_code=400)
        if draft is None:
            return JSONResponse(
                {"error": "The draft changed meanwhile.", "draft": shows.read_draft(db)},
                status_code=409,
            )
        return JSONResponse(draft)

    @operator_change
    async def post_reset(request, body):
        with transaction(db):
            draft = shows.reset_draft(db)
        if draft is None:
            return JSONResponse({"error": "There is no release yet."}, status_code=409)
        return JSONResponse(draft)

    async def get_review(request):
        return JSONResponse(shows.review(db, manager_now()))

    @operator_change
    async def post_approve(request, body):
        version = body.get("version") if isinstance(body, dict) else None
        if not is_count(version):
            return JSONResponse({"error": "Send the draft version."}, status_code=400)
        with transaction(db):
            status, answer = shows.approve(db, version, manager_now())
        return JSONResponse(answer, status_code=status)

    async def get_releases(request):
        return JSONResponse(shows.history(db))

    app = Starlette(
        routes=[
            Route("/stand/v1/poll", poll, methods=["POST"]),
            Route("/api/draft", get_draft, methods=["GET"]),
            Route("/api/draft", put_draft, methods=["PUT"]),
            Route("/api/draft/reset", post_reset, methods=["POST"]),
            Route("/api/release/review", get_review, methods=["GET"]),
            Route("/api/release/approve", post_approve, methods=["POST"]),
            Route("/api/releases", get_releases, methods=["GET"]),
        ]
    )
    app.state.polls = polls
    return app
