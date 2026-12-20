"""One boot-bound firmware download and trial."""

from . import device_test, firmware, shows, stands
from .checks import is_count, is_int
from stand_name import friendly_name

WITHDRAWABLE = ("offered", "downloading", "verified")
SWITCH_TTL = 5_000_000
# Allow for the stand and Manager's monotonic clocks running at different rates.
SWITCH_MARGIN = 50_000
SWITCH_WINDOW = 75_000_000

SCHEMA = """
CREATE TABLE IF NOT EXISTS firmware_download (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    mac TEXT NOT NULL, boot TEXT NOT NULL, poll_counter INTEGER NOT NULL,
    sha256 TEXT NOT NULL REFERENCES firmware_images,
    file TEXT REFERENCES firmware_files(sha256),
    revision INTEGER NOT NULL, state TEXT NOT NULL, offset INTEGER NOT NULL DEFAULT 0,
    range_counter INTEGER NOT NULL DEFAULT 0, error TEXT
);
CREATE TABLE IF NOT EXISTS firmware_trial (
    id INTEGER PRIMARY KEY REFERENCES firmware_download(id),
    authorized_at INTEGER NOT NULL, previous_hash TEXT NOT NULL,
    proof_boot TEXT, clock_epoch TEXT NOT NULL
);
"""


def latest(db):
    return db.execute("SELECT d.*, i.version, i.size, s.number FROM firmware_download d"
                      " JOIN firmware_images i USING (sha256) JOIN stands s USING (mac)"
                      " ORDER BY d.id DESC LIMIT 1").fetchone()


def previous_attempt(db, body):
    if not is_count(body.get("trial_id")):
        return None
    return db.execute("SELECT d.*, i.version, i.size, s.number FROM firmware_download d"
                      " JOIN firmware_images i USING (sha256) JOIN stands s USING (mac)"
                      " WHERE d.id = ? AND d.mac = ?", (body["trial_id"], body["mac"])).fetchone()


