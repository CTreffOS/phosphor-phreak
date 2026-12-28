import base64
import hmac
import json
import os
import sqlite3
import subprocess
import time
import uuid
from contextlib import contextmanager
from functools import wraps
from pathlib import Path

from starlette.applications import Starlette
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import device_test, download, firmware, floorplan, rollout, shows, stands
from .checks import is_count, is_int
from .presets import PRESETS
from .show import MAC

STATIC = Path(__file__).parent / "static"
FONTS = Path(__file__).parent / "fonts"
ICON = Path(__file__).with_name("phosphor-phreak.svg")


def now_us():
    return time.time_ns() // 1000


def deadline_clock_us():
    # CLOCK_BOOTTIME includes host suspension; macOS has no such clock id.
    clock_id = getattr(time, "CLOCK_BOOTTIME", getattr(time, "CLOCK_MONOTONIC", None))
    if clock_id is None:
        return time.monotonic_ns() // 1000
    return time.clock_gettime_ns(clock_id) // 1000


def host_boot_id():
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except OSError:
        pass
    for key in ("kern.bootsessionuuid", "kern.boottime"):
        try:
            value = subprocess.check_output(
                ["sysctl", "-n", key], text=True, stderr=subprocess.DEVNULL
            ).strip()
        except (OSError, subprocess.CalledProcessError):
            continue
        if value:
            return value
    return str(uuid.uuid4())


def database_path():
    return os.environ.get("MANAGER_DATABASE", "/data/manager.sqlite3")


def fleet_key_path():
    return os.environ.get("MANAGER_FLEET_KEY", "/run/secrets/fleet_key")


def read_fleet_key(path):
    key = bytes.fromhex(Path(path).read_text().strip())
    if len(key) != 32:
        raise ValueError(f"{path}: expected a 32-byte fleet key in hex.")
    return key


def open_database(path):
    db = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA foreign_keys=ON")
    db.execute(floorplan.SCHEMA)
    db.executescript(stands.SCHEMA + shows.SCHEMA + firmware.SCHEMA + device_test.SCHEMA + download.SCHEMA + rollout.SCHEMA)
    if not any(row["name"] == "adjustment" for row in db.execute("PRAGMA table_info(stands)")):
        db.execute("ALTER TABLE stands ADD COLUMN adjustment INTEGER NOT NULL DEFAULT 100"
                   " CHECK (adjustment BETWEEN 0 AND 100)")
    if not any(row["name"] == "top_edge" for row in db.execute("PRAGMA table_info(draft)")):
        db.execute("ALTER TABLE draft ADD COLUMN top_edge TEXT NOT NULL DEFAULT ''")
    if not any(row["name"] == "clock_epoch" for row in db.execute("PRAGMA table_info(firmware_trial)")):
        db.execute("ALTER TABLE firmware_trial ADD COLUMN clock_epoch TEXT NOT NULL DEFAULT ''")
    columns = {row["name"] for row in db.execute("PRAGMA table_info(device_test)")}
    if "clock_epoch" not in columns:
        db.execute("ALTER TABLE device_test ADD COLUMN clock_epoch TEXT NOT NULL DEFAULT ''")
    if "clock_origin" not in columns:
        db.execute("ALTER TABLE device_test ADD COLUMN clock_origin INTEGER NOT NULL DEFAULT 0")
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


def operator_change(handler, *, upload_limit=0):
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
            if upload_limit:
                # Bound even chunked uploads before decoding JSON/base64.
                raw = bytearray()
                async for chunk in request.stream():
                    if len(raw) + len(chunk) > upload_limit * 4 // 3 + 1024:
                        return JSONResponse({"error": "Upload exceeds the 3 MiB limit."}, status_code=413)
                    raw.extend(chunk)
            else:
                raw = await request.body()
            body = json.loads(raw)
        except (ValueError, RecursionError):
            return JSONResponse({"error": "Send valid JSON."}, status_code=400)
        return await handler(request, body)

    return checked


def malformed():
    return JSONResponse({"error": "malformed poll"}, status_code=400)


