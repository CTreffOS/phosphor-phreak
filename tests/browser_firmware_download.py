#!/usr/bin/env python3
"""Synthetic browser fixture for download selection and progress (no hardware)."""
import hmac
import hashlib
import json
import os
import socket
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from browser_manager import admin_url

ROOT = Path(__file__).resolve().parents[1]
MAC, KEY = "a0b1c2d3e4f5", bytes(range(32))


def fixture_image():
    # A parseable synthetic image; the browser fixture does not test signatures.
    segment = (struct.pack("<I12x32s32s", 0xABCD5432, b"0.4.0", b"phosphor_phreak").ljust(256, b"\0") +
               b"PP-RECOVERY-PROTOCOL-4").ljust(4096 - 80, b"\0")
    header = struct.pack("<BBBBIB3xH9xBII", 0xE9, 1, 2, 0x20, 0x40380000, 0xEE,
                         5, 1, 0x3C000020, len(segment))
    checksum = 0xEF
    for byte in segment:
        checksum ^= byte
    body = header + segment + bytes(15) + bytes([checksum])
    return body + hashlib.sha256(body).digest() + bytes(4096)


def offer_image(page, sha):
    page.select_option("#download-image", sha)
    expect(page.locator("#download-start")).to_be_enabled()
    page.click("#download-start")
    expect(page.locator("#download-status")).to_contain_text("Offered")