def exclusions(db, polls, row, image, now):
    poll = polls.get(row["mac"], {})
    current = shows.current_release(db)
    problems = []
    if not stands.seen(row["last_seen"], now):
        problems.append("Stand is not online.")
    if (type(poll.get("updater")) is not int or poll.get("updater") != 4 or
            type(poll.get("restore_rescue")) is not int or poll.get("restore_rescue") != 1):
        problems.append("USB bootstrap to firmware with selector recovery is required.")
    if (not isinstance(poll.get("firmware_sha256"), str)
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
    test = device_test.current(db)
    if test and test["mac"] == row["mac"]:
        problems.append("Stand has a device test.")
    if image and poll.get("firmware_sha256") == image:
        problems.append("Stand already runs this image.")
    return problems


def status(db, polls, now, image=None, deadline_now=None, clock_epoch=""):
    expire(db, now if deadline_now is None else deadline_now, clock_epoch)
    attempt = latest(db)
    isolation = db.execute("SELECT verification, note, recorded_at FROM firmware_isolation WHERE attempt = ?",
                           (attempt["id"],)).fetchone() if attempt else None
    return {
        "attempt": dict(attempt) | {"name": friendly_name(attempt["mac"])} | (dict(isolation) if isolation else {}) if attempt else None,
        "isolation_history": [dict(record) for record in db.execute(
            "SELECT i.*, d.mac, d.sha256, s.number FROM firmware_isolation i"
            " JOIN firmware_download d ON d.id = i.attempt JOIN stands s ON s.mac = d.mac ORDER BY i.attempt DESC")],
        "targets": [{"mac": row["mac"], "number": row["number"], "name": friendly_name(row["mac"]),
                     "trial_capable": (type(polls.get(row["mac"], {}).get("updater")) is int
                                       and polls[row["mac"]].get("updater") == 4
                                       and type(polls[row["mac"]].get("restore_rescue")) is int
                                       and polls[row["mac"]].get("restore_rescue") == 1),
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
    image_bytes = db.execute("SELECT image FROM firmware_files WHERE sha256 = ?", (image["sha256"],)).fetchone()[0]
    if not firmware.image_has_marker(image_bytes, firmware.RECOVERY_MARKER):
        raise stands.Refused("Firmware lacks recovery protocol 4; use a recovery-capable image.")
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
    if (attempt["file"] and attempt["state"] in WITHDRAWABLE and attempt["boot"] == body["boot_id"]
            and body["counter"] > attempt["poll_counter"]):
        result.update(sha256=attempt["sha256"], size=attempt["size"],
                      version=attempt["version"], revision=attempt["revision"],
                      url="/stand/v1/firmware/range")
    return result


def cancel(db, attempt, state="cancelled", error=None):
    db.execute("UPDATE firmware_download SET file = NULL, state = ?, error = ? WHERE id = ?",
               (state, error, attempt["id"]))


def report(db, body, now, deadline_now, clock_epoch):
    expire(db, deadline_now, clock_epoch)
    attempt = latest(db)
    prior = previous_attempt(db, body)
    if prior and attempt and prior["id"] != attempt["id"] and prior["state"] in ("approved", "rejected", "rolled_back", "withdrawn"):
        return trial_report(db, prior, body, deadline_now)
    if not attempt or attempt["mac"] != body["mac"]:
        return
    if attempt["state"] in ("rebooting", "confirming", "unknown", "awaiting_visual", "approved", "rejected", "rolled_back", "withdrawn"):
        return trial_report(db, attempt, body, deadline_now)
    if not attempt["file"]:
        return
    if attempt["boot"] != body["boot_id"]:
        cancel(db, attempt, "rebooted")
        return
    if (body.get("display") != "show" or body.get("playing") != attempt["revision"]
            or body.get("fallback") is not True or body.get("test_remaining") != 0):
        cancel(db, attempt, "ineligible")
        return
    if not is_count(body.get("download_id")) or body.get("download_id") != attempt["id"]:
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
        if state == "verified" and body.get("updater") == 4:
            row = db.execute("SELECT * FROM stands WHERE mac = ?", (body["mac"],)).fetchone()
            if not exclusions(db, {body["mac"]: body}, row, attempt["sha256"], now):
                db.execute("INSERT INTO firmware_trial(id, authorized_at, previous_hash, clock_epoch) VALUES (?, ?, ?, ?)",
                           (attempt["id"], deadline_now, body["firmware_sha256"], clock_epoch))
                db.execute("UPDATE firmware_download SET state = 'rebooting' WHERE id = ?", (attempt["id"],))


def switch_offer(db, body, now, deadline_now, clock_epoch):
    attempt = latest(db)
    if not attempt or attempt["state"] != "rebooting" or attempt["mac"] != body["mac"] or attempt["boot"] != body["boot_id"]:
        return None
    trial = db.execute("SELECT * FROM firmware_trial WHERE id = ?", (attempt["id"],)).fetchone()
    row = db.execute("SELECT * FROM stands WHERE mac = ?", (body["mac"],)).fetchone()
    elapsed = deadline_now - trial["authorized_at"]
    if (trial["clock_epoch"] != clock_epoch or not 0 <= elapsed < SWITCH_WINDOW - SWITCH_MARGIN
            or body.get("download_id") != attempt["id"] or body.get("download_state") != "verified"
            or body.get("download_offset") != attempt["size"]
            or body.get("firmware_sha256") != trial["previous_hash"]
            or exclusions(db, {body["mac"]: body}, row, attempt["sha256"], now)):
        return None
    return {"id": attempt["id"], "boot_id": attempt["boot"],
            "sha256": attempt["sha256"], "revision": attempt["revision"],
            "ttl": min(SWITCH_TTL, SWITCH_WINDOW - SWITCH_MARGIN - elapsed)}


def expire(db, now, clock_epoch):
    db.execute("UPDATE firmware_download SET state = 'unknown' WHERE id IN ("
               "SELECT d.id FROM firmware_download d JOIN firmware_trial t USING (id) WHERE "
               "d.state IN ('rebooting', 'confirming') AND "
               "(t.clock_epoch != ? OR ? < t.authorized_at OR "
               "(d.state = 'rebooting' AND ? - t.authorized_at >= 75000000) OR "
               "(d.state = 'confirming' AND ? - t.authorized_at >= 195000000)))",
               (clock_epoch, now, now, now))


def trial_report(db, attempt, body, now):
    trial = db.execute("SELECT * FROM firmware_trial WHERE id = ?", (attempt["id"],)).fetchone()
    if (not trial or not is_count(body.get("trial_id")) or body["trial_id"] != attempt["id"]
            or body.get("trial_previous_boot") != attempt["boot"]
            or body.get("trial_sha256") != attempt["sha256"]
            or not is_count(body.get("trial_revision")) or body["trial_revision"] != attempt["revision"]):
        return None
    boot = body["boot_id"]
    if (body.get("trial_state") == "rollback" and attempt["state"] in ("rebooting", "confirming", "unknown", "rolled_back", "withdrawn")
            and boot and boot != attempt["boot"] and body.get("firmware_sha256") == trial["previous_hash"]):
        if attempt["state"] not in ("rolled_back", "withdrawn"):
            cancel(db, attempt, "rolled_back", "The stand reported a local rollback.")
        return {"firmware_outcome_ack": {"id": attempt["id"], "sha256": attempt["sha256"],
                                         "previous_boot": attempt["boot"], "revision": attempt["revision"],
                                         "boot_id": boot, "state": "rollback"}}
    if (body.get("trial_state") == "confirmed" and attempt["state"] in ("confirming", "unknown", "awaiting_visual", "approved", "rejected", "withdrawn")
            and boot and boot != attempt["boot"]
            and trial["proof_boot"] and body.get("trial_boot") == trial["proof_boot"]
            and body.get("firmware_sha256") == attempt["sha256"] and body.get("firmware") == attempt["version"]):
        if attempt["state"] in ("confirming", "unknown"):
            queued = db.execute("SELECT 1 FROM firmware_rollout_target WHERE attempt = ?", (attempt["id"],)).fetchone()
            if queued:
                cancel(db, attempt, "approved")
            else:
                db.execute("UPDATE firmware_download SET state = 'awaiting_visual' WHERE id = ?", (attempt["id"],))
        return {"firmware_outcome_ack": {"id": attempt["id"], "sha256": attempt["sha256"],
                                         "previous_boot": attempt["boot"], "revision": attempt["revision"],
                                         "boot_id": boot, "state": "confirmed"}}
    if (body.get("trial_state") != "proof" or boot == attempt["boot"] or not boot
            or type(body.get("updater")) is not int or body.get("updater") != 4
            or type(body.get("restore_rescue")) is not int or body.get("restore_rescue") != 1
            or body.get("firmware_sha256") != attempt["sha256"] or body.get("firmware") != attempt["version"]
            or not is_count(body.get("playing")) or body.get("playing") != attempt["revision"]
            or body.get("display") != "show"):
        return None
    if attempt["state"] == "rebooting":
        if not 0 <= now - trial["authorized_at"] < 75_000_000:
            return None
        db.execute("UPDATE firmware_trial SET proof_boot = ? WHERE id = ?", (boot, attempt["id"]))
        db.execute("UPDATE firmware_download SET state = 'confirming' WHERE id = ?", (attempt["id"],))
    elif attempt["state"] != "confirming" or trial["proof_boot"] != boot:
        return None
    return {"firmware_confirm": {"id": attempt["id"], "mac": attempt["mac"], "previous_boot": attempt["boot"],
                                 "boot_id": boot, "sha256": attempt["sha256"], "revision": attempt["revision"]}}


def visual(db, body):
    attempt = latest(db)
    if (not isinstance(body, dict) or not is_count(body.get("id"))
            or not isinstance(body.get("sha256"), str) or type(body.get("approved")) is not bool):
        raise ValueError("Choose a rollout, image and visual decision.")
    if (not attempt or attempt["id"] != body["id"] or attempt["sha256"] != body["sha256"]
            or attempt["state"] != "awaiting_visual"):
        raise stands.Refused("This rollout is not awaiting that visual decision.")
    cancel(db, attempt, "approved" if body["approved"] else "rejected")


def range_data(db, body):
    attempt = latest(db)
    if not attempt or not attempt["file"] or attempt["state"] not in ("offered", "downloading"):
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
