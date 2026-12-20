"""A fixed, visually approved sequence of firmware trials."""

from . import download, stands
from .checks import is_count
from .stand_name import friendly_name

ACTIVE_STATES = ("choosing", "running", "paused")
FAILED_ATTEMPTS = {
    "failed": "Download failed.",
    "ineligible": "The stand became ineligible during download.",
    "rebooted": "The stand rebooted before the update was authorized.",
    "rolled_back": "The stand returned to its previous firmware.",
    "unknown": "Update outcome is unknown.",
    "cancelled": "Download was withdrawn.",
}
ACCOUNTED_FAILURES = (FAILED_ATTEMPTS.keys() - {"unknown"}) | {"withdrawn"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS firmware_rollout (
    id INTEGER PRIMARY KEY REFERENCES firmware_download(id),
    sha256 TEXT NOT NULL REFERENCES firmware_images,
    file TEXT REFERENCES firmware_files(sha256),
    state TEXT NOT NULL, reason TEXT
);
CREATE TABLE IF NOT EXISTS firmware_rollout_target (
    rollout INTEGER NOT NULL REFERENCES firmware_rollout(id),
    position INTEGER NOT NULL, mac TEXT NOT NULL REFERENCES stands(mac),
    state TEXT NOT NULL, attempt INTEGER REFERENCES firmware_download(id),
    PRIMARY KEY (rollout, position), UNIQUE (rollout, mac)
);
CREATE TABLE IF NOT EXISTS firmware_rollout_attempt (
    rollout INTEGER NOT NULL, position INTEGER NOT NULL,
    attempt INTEGER NOT NULL UNIQUE REFERENCES firmware_download(id),
    FOREIGN KEY (rollout, position) REFERENCES firmware_rollout_target(rollout, position)
);
CREATE TABLE IF NOT EXISTS firmware_isolation (
    attempt INTEGER PRIMARY KEY REFERENCES firmware_download(id),
    verification TEXT NOT NULL, note TEXT NOT NULL, recorded_at INTEGER NOT NULL
);
"""


def current(db):
    return db.execute("SELECT * FROM firmware_rollout ORDER BY id DESC LIMIT 1").fetchone()


def isolate(db, polls, attempt, body, now):
    if (body.get("verification") not in ("powered_off", "isolated")
            or not isinstance(body.get("note"), str) or not 1 <= len(body["note"].strip()) <= 500):
        raise ValueError("Record power-off or isolation and how it was verified.")
    if not attempt or attempt["state"] != "unknown":
        raise stands.Refused("This attempt is not awaiting isolation verification.")
    if not db.execute("SELECT switch_isolation_ready()").fetchone()[0]:
        raise stands.Refused("Wait for the previous switch authorization to expire.")
    db.execute("INSERT INTO firmware_isolation VALUES (?, ?, ?, ?)",
               (attempt["id"], body["verification"], body["note"].strip(), now))
    download.cancel(db, attempt, "withdrawn", "Operator verified " + body["verification"].replace("_", " ") + ".")
    polls.pop(attempt["mac"], None)


def status(db, id=None):
    row = current(db) if id is None else db.execute("SELECT * FROM firmware_rollout WHERE id = ?", (id,)).fetchone()
    if not row:
        return None
    targets = []
    for target in db.execute("SELECT t.*, s.number, d.state AS attempt_state, d.offset, d.error, i.size"
                             " FROM firmware_rollout_target t JOIN stands s USING (mac)"
                             " LEFT JOIN firmware_download d ON d.id = t.attempt"
                             " LEFT JOIN firmware_images i ON i.sha256 = d.sha256"
                             " WHERE t.rollout = ? ORDER BY t.position", (row["id"],)):
        attempts = [dict(item) for item in db.execute(
            "SELECT d.id, d.state, d.offset, d.error, i.verification, i.note, i.recorded_at FROM firmware_rollout_attempt a"
            " JOIN firmware_download d ON d.id = a.attempt LEFT JOIN firmware_isolation i ON i.attempt = d.id"
            " WHERE a.rollout = ? AND a.position = ? ORDER BY d.id",
            (row["id"], target["position"]))]
        targets.append(dict(target) | {"name": friendly_name(target["mac"]), "attempts": attempts})
    first = db.execute("SELECT d.mac, d.state, d.error, s.number, i.version FROM firmware_download d"
                        " JOIN stands s USING (mac) JOIN firmware_images i USING (sha256) WHERE d.id = ?",
                        (row["id"],)).fetchone()
    reason = row["reason"]
    # Older installs saved the raw attempt code in the pause reason.
    for target in targets:
        state = target["attempt_state"]
        if target["state"] == "failed" and state in FAILED_ATTEMPTS and reason == f"Stand {state}.":
            reason = f"Stand {target['number']}: {FAILED_ATTEMPTS[state]}"
    recovery = recovery_target(db, row)
    return dict(row) | {
        "reason": reason, "active": row["state"] in ACTIVE_STATES, "targets": targets,
        "first": dict(first) | {"name": friendly_name(first["mac"])},
        "recovery": {"position": recovery["position"], "can_retry": recovery["attempt"] is not None} if recovery else None,
    }


def recovery_target(db, rollout):
    if rollout["state"] != "paused":
        return None
    target = db.execute("SELECT t.*, d.state AS attempt_state FROM firmware_rollout_target t"
                        " LEFT JOIN firmware_download d ON d.id = t.attempt"
                        " WHERE t.rollout = ? AND t.state IN ('active', 'failed')"
                        " ORDER BY t.position LIMIT 1", (rollout["id"],)).fetchone()
    if target:
        return target if target["state"] == "failed" and target["attempt_state"] in ACCOUNTED_FAILURES else None
    # A queued stand without an attempt can only be skipped.
    return db.execute("SELECT * FROM firmware_rollout_target"
                      " WHERE rollout = ? AND state = 'queued' ORDER BY position LIMIT 1",
                      (rollout["id"],)).fetchone()


def visual_decision(db, attempt, approved):
    db.execute("INSERT INTO firmware_rollout(id, sha256, file, state) VALUES (?, ?, ?, ?)",
               (attempt["id"], attempt["sha256"], attempt["sha256"] if approved else None,
                "choosing" if approved else "rejected"))


def start(db, polls, body, now):
    if not isinstance(body, dict) or not is_count(body.get("id")) or not isinstance(body.get("targets"), list):
        raise ValueError("Choose a rollout and fixed selection of stands.")
    rollout = current(db)
    if not rollout or rollout["id"] != body["id"] or rollout["state"] != "choosing":
        raise stands.Refused("This rollout is not awaiting a selection.")
    targets = body["targets"]
    if any(not isinstance(mac, str) for mac in targets) or len(set(targets)) != len(targets):
        raise ValueError("Choose each stand at most once.")
    first = db.execute("SELECT mac FROM firmware_download WHERE id = ?", (rollout["id"],)).fetchone()[0]
    for position, mac in enumerate(targets, 1):
        row = db.execute("SELECT * FROM stands WHERE mac = ? AND number IS NOT NULL", (mac,)).fetchone()
        if not row or mac == first:
            raise stands.Refused("Choose remaining known stands.")
        reasons = download.exclusions(db, polls, row, rollout["sha256"], now)
        if reasons:
            raise stands.Refused(f"Stand {row['number']}: " + " ".join(reasons))
        db.execute("INSERT INTO firmware_rollout_target VALUES (?, ?, ?, 'queued', NULL)",
                   (rollout["id"], position, mac))
    db.execute("UPDATE firmware_rollout SET state = ?, file = ? WHERE id = ?",
               ("running" if targets else "complete", rollout["file"] if targets else None, rollout["id"]))
    advance(db, polls, now)


def advance(db, polls, now):
    rollout = current(db)
    if not rollout or rollout["state"] not in ("running", "paused", "stopped"):
        return
    target = db.execute("SELECT * FROM firmware_rollout_target WHERE rollout = ? AND state IN ('active', 'failed')",
                        (rollout["id"],)).fetchone()
    if target:
        attempt = db.execute("SELECT d.*, s.number FROM firmware_download d JOIN stands s USING (mac)"
                             " WHERE d.id = ?", (target["attempt"],)).fetchone()
        if attempt["state"] == "approved":
            db.execute("UPDATE firmware_rollout_target SET state = 'complete' WHERE rollout = ? AND position = ?",
                       (rollout["id"], target["position"]))
        elif attempt["state"] in FAILED_ATTEMPTS:
            db.execute("UPDATE firmware_rollout_target SET state = 'failed' WHERE rollout = ? AND position = ?",
                       (rollout["id"], target["position"]))
            if rollout["state"] == "running":
                db.execute("UPDATE firmware_rollout SET state = 'paused', reason = ? WHERE id = ?",
                           (f"Stand {attempt['number']}: {FAILED_ATTEMPTS[attempt['state']]}", rollout["id"]))
                return
        else:
            return
    if rollout["state"] != "running":
        return
    target = db.execute("SELECT * FROM firmware_rollout_target WHERE rollout = ? AND state = 'queued' ORDER BY position LIMIT 1",
                        (rollout["id"],)).fetchone()
    if not target:
        db.execute("UPDATE firmware_rollout SET state = 'complete', file = NULL WHERE id = ?", (rollout["id"],))
        return
    try:
        download.issue(db, polls, {"mac": target["mac"], "sha256": rollout["sha256"]}, now)
    except stands.Refused as error:
        number = db.execute("SELECT number FROM stands WHERE mac = ?", (target["mac"],)).fetchone()[0]
        db.execute("UPDATE firmware_rollout SET state = 'paused', reason = ? WHERE id = ?",
                   (f"Stand {number}: {error}", rollout["id"]))
        return
    attempt = download.latest(db)
    db.execute("INSERT INTO firmware_rollout_attempt VALUES (?, ?, ?)",
               (rollout["id"], target["position"], attempt["id"]))
    db.execute("UPDATE firmware_rollout_target SET state = 'active', attempt = ? WHERE rollout = ? AND position = ?",
               (attempt["id"], rollout["id"], target["position"]))


def action(db, polls, body, now):
    if not isinstance(body, dict) or not is_count(body.get("id")) or body.get("action") not in ("pause", "resume", "stop", "skip", "retry", "isolate"):
        raise ValueError("Choose a rollout and action.")
    row = current(db)
    if not row or row["id"] != body["id"] or (row["state"] not in ACTIVE_STATES
            and not (row["state"] == "stopped" and body["action"] == "isolate")):
        raise stands.Refused("This rollout is not active.")
    action = body["action"]
    if action == "resume":
        if row["state"] != "paused" or db.execute("SELECT 1 FROM firmware_rollout_target WHERE rollout = ? AND state = 'failed'", (row["id"],)).fetchone():
            raise stands.Refused("This rollout needs recovery before resuming.")
        db.execute("UPDATE firmware_rollout SET state = 'running', reason = NULL WHERE id = ?", (row["id"],))
        advance(db, polls, now)
    elif action == "isolate":
        if not is_count(body.get("attempt")):
            raise ValueError("Choose an attempt.")
        target = db.execute("SELECT d.* FROM firmware_rollout_target t JOIN firmware_download d ON d.id = t.attempt"
                            " WHERE t.rollout = ? AND t.state = 'failed' AND d.id = ? AND d.state = 'unknown'",
                            (row["id"], body["attempt"])).fetchone()
        if row["state"] not in ("paused", "stopped") or not target:
            raise stands.Refused("This attempt is not awaiting isolation verification.")
        isolate(db, polls, target, body, now)
    elif action in ("skip", "retry"):
        target = recovery_target(db, row)
        if (not target or (action == "retry" and target["attempt"] is None)
                or not is_count(body.get("position")) or body.get("position") != target["position"]
                or (target["attempt"] is not None and not is_count(body.get("attempt"))) or body.get("attempt") != target["attempt"]):
            raise stands.Refused("The stand's outcome must be accounted for before recovery.")
        if action == "retry":
            db.execute("UPDATE firmware_rollout_target SET state = 'queued', attempt = NULL WHERE rollout = ? AND position = ?",
                       (row["id"], target["position"]))
        else:
            db.execute("UPDATE firmware_rollout_target SET state = 'skipped' WHERE rollout = ? AND position = ?",
                       (row["id"], target["position"]))
    elif action == "pause":
        if row["state"] != "running":
            raise stands.Refused("This rollout is not running.")
        db.execute("UPDATE firmware_rollout SET state = 'paused', reason = 'Paused by operator.' WHERE id = ?", (row["id"],))
    else:
        attempt = download.latest(db)
        if attempt and attempt["file"] and attempt["state"] in download.WITHDRAWABLE:
            download.cancel(db, attempt)
        db.execute("UPDATE firmware_rollout SET state = 'stopped', file = NULL, reason = 'Stopped by operator.' WHERE id = ?", (row["id"],))
        advance(db, polls, now)


def show_approved(db):
    row = current(db)
    if row and row["state"] in ("running", "paused"):
        db.execute("UPDATE firmware_rollout SET state = 'paused', reason = 'Show approval takes priority.' WHERE id = ?", (row["id"],))
        target = db.execute("SELECT * FROM firmware_rollout_target WHERE rollout = ? AND state = 'active'", (row["id"],)).fetchone()
        if target:
            attempt = db.execute("SELECT * FROM firmware_download WHERE id = ?", (target["attempt"],)).fetchone()
            if attempt["state"] in download.WITHDRAWABLE:
                download.cancel(db, attempt)
                db.execute("UPDATE firmware_rollout_target SET state = 'queued', attempt = NULL WHERE rollout = ? AND position = ?", (row["id"], target["position"]))