def main():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    base = f"http://127.0.0.1:{port}"

    def request(path, method="GET", body=None, headers=None):
        raw = None if body is None else json.dumps(body).encode()
        hdr = {"Content-Type": "application/json", "X-Manager": "1"} | (headers or {})
        with urllib.request.urlopen(urllib.request.Request(base + path, data=raw, headers=hdr, method=method), timeout=5) as response:
            return json.load(response)

    counters = {}
    boot = "browser-boot"
    def poll(number=1, **fields):
        mac = MAC if number == 1 else f"a0b1c2d3e4{number:02x}"
        boot_id = boot if number == 1 else f"peer-{number}"
        counter_key = (mac, boot_id)
        counters[counter_key] = counters.get(counter_key, 0) + 1
        body = {"mac": mac, "stand_number": number, "boot_id": boot_id,
                "counter": counters[counter_key], "test_seen": 0, "test_remaining": 0,
                "identify_seen": 0, "updater": 4, "restore_rescue": 1, "firmware_sha256": "1" * 64,
                "fallback": True, "display": "show"} | fields
        raw = json.dumps(body).encode()
        key = hmac.digest(KEY, mac.encode(), "sha256")
        return request("/stand/v1/poll", "POST", body,
                       {"X-Stand-Signature": hmac.digest(key, raw, "sha256").hex()})

    def confirm_trial(offer, version, image_hash, new_boot, revision):
        nonlocal boot
        previous_boot, boot = boot, new_boot
        proof = {"playing": revision, "stored_revision": revision,
                 "firmware_sha256": image_hash, "firmware": version,
                 "trial_id": offer["id"], "trial_previous_boot": previous_boot,
                 "trial_sha256": image_hash, "trial_revision": revision, "trial_state": "proof"}
        assert poll(**proof)["firmware_confirm"]["id"] == offer["id"]
        outcome = poll(**(proof | {"trial_state": "confirmed", "trial_boot": boot}))
        assert outcome["firmware_outcome_ack"]["id"] == offer["id"]

    with tempfile.TemporaryDirectory(prefix="firmware-browser-") as temp:
        folder = Path(temp)
        (folder / "fleet-key").write_text(KEY.hex())
        env = os.environ | {"MANAGER_DATABASE": str(folder / "manager.sqlite3"),
                            "MANAGER_FLEET_KEY": str(folder / "fleet-key")}
        with (folder / "server.log").open("w+") as log:
            def start_manager():
                return subprocess.Popen([os.environ.get("MANAGER_PYTHON", sys.executable),
                    "-m", "uvicorn", "--factory", "manager.app:create_app", "--workers", "1",
                    "--host", "127.0.0.1", "--port", str(port)], cwd=ROOT, env=env,
                    stdout=log, stderr=subprocess.STDOUT)

            def wait_for_manager(server):
                for _ in range(100):
                    try:
                        return request("/api/draft")
                    except OSError:
                        if server.poll() is not None:
                            log.seek(0)
                            raise RuntimeError(log.read())
                        time.sleep(.1)
                raise RuntimeError("Manager failed to start")

            server = start_manager()
            try:
                draft = wait_for_manager(server)
                poll()
                poll(2)
                poll(3)
                draft["places"] = [{"number": n, "x": .2 * n, "y": .3, "active": True,
                                    "name": f"Test place {n}", "stand": n} for n in (1, 2, 3)]
                draft = request("/api/draft", "PUT", draft)
                release = request("/api/release/approve", "POST", {"version": draft["version"]})
                # Synthetic fixture: put the approved show in the past and seed an image.
                with sqlite3.connect(folder / "manager.sqlite3") as db:
                    db.execute("UPDATE releases SET start_time = ? WHERE revision = ?",
                               (int(time.time() * 1_000_000) - 1_000_000, release["revision"]))
                    db.execute("INSERT INTO firmware_images VALUES (?, ?, ?)", ("a" * 64, "browser-fixture", 8192))
                    db.execute("INSERT INTO firmware_files VALUES (?, ?)", ("a" * 64, fixture_image()))
                    db.execute("INSERT INTO firmware_images VALUES (?, ?, ?)", ("b" * 64, "browser-older", 8192))
                    db.execute("INSERT INTO firmware_files VALUES (?, ?)", ("b" * 64, fixture_image()))
                poll(playing=release["revision"], stored_revision=release["revision"])
                for n in (2, 3):
                    poll(n, playing=release["revision"], stored_revision=release["revision"])
                with sync_playwright() as pw:
                    browser = pw.chromium.launch(headless=True, args=["--no-sandbox"])
                    page = browser.new_page(viewport={"width": 390, "height": 844})
                    page.on("dialog", lambda dialog: dialog.accept())
                    page.route("**/static/usb/manifest.json", lambda route: route.fulfill(
                        json={"version": "fixture", "files": []}))
                    page.route("**/static/usb/esptool.js", lambda route: route.fulfill(
                        content_type="text/javascript", body="export class ESPLoader {} export class Transport {}"))
                    page.goto(admin_url(base, "stands"))
                    page.locator("#usb-setup > summary").click()
                    page.locator("#firmware-updates > summary").click()
                    page.locator("#firmware-library > summary").click()
                    page.wait_for_function("document.querySelector('#download-image').options.length === 2")
                    for panel in ("usb-setup", "firmware-library", "firmware-updates"):
                        section = page.locator(f"#{panel}")
                        if panel != "firmware-library":
                            section.get_by_text("Import a signed firmware bundle (.zip)", exact=True).click()
                        upload = section.locator(".image-upload")
                        submit = upload.get_by_role("button", name="Validate and upload")
                        expect(submit).to_be_disabled()
                        upload.locator("input").set_input_files(
                            {"name": "invalid.zip", "mimeType": "application/zip", "buffer": b"invalid"}
                        )
                        expect(submit).to_be_enabled()
                        submit.click()
                        expect(upload.get_by_role("status")).to_contain_text("Upload failed")
                        upload.locator("input").set_input_files([])
                        expect(submit).to_be_disabled()
                        expect(upload.get_by_role("status")).to_be_hidden()
                    offer_image(page, "a" * 64)
                    assert "browser-fixture" in page.locator("#download-image").inner_text()
                    assert "Stand 1" in page.locator("#download-stand").inner_text()
                    page.reload()
                    expect(page.locator("#download-cancel")).to_be_visible()
                    offer = poll(playing=release["revision"], stored_revision=release["revision"])["firmware_download"]
                    poll(playing=release["revision"], stored_revision=release["revision"],
                         download_id=offer["id"], download_offset=4096, download_state="downloading")
                    page.wait_for_function("document.querySelector('#download-status').textContent.includes('4096 / 8192')")
                    page.click("#download-cancel")
                    expect(page.locator("#download-status")).to_contain_text("Download withdrawn")
                    poll(playing=release["revision"], stored_revision=release["revision"])
                    offer_image(page, "a" * 64)
                    offer = poll(playing=release["revision"], stored_revision=release["revision"])["firmware_download"]
                    switch = poll(playing=release["revision"], stored_revision=release["revision"],
                                  download_id=offer["id"], download_offset=8192, download_state="verified")
                    assert switch["firmware_switch"]["id"] == offer["id"]
                    confirm_trial(offer, "browser-fixture", "a" * 64, "browser-new-boot", release["revision"])
                    page.reload()
                    expect(page.get_by_role("button", name="Approve lights")).to_be_visible(timeout=8000)
                    expect(page.locator("#download-status")).to_contain_text("Awaiting visual approval")
                    expect(page.locator(".update-steps [aria-current]")).to_have_text("Check lights")
                    expect(page.locator("#firmware-download")).to_be_hidden()
                    assert not page.locator("#firmware-library").evaluate("(library) => library.open")
                    page.click("#firmware-reject")
                    expect(page.locator("#download-status")).to_contain_text("Lights rejected")
                    assert "separate eligible signed rollout or USB" in page.locator("#download-status").inner_text()
                    poll(playing=release["revision"], stored_revision=release["revision"], firmware_sha256="a" * 64)
                    page.select_option("#download-image", "b" * 64)
                    page.wait_for_function("!document.querySelector('#download-stand').querySelector('[value=\"a0b1c2d3e4f5\"]').disabled")
                    page.select_option("#download-stand", MAC)
                    page.wait_for_function("!document.querySelector('#download-start').disabled")
                    page.click("#download-start")
                    expect(page.locator("#download-status")).to_contain_text("Offered")
                    offer = poll(playing=release["revision"], stored_revision=release["revision"],
                                 firmware_sha256="a" * 64)["firmware_download"]
                    switch = poll(playing=release["revision"], stored_revision=release["revision"],
                                  firmware_sha256="a" * 64, download_id=offer["id"],
                                  download_offset=8192, download_state="verified")
                    assert switch["firmware_switch"]["id"] == offer["id"]
                    confirm_trial(offer, "browser-older", "b" * 64, "browser-third-boot", release["revision"])
                    page.wait_for_function("!document.querySelector('#firmware-visual').hidden")
                    page.click("#firmware-approve")
                    expect(page.locator("#download-status")).to_contain_text("Lights approved")
                    expect(page.locator(".update-steps [aria-current]")).to_have_text("Rollout")
                    page.wait_for_function("!document.querySelector('#rollout-selection').hidden && document.querySelectorAll('#rollout-choices input:not(:disabled)').length === 2")
                    choices = page.locator("#rollout-choices input:not(:disabled)")
                    mac = choices.first.input_value()
                    first = page.locator(f'#rollout-choices input[value="{mac}"]')
                    first.check()

                    def exclude_first(route):
                        response = route.fetch()
                        data = response.json()
                        for target in data["targets"]:
                            if target["mac"] == mac:
                                target["reasons"] = ["Offline"]
                        route.fulfill(response=response, json=data)

                    page.route("**/download?*", exclude_first)
                    expect(first).to_be_disabled()
                    expect(first).not_to_be_checked()
                    page.unroute("**/download?*")
                    expect(first).to_be_enabled()
                    expect(first).not_to_be_checked()
                    page.click("#rollout-select-all")
                    assert page.locator("#rollout-choices input:checked").count() == 2
                    page.get_by_role("button", name="Clear selection").click()
                    expect(page.locator("#rollout-start")).to_be_disabled()
                    page.click("#rollout-select-all")
                    first.uncheck()
                    first.check()
                    page.click("#rollout-start")
                    expect(page.locator("#rollout-status")).to_contain_text("Running")
                    page.reload()
                    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible(timeout=8000)
                    assert not page.locator("#firmware-library").evaluate("(library) => library.open")
                    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
                    second = poll(2, playing=release["revision"], stored_revision=release["revision"])
                    third = poll(3, playing=release["revision"], stored_revision=release["revision"])
                    assert "firmware_download" in second and "firmware_download" not in third
                    assert "Stand 2" in page.locator("#rollout-queue").inner_text()
                    page.click("#rollout-pause")
                    expect(page.locator("#rollout-status")).to_contain_text("Paused")
                    poll(2, playing=release["revision"], stored_revision=release["revision"],
                              download_id=second["firmware_download"]["id"], download_offset=4096,
                              download_state="failed", download_error="write failed")
                    page.get_by_role("button", name="Retry Stand 2").wait_for()
                    server.terminate()
                    server.wait(timeout=10)
                    server = start_manager()
                    wait_for_manager(server)
                    page.reload()
                    expect(page.get_by_role("button", name="Retry Stand 2")).to_be_visible(timeout=8000)
                    assert not page.locator("#firmware-library").evaluate("(library) => library.open")
                    poll(2, playing=release["revision"], stored_revision=release["revision"])
                    poll(3, playing=release["revision"], stored_revision=release["revision"])
                    page.get_by_role("button", name="Retry Stand 2").click()
                    expect(page.locator("#rollout-queue")).to_contain_text("Queued")
                    page.click("#rollout-resume")
                    expect(page.locator("#rollout-status")).to_contain_text("Running")
                    retry = poll(2, playing=release["revision"], stored_revision=release["revision"])["firmware_download"]
                    assert retry["id"] != second["firmware_download"]["id"]
                    poll(2, playing=release["revision"], stored_revision=release["revision"],
                              download_id=retry["id"], download_offset=4096, download_state="failed")
                    expect(page.locator("#rollout-status")).to_contain_text("Stand 2: Download failed.")
                    page.get_by_role("button", name="Skip Stand 2").click()
                    expect(page.locator("#rollout-queue")).to_contain_text("Skipped (incomplete)")
                    page.click("#rollout-resume")
                    expect(page.locator("#rollout-status")).to_contain_text("Running")
                    third_offer = poll(3, playing=release["revision"], stored_revision=release["revision"])["firmware_download"]
                    assert "firmware_switch" in poll(3, playing=release["revision"], stored_revision=release["revision"],
                              download_id=third_offer["id"], download_offset=8192, download_state="verified")
                    # Synthetic timeout: keep the trial record, but simulate an unknown outcome without waiting 75 seconds.
                    with sqlite3.connect(folder / "manager.sqlite3") as db:
                        db.execute("UPDATE firmware_download SET state = 'unknown' WHERE id = ?", (third_offer["id"],))
                    page.wait_for_function("!document.querySelector('#firmware-isolation').hidden")
                    expect(page.locator("#rollout-status")).to_contain_text("Stand 3: Update outcome is unknown.")
                    assert "Outcome unknown" in page.locator("#rollout-queue").inner_text()
                    assert page.get_by_role("button", name="Skip Stand 3").count() == 0
                    page.select_option("#isolation-kind", "powered_off")
                    page.fill("#isolation-note", "Unplugged Stand 3")
                    page.get_by_role("button", name="Record verification and withdraw").click()
                    page.get_by_role("button", name="Skip Stand 3").click()
                    expect(page.locator("#rollout-queue li").filter(has_text="Stand 3")).to_contain_text("Skipped (incomplete)")
                    page.click("#rollout-stop")
                    expect(page.locator("#rollout-status")).to_contain_text("Stopped")
                    page.get_by_text("Firmware rollout history", exact=True).click()
                    expect(page.locator("#rollout-history-list")).to_contain_text("Stand 3: Skipped (incomplete)")
                    expect(page.locator("#isolation-history")).to_contain_text("Unplugged Stand 3")
                    assert "sha256" not in poll(3, playing=release["revision"], stored_revision=release["revision"])["firmware_download"]
                    page.get_by_role("tab", name="Release").click()
                    page.get_by_role("button", name="Restore previous").click()
                    expect(page.locator("#restore")).to_be_visible()
                    first = page.locator("#restore-places select").first
                    first.select_option("2")
                    expect(page.locator("#restore-problem")).to_contain_text("assigned twice")
                    expect(page.locator("#restore-approve")).to_be_disabled()
                    first.select_option("1")
                    expect(page.locator("#restore-approve")).to_be_enabled()
                    page.keyboard.press("Escape")
                    expect(page.locator("#restore")).not_to_be_visible()
                    page.get_by_role("button", name="Restore previous").click()
                    page.click("#restore-approve")
                    expect(page.locator("#release-headline")).to_contain_text("Release 2 starts in")
                    page.get_by_role("tab", name="Timeline").click()
                    page.click("#view-live")
                    expect(page.locator("#preview-status")).to_contain_text("release 2 starts in")
                    browser.close()
                print("Synthetic phone-sized firmware rollout, sequential offers, pause and stop browser check passed")
            finally:
                server.terminate()
                server.wait(timeout=10)


if __name__ == "__main__":
    main()
