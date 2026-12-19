"""One boot-bound firmware download, without authorizing a boot switch."""

from . import device_test, shows, stands
from .checks import is_count, is_int
from stand_name import friendly_name

SCHEMA = """
CREATE TABLE IF NOT EXISTS firmware_download (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    mac TEXT NOT NULL, boot TEXT NOT NULL, poll_counter INTEGER NOT NULL,
    sha256 TEXT NOT NULL REFERENCES firmware_images,
    file TEXT REFERENCES firmware_files(sha256),
    revision INTEGER NOT NULL, state TEXT NOT NULL, offset INTEGER NOT NULL DEFAULT 0,
    range_counter INTEGER NOT NULL DEFAULT 0, error TEXT
);
"""


def latest(db):
    return db.execute("SELECT d.*, i.version, i.size, s.number FROM firmware_download d"
                      " JOIN firmware_images i USING (sha256) JOIN stands s USING (mac)"
                      " ORDER BY d.id DESC LIMIT 1").fetchone()


def exclusions(db, polls, row, image, now):
    poll = polls.get(row["mac"], {})
    current = shows.current_release(db)
    problems = []
    if not stands.seen(row["last_seen"], now):
        problems.append("Stand is not online.")
    if (type(poll.get("updater")) is not int or poll.get("updater") != 1 or not isinstance(poll.get("firmware_sha256"), str)
            or len(poll["firmware_sha256"]) != 64
            or any(ch not in "0123456789abcdef" for ch in poll["firmware_sha256"])
            or poll.get("fallback") is not True
            or poll.get("display") not in ("show", "test", "identify", "setup", "offline")):
        problems.append("Stand does not report a compatible updater and viable fallback.")
    if not current or current["start_time"] > now:
        problems.append("No current release, or a release is pending.")
    elif row["playing_revision"] != current["revision"]:
        problems.append("Stand is not playing the current release.")
    if poll.get("display") != "show":
        problems.append("Stand is not displaying the show.")
    if poll.get("test_remaining") != 0:
        problems.append("Stand has a device test.")
    if poll.get("identify_seen") != row["identify"]:
        problems.append("Stand has an outstanding Identify request.")
    test = device_test.current(db, now)
    if test and test["mac"] == row["mac"]:
        problems.append("Stand has a device test.")
    if image and poll.get("firmware_sha256") == image:
        problems.append("Stand already runs this image.")
    return problems


def status(db, polls, now, image=None):
    attempt = latest(db)
    return {
        "attempt": dict(attempt) | {"name": friendly_name(attempt["mac"])} if attempt else None,
        "targets": [{"mac": row["mac"], "number": row["number"], "name": friendly_name(row["mac"]),
                     "reasons": exclusions(db, polls, row, image, now)}
                    for row in db.execute("SELECT * FROM stands WHERE number IS NOT NULL ORDER BY number")],
    }


def issue(db, polls, body, now):
    if not isinstance(body, dict) or not isinstance(body.get("mac"), str) or not isinstance(body.get("sha256"), str):
        raise ValueError("Choose a stand and firmware image.")
    image = db.execute("SELECT sha256 FROM firmware_files WHERE sha256 = ?", (body["sha256"],)).fetchone()
    row = db.execute("SELECT * FROM stands WHERE mac = ?", (body["mac"],)).fetchone()
    if not image or not row:
        raise ValueError("Choose a known stand and stored image.")
    attempt = latest(db)
    if attempt and attempt["file"]:
        raise stands.Refused("Withdraw the current download first.")
    reasons = exclusions(db, polls, row, image["sha256"], now)
    if reasons:
        raise stands.Refused(" ".join(reasons))
    poll = polls[row["mac"]]
    release = shows.current_release(db)
    db.execute("INSERT INTO firmware_download(mac, boot, poll_counter, sha256, file, revision, state)"
               " VALUES (?, ?, ?, ?, ?, ?, 'offered')",
               (row["mac"], poll["boot_id"], poll["counter"], image["sha256"],
                image["sha256"], release["revision"]))


def delivery(db, body):
    attempt = latest(db)
    if not attempt or attempt["mac"] != body["mac"]:
        return None
    result = {"id": attempt["id"], "boot_id": attempt["boot"]}
    if (attempt["file"] and attempt["boot"] == body["boot_id"]
            and body["counter"] > attempt["poll_counter"]):
        result.update(sha256=attempt["sha256"], size=attempt["size"],
                      version=attempt["version"], revision=attempt["revision"],
                      url="/stand/v1/firmware/range")
    return result


def cancel(db, attempt, state="cancelled", error=None):
    db.execute("UPDATE firmware_download SET file = NULL, state = ?, error = ? WHERE id = ?",
               (state, error, attempt["id"]))


def report(db, body):
    attempt = latest(db)
    if not attempt or not attempt["file"] or attempt["mac"] != body["mac"]:
        return
    if attempt["boot"] != body["boot_id"]:
        cancel(db, attempt, "rebooted")
        return
    if (body.get("display") != "show" or body.get("playing") != attempt["revision"]
            or body.get("fallback") is not True or body.get("test_remaining") != 0):
        cancel(db, attempt, "ineligible")
        return
    if body.get("download_id") != attempt["id"]:
        return
    offset, state = body.get("download_offset"), body.get("download_state")
    if not is_int(offset) or not attempt["offset"] <= offset <= attempt["size"]:
        return
    if state == "failed":
        error = body.get("download_error")
        db.execute("UPDATE firmware_download SET offset = ? WHERE id = ?", (offset, attempt["id"]))
        cancel(db, attempt, "failed", error[:160] if isinstance(error, str) else "Download failed")
    elif state in ("downloading", "verified") and (state != "verified" or offset == attempt["size"]):
        db.execute("UPDATE firmware_download SET offset = ?, state = ? WHERE id = ?",
                   (offset, state, attempt["id"]))


def range_data(db, body):
    attempt = latest(db)
    if not attempt or not attempt["file"] or attempt["state"] == "verified":
        return None
    if (body.get("mac") != attempt["mac"] or body.get("boot_id") != attempt["boot"]
            or not is_count(body.get("id")) or body.get("id") != attempt["id"]):
        return None
    counter, offset, length = body.get("counter"), body.get("offset"), body.get("length")
    if (not is_count(counter) or counter <= attempt["range_counter"] or not is_int(offset)
            or not is_int(length) or offset < 0 or length < 1 or length > 4096
            or offset + length > attempt["size"]):
        return None
    db.execute("UPDATE firmware_download SET range_counter = ? WHERE id = ?", (counter, attempt["id"]))
    return db.execute("SELECT substr(image, ?, ?) FROM firmware_files WHERE sha256 = ?",
                      (offset + 1, length, attempt["file"])).fetchone()[0]