def refused():
    return JSONResponse({"error": "refused"}, status_code=403)


def create_app(database=None, fleet_key_file=None, clock=None, deadline_clock=None):
    """The Manager app; `clock` gives Manager time in Unix µs (tests set it)."""
    manager_now = clock or now_us
    deadline_now = deadline_clock or clock or deadline_clock_us
    clock_epoch = "injected-clock" if clock else host_boot_id()
    database = database or database_path()
    fleet_key = read_fleet_key(fleet_key_file or fleet_key_path())
    firmware_key = firmware.public_key(os.environ.get(
        "MANAGER_FIRMWARE_PUBLIC_KEY", "/run/secrets/firmware_public.pem"
    ))
    try:
        upload_token = Path(os.environ.get(
            "MANAGER_FIRMWARE_UPLOAD_TOKEN_FILE", "/run/secrets/firmware_upload_token"
        )).read_bytes()
        upload_token = upload_token.removesuffix(b"\r\n" if upload_token.endswith(b"\r\n") else b"\n")
    except OSError:
        upload_token = b""
    if not 32 <= len(upload_token) <= 256 or any(c < 33 or c > 126 for c in upload_token):
        upload_token = b""
    db = open_database(database)
    db.create_function("device_test_clock", 0, deadline_now)
    db.create_function("device_test_epoch", 0, lambda: clock_epoch)
    # A previous host epoch may have sent a switch just before reboot.  Wait
    # out its maximum transit-charged lifetime before allowing isolation.
    uncertain_switch = db.execute(
        "SELECT 1 FROM firmware_download d JOIN firmware_trial t USING(id)"
        " WHERE d.state IN ('rebooting', 'confirming', 'unknown') AND t.clock_epoch != ? LIMIT 1",
        (clock_epoch,),
    ).fetchone()
    isolation_after = deadline_now() + download.SWITCH_TTL + download.SWITCH_MARGIN if uncertain_switch else 0
    db.create_function("switch_isolation_ready", 0, lambda: deadline_now() >= isolation_after)
    # Outstanding unswitched work must be explicitly started again after restart.
    db.execute("UPDATE firmware_download SET state = 'cancelled', file = NULL WHERE file IS NOT NULL"
               " AND state IN (?, ?, ?)", download.WITHDRAWABLE)
    db.execute("UPDATE firmware_rollout SET state = 'paused', reason = 'Manager restarted; resume manually.' WHERE state = 'running'")
    # Highest counter seen per (MAC, boot ID); in memory only, by design.
    counters = {}
    # The latest full poll per stand, by MAC.
    polls = {}
    # When each known stand's latest poll was refused, by MAC.
    refusals = {}

    def stand_key(mac):
        return hmac.digest(fleet_key, mac.encode("ascii"), "sha256")

    def record_refusal(mac, t2):
        # Only known stands, so strangers can't grow this.
        if db.execute("SELECT 1 FROM stands WHERE mac = ?", (mac,)).fetchone():
            refusals[mac] = t2
        return refused()

    async def poll(request):
        t2 = manager_now()
        deadline = deadline_now()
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
            return record_refusal(mac, t2)
        boot_id, counter = body.get("boot_id"), body.get("counter")
        if not isinstance(boot_id, str) or not is_int(counter):
            return malformed()
        if counter <= counters.get((mac, boot_id), -1):
            return record_refusal(mac, t2)
        counters[mac, boot_id] = counter
        polls[mac] = body
        with transaction(db):
            number = stands.stand_number(db, mac, body.get("stand_number"))
            stands.save_status(db, mac, body, t2)
            identify, adjustment = db.execute(
                "SELECT identify, adjustment FROM stands WHERE mac = ?", (mac,)
            ).fetchone()
            shows.note_revisions(db, body.get("stored_revision"), body.get("playing"))
            release = shows.delivery(db, body.get("stored_revision"))
            test = device_test.delivery(db, body, t2)
            firmware_answer = download.report(db, body, t2, deadline, clock_epoch)
            rollout.advance(db, polls, t2)
            offered_firmware = download.delivery(db, body)
            switch_firmware = download.switch_offer(db, body, t2, deadline, clock_epoch)
        answer = {"stand_number": number, "identify": identify}
        if test:
            answer["device_test"] = test
        if offered_firmware:
            answer["firmware_download"] = offered_firmware
        if switch_firmware:
            answer["firmware_switch"] = switch_firmware
        if firmware_answer:
            answer.update(firmware_answer)
        if stands.valid_level(body.get("level")):
            answer["level"] = stands.effective_brightness(stands.brightness(db), adjustment)
        if release:
            answer["release"] = release
        return JSONResponse({"t2": t2, "t3": manager_now()} | answer)

    async def firmware_range(request):
        raw = await request.body()
        try:
            body = json.loads(raw)
            mac = body["mac"]
        except (ValueError, KeyError, TypeError, RecursionError):
            return malformed()
        if not isinstance(mac, str) or not MAC.fullmatch(mac):
            return malformed()
        signature = request.headers.get("X-Stand-Signature", "").lower()
        expected = hmac.digest(stand_key(mac), raw, "sha256").hex()
        if not hmac.compare_digest(signature.encode(), expected.encode()):
            return refused()
        with transaction(db):
            data = download.range_data(db, body)
        return Response(data, media_type="application/octet-stream") if data is not None else refused()

    async def get_test(request):
        return JSONResponse(device_test.status(db, polls, manager_now()))

    @operator_change
    async def post_test(request, body):
        try:
            with transaction(db):
                device_test.issue(db, polls, body, manager_now())
        except ValueError as e:
            return JSONResponse({"error": str(e)}, status_code=400)
        except stands.Refused as e:
            return JSONResponse({"error": str(e)}, status_code=409)
        return await get_test(request)

    @operator_change
    async def end_test(request, body):
        if not isinstance(body, dict) or not is_count(body.get("id")):
            return JSONResponse({"error": "Choose a device test."}, status_code=400)
        db.execute("UPDATE device_test SET ending = 1 WHERE id = ?", (body["id"],))
        return await get_test(request)

    async def get_presets(request):
        return JSONResponse(PRESETS)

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

    @operator_change
    async def post_preview(request, body):
        try:
            pp01 = shows.preview(body)
        except ValueError as e:
            return JSONResponse({"error": str(e)}, status_code=400)
        return Response(pp01, media_type="application/octet-stream")

    async def get_review(request):
        return JSONResponse(shows.review(db, manager_now()))

    @operator_change
    async def post_restore_review(request, body):
        source = body.get("restore") if isinstance(body, dict) else None
        status, answer = shows.restore_review(db, source, manager_now())
        return JSONResponse(answer, status_code=status)

    @operator_change
    async def post_approve(request, body):
        version = body.get("version") if isinstance(body, dict) else None
        with transaction(db):
            if isinstance(body, dict) and "restore" in body:
                status, answer = shows.approve_restore(db, body, manager_now())
            elif is_count(version):
                status, answer = shows.approve(db, version, manager_now())
            else:
                return JSONResponse({"error": "Send the draft version."}, status_code=400)
            attempt = download.latest(db)
            if status == 200:
                rollout.show_approved(db)
            if status == 200 and attempt and attempt["file"] and attempt["state"] in download.WITHDRAWABLE:
                download.cancel(db, attempt)
        return JSONResponse(answer, status_code=status)

    @operator_change
    async def post_provision(request, body):
        if not isinstance(body, dict):
            body = {}
        mac, number, replace = body.get("mac"), body.get("number"), body.get("replace", False)
        if (
            not isinstance(mac, str)
            or not MAC.fullmatch(mac)
            or not (number is None or is_int(number) and 1 <= number <= stands.MAX_STAND_NUMBER)
            or not isinstance(replace, bool)
        ):
            return JSONResponse(
                {"error": "Send a MAC (12 lowercase hex digits), and optionally"
                 f" a stand number from 1 to {stands.MAX_STAND_NUMBER} and replace."},
                status_code=400,
            )
        try:
            with transaction(db):
                number = stands.provision(db, mac, number, replace)
        except stands.Refused as e:
            return JSONResponse({"error": str(e)}, status_code=409)
        return JSONResponse(
            {"number": number, "key": stand_key(mac).hex()},
            headers={"Cache-Control": "no-store"},
        )

    async def get_stands(request):
        now = manager_now()
        listed = stands.listing(db, polls, refusals, now, stand_key)
        return JSONResponse({"now": now, "stands": listed, "brightness": stands.brightness(db)})

    @operator_change
    async def post_brightness(request, body):
        level = body.get("brightness") if isinstance(body, dict) else None
        if not stands.valid_level(level):
            return JSONResponse({"error": "Send an integer from 0 to 100."}, status_code=400)
        db.execute("UPDATE fleet SET brightness = ?", (level,))
        return JSONResponse({"brightness": level})

    @operator_change
    async def post_adjustment(request, body):
        adjustment = body.get("adjustment") if isinstance(body, dict) else None
        if not stands.valid_level(adjustment):
            return JSONResponse({"error": "Send an integer from 0 to 100."}, status_code=400)
        changed = db.execute("UPDATE stands SET adjustment = ? WHERE mac = ?",
                             (adjustment, request.path_params["mac"]))
        if not changed.rowcount:
            return JSONResponse({"error": "No such stand."}, status_code=404)
        return JSONResponse({"adjustment": adjustment})

    @operator_change
    async def post_identify(request, body):
        with transaction(db):
            counter = stands.identify(db, request.path_params["mac"])
            attempt = download.latest(db)
            if attempt and attempt["file"] and attempt["state"] in download.WITHDRAWABLE and attempt["mac"] == request.path_params["mac"]:
                download.cancel(db, attempt)
        if counter is None:
            return JSONResponse({"error": "No such stand."}, status_code=404)
        return JSONResponse({"identify": counter})

    async def get_live(request):
        return JSONResponse(shows.live(db, manager_now()))

    async def public_live(request):
        return JSONResponse(shows.public_live(db, manager_now()), headers={"Cache-Control": "no-store"})

    async def public_map(request):
        return floorplan.read(db, request)

    async def post_map(request, body):
        return await floorplan.update(db, body)

    async def get_status(request):
        return JSONResponse(shows.status(db, manager_now()))

    async def get_releases(request):
        return JSONResponse(shows.history(db))

    async def get_firmware(request):
        return JSONResponse(firmware.listing(db))

    async def get_firmware_image(request):
        # For a USB setup or USB upgrade in the operator's browser (ADR 0004).
        data = firmware.image(db, request.path_params["sha256"])
        if data is None:
            return JSONResponse({"error": "No such image."}, status_code=404)
        return Response(data, media_type="application/octet-stream")

    async def get_bundle_file(request):
        data = firmware.bundle_file(db, request.path_params["sha256"], request.path_params["name"])
        if data is None:
            return JSONResponse({"error": "No such bundle file."}, status_code=404)
        if isinstance(data, dict):
            return JSONResponse(data)
        return Response(data, media_type="application/octet-stream")

    async def get_download(request):
        include_history = request.query_params.get("history") != "0"
        with transaction(db):
            result = download.status(db, polls, manager_now(), request.query_params.get("sha256"),
                                     deadline_now(), clock_epoch, include_history=include_history)
            rollout.advance(db, polls, manager_now())
            result["rollout"] = rollout.status(db)
            result["history"] = [rollout.status(db, row["id"]) for row in
                                 db.execute("SELECT id FROM firmware_rollout ORDER BY id DESC")] if include_history else []
        return JSONResponse(result)

    @operator_change
    async def post_download(request, body):
        try:
            with transaction(db):
                active = rollout.current(db)
                if active and active["state"] in rollout.ACTIVE_STATES:
                    raise stands.Refused("Finish or stop the current rollout first.")
                download.issue(db, polls, body, manager_now())
        except ValueError as e:
            return JSONResponse({"error": str(e)}, status_code=400)
        except stands.Refused as e:
            return JSONResponse({"error": str(e)}, status_code=409)
        return await get_download(request)

    @operator_change
    async def cancel_download(request, body):
        attempt = download.latest(db)
        if not isinstance(body, dict) or not attempt or not is_count(body.get("id")) or body["id"] != attempt["id"]:
            return JSONResponse({"error": "Choose the current download."}, status_code=400)
        if attempt["state"] not in download.WITHDRAWABLE:
            return JSONResponse({"error": "An authorized reboot cannot be withdrawn."}, status_code=409)
        download.cancel(db, attempt)
        return await get_download(request)

    @operator_change
    async def isolate_download(request, body):
        try:
            if not isinstance(body, dict) or not is_count(body.get("id")):
                raise ValueError("Choose an attempt.")
            with transaction(db):
                attempt = download.latest(db)
                linked = db.execute("SELECT 1 FROM firmware_rollout_target WHERE attempt = ?", (body["id"],)).fetchone()
                if not attempt or attempt["id"] != body["id"] or linked:
                    raise stands.Refused("Choose the unresolved first stand attempt.")
                rollout.isolate(db, polls, attempt, body, manager_now())
        except ValueError as e:
            return JSONResponse({"error": str(e)}, status_code=400)
        except stands.Refused as e:
            return JSONResponse({"error": str(e)}, status_code=409)
        return await get_download(request)

    @operator_change
    async def visual_firmware(request, body):
        try:
            with transaction(db):
                attempt = download.latest(db)
                download.visual(db, body)
                rollout.visual_decision(db, attempt, body["approved"])
        except ValueError as e:
            return JSONResponse({"error": str(e)}, status_code=400)
        except stands.Refused as e:
            return JSONResponse({"error": str(e)}, status_code=409)
        return await get_download(request)

    @operator_change
    async def start_rollout(request, body):
        try:
            with transaction(db):
                rollout.start(db, polls, body, manager_now())
        except ValueError as e:
            return JSONResponse({"error": str(e)}, status_code=400)
        except stands.Refused as e:
            return JSONResponse({"error": str(e)}, status_code=409)
        return await get_download(request)

    @operator_change
    async def control_rollout(request, body):
        try:
            with transaction(db):
                rollout.action(db, polls, body, manager_now())
        except ValueError as e:
            return JSONResponse({"error": str(e)}, status_code=400)
        except stands.Refused as e:
            return JSONResponse({"error": str(e)}, status_code=409)
        return await get_download(request)

    async def post_firmware(request, body):
        try:
            with transaction(db):
                identity, added = firmware.upload(db, body, firmware_key)
        except ValueError as e:
            return JSONResponse({"error": str(e)}, status_code=400)
        return JSONResponse(identity, status_code=201 if added else 200)

    async def ci_firmware(request):
        authorization = request.headers.get("Authorization", "").encode()
        if not upload_token or not hmac.compare_digest(authorization, b"Bearer " + upload_token):
            return JSONResponse({"error": "Invalid firmware upload credential."}, status_code=401)
        if request.headers.get("Content-Type", "").split(";")[0].strip() != "application/zip":
            return JSONResponse({"error": "Send a signed firmware bundle as application/zip."}, status_code=415)
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > firmware.MAX_BUNDLE_SIZE:
                return JSONResponse({"error": "Firmware bundle exceeds the 3 MiB limit."}, status_code=413)
            data.extend(chunk)
        return await post_firmware(request, {"bundle": base64.b64encode(data).decode()})

    @operator_change
    async def delete_firmware(request, body):
        digest = request.path_params["sha256"]
        try:
            deleted = db.execute("DELETE FROM firmware_files WHERE sha256 = ?", (digest,))
        except sqlite3.IntegrityError:
            return JSONResponse({"error": "Image in use by a rollout."}, status_code=409)
        if not deleted.rowcount:
            return JSONResponse({"error": "No such image."}, status_code=404)
        return JSONResponse({"deleted": digest})

    async def page(request):
        page = STATIC / "ui" / ("live.html" if request.url.path == "/" else "index.html")
        if not page.exists():
            return Response("Manager UI unavailable. Build manager/frontend first.", status_code=503)
        return FileResponse(page, headers={"Cache-Control": "no-cache"})

    async def favicon(request):
        return FileResponse(ICON, media_type="image/svg+xml")

    app = Starlette(
        routes=[
            Route("/", page, methods=["GET"]),
            Route("/admin", page, methods=["GET"]),
            Route("/api/public/live", public_live, methods=["GET"]),
            Route("/api/public/map", public_map, methods=["GET"]),
            Route("/api/map", operator_change(post_map, upload_limit=floorplan.MAX_SIZE), methods=["POST"]),
            Route("/favicon.svg", favicon, methods=["GET"]),
            Mount("/static", StaticFiles(directory=STATIC), name="static"),
            Mount("/fonts", StaticFiles(directory=FONTS), name="fonts"),
            Route("/stand/v1/poll", poll, methods=["POST"]),
            Route("/stand/v1/firmware/range", firmware_range, methods=["POST"]),
            Route("/api/ci/firmware-bundles", ci_firmware, methods=["POST"]),
            Route("/api/device-test", get_test, methods=["GET"]),
            Route("/api/device-test", post_test, methods=["POST"]),
            Route("/api/device-test/end", end_test, methods=["POST"]),
            Route("/api/draft", get_draft, methods=["GET"]),
            Route("/api/draft", put_draft, methods=["PUT"]),
            Route("/api/draft/reset", post_reset, methods=["POST"]),
            Route("/api/presets", get_presets, methods=["GET"]),
            Route("/api/preview", post_preview, methods=["POST"]),
            Route("/api/release/review", get_review, methods=["GET"]),
            Route("/api/release/restore/review", post_restore_review, methods=["POST"]),
            Route("/api/release/approve", post_approve, methods=["POST"]),
            Route("/api/release/status", get_status, methods=["GET"]),
            Route("/api/live", get_live, methods=["GET"]),
            Route("/api/releases", get_releases, methods=["GET"]),
            Route("/api/stands", get_stands, methods=["GET"]),
            Route("/api/stands/brightness", post_brightness, methods=["POST"]),
            Route("/api/stands/{mac}/adjustment", post_adjustment, methods=["POST"]),
            Route("/api/stands/{mac}/identify", post_identify, methods=["POST"]),
            Route("/api/provision", post_provision, methods=["POST"]),
            Route("/api/firmware", get_firmware, methods=["GET"]),
            Route("/api/firmware/download", get_download, methods=["GET"]),
            Route("/api/firmware/download", post_download, methods=["POST"]),
            Route("/api/firmware/download/cancel", cancel_download, methods=["POST"]),
            Route("/api/firmware/download/isolate", isolate_download, methods=["POST"]),
            Route("/api/firmware/visual", visual_firmware, methods=["POST"]),
            Route("/api/firmware/rollout/start", start_rollout, methods=["POST"]),
            Route("/api/firmware/rollout/control", control_rollout, methods=["POST"]),
            Route("/api/firmware", operator_change(post_firmware, upload_limit=firmware.MAX_BUNDLE_SIZE), methods=["POST"]),
            Route("/api/firmware/{sha256}/bundle/{name}", get_bundle_file, methods=["GET"]),
            Route("/api/firmware/{sha256}", get_firmware_image, methods=["GET"]),
            Route("/api/firmware/{sha256}/delete", delete_firmware, methods=["POST"]),
        ]
    )

    async def scope_ci_credential(request, call_next):
        # Bearer credentials never substitute for operator or stand authentication,
        # even when reaching the app directly or alongside operator-change headers.
        if (request.headers.get("Authorization", "").lower().startswith("bearer ")
                and request.url.path != "/api/ci/firmware-bundles"):
            return refused()
        return await call_next(request)

    app.add_middleware(BaseHTTPMiddleware, dispatch=scope_ci_credential)
    return app
