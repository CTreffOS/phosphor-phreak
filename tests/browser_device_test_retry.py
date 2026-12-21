#!/usr/bin/env python3
"""Browser regression for device-test retries. Requires Playwright and Chromium.

Run with MANAGER_PYTHON pointing to the project's Python if needed.
Build the preview first with sh manager/build-wasm.sh.
"""
import hmac
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
MAC = "a0b1c2d3e4f5"
KEY = bytes(range(32))


def check_manager(page, base):
    external = []
    page.on("request", lambda r: external.append(r.url) if not r.url.startswith(base + "/") else None)
    page.emulate_media(color_scheme="dark")
    page.goto(base + "/#room")
    expect(page.get_by_role("tab")).to_have_text(["Room", "Timeline", "Stands", "Release"])
    theme = page.get_by_role("combobox", name="Theme")
    root = page.locator("html")
    expect(theme).to_have_value("system")
    expect(root).to_have_css("color-scheme", "dark")
    theme.select_option("light")
    page.reload()
    expect(root).to_have_css("color-scheme", "light")
    theme.select_option("dark")
    page.emulate_media(color_scheme="light")
    expect(root).to_have_css("color-scheme", "dark")
    theme.select_option("system")
    expect(root).to_have_css("color-scheme", "light")
    page.emulate_media(color_scheme="dark")
    expect(root).to_have_css("color-scheme", "dark")
    for width in (1280, 390):
        page.set_viewport_size({"width": width, "height": 844})
        for scheme in ("dark", "light"):
            page.emulate_media(color_scheme=scheme)
            for name in ("Room", "Stands", "Release", "Timeline"):
                page.get_by_role("tab", name=name).click()
                expect(page.get_by_role("tabpanel", name=name)).to_be_visible()
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.get_by_role("tab", name="Timeline").press("ArrowLeft")
    expect(page.locator("#room-plan")).to_be_visible()
    check_drag(page)
    page.click("#place-identify")
    expect(page.locator("#notice-text")).to_contain_text("Stand 1 will identify")
    page.click("#notice-dismiss")
    page.get_by_role("tab", name="Stands").click()
    identify = page.get_by_role("button", name="Identify Stand 1")
    identify.click()
    expect(identify).to_have_text("Sent")
    check_usb_library(page)
    check_brightness(page)
    check_timeline(page, base)
    assert not external, external


def check_usb_library(page):
    images = []
    legacy = {"version": "legacy", "sha256": "a" * 64, "size": 8192, "usb_recovery": True}
    bundle = {"version": "1.1", "sha256": "b" * 64, "size": 8192,
              "usb_recovery": True, "bundle": True, "bundle_id": "c" * 64,
              "source_commit": "d" * 40}
    static_manifests = []
    def reject_static_manifest(route):
        static_manifests.append(route.request.url)
        route.fulfill(status=404)
    page.route("**/api/firmware", lambda route: route.fulfill(json=images))
    page.route("**/static/usb/manifest.json", reject_static_manifest)
    page.route("**/static/usb/esptool.js", lambda route: route.fulfill(
        body="export class ESPLoader {}; export class Transport {}", content_type="text/javascript"))
    page.locator("#usb-setup > summary").click()
    expect(page.locator("#usb-setup-status")).to_contain_text("USB support ready")
    expect(page.locator("#usb-setup")).to_contain_text("No complete signed bundles stored.")
    expect(page.locator("#usb-setup .image-upload input")).to_be_enabled()
    expect(page.locator("#usb-setup").get_by_role("button", name="Choose USB port and review")).to_be_disabled()
    images.extend([legacy, bundle])
    page.locator("#usb-setup > summary").click()
    page.locator("#usb-setup > summary").click()
    expect(page.locator("#usb-setup").get_by_role("button", name="Choose USB port and review")).to_be_enabled()
    expect(page.locator("#usb-image")).to_have_value(bundle["sha256"])
    expect(page.locator("#usb-image option")).to_have_count(1)
    expect(page.locator("#usb-image")).not_to_contain_text("legacy")
    assert page.locator("#usb-image option[value='standard']").count() == 0
    page.get_by_role("radio", name="Set up").check()
    page.get_by_label("Assign a specific stand number").check()
    page.fill("#usb-number", "7")
    page.get_by_label("Set a WPA2 test network").check()
    page.fill("#usb-ssid", "Test")
    page.get_by_role("radio", name="Upgrade").check()
    expect(page.locator("#usb-number")).to_be_hidden()
    assert page.locator("#usb-setup-form").evaluate(
        "form => !new FormData(form).has('number') && !new FormData(form).has('ssid')")
    page.get_by_role("radio", name="Set up").check()
    expect(page.locator("#usb-number")).to_have_value("7")
    expect(page.locator("#usb-ssid")).to_have_value("Test")
    page.get_by_role("radio", name="Auto").check()
    images[:] = [legacy]
    page.locator("#firmware-library > summary").click()
    expect(page.locator("#usb-image option:checked")).to_have_text("Choose a signed bundle")
    expect(page.locator("#usb-setup").get_by_role("button", name="Choose USB port and review")).to_be_disabled()
    expect(page.locator("#usb-setup .image-upload input")).to_be_enabled()
    expect(page.locator("#usb-setup")).to_contain_text("No complete signed bundles stored.")
    expect(page.locator("#download-image option")).to_have_count(1)
    expect(page.locator("#download-image")).to_contain_text("legacy")
    assert page.locator("#usb-image option:not(:disabled)").count() == 0
    assert not static_manifests, static_manifests
    page.locator("#firmware-library > summary").click()
    page.locator("#usb-setup > summary").click()
    page.unroute("**/api/firmware")
    page.unroute("**/static/usb/manifest.json")
    page.unroute("**/static/usb/esptool.js")


def check_drag(page):
    canvas = page.locator("#room-plan")
    bounds = canvas.bounding_box()
    x = bounds["x"] + 53 + .2 * (bounds["width"] - 102)
    y = bounds["y"] + 59 + .3 * (bounds["height"] - 105)
    page.mouse.move(x, y)
    writes = []
    def record(request):
        if request.method == "PUT":
            writes.append(request)
    page.on("request", record)
    page.mouse.down()
    page.mouse.move(x + 25, y + 20)
    page.wait_for_timeout(750)
    assert not writes, "The draft was saved before the drag ended"
    with page.expect_response(lambda r: r.request.method == "PUT") as dragged:
        page.mouse.up()
    page.remove_listener("request", record)
    assert dragged.value.ok and len(writes) == 1
    with page.expect_response(lambda r: r.request.method == "PUT") as saved:
        canvas.press("Shift+ArrowRight")
    moved = saved.value.request.post_data_json["places"][0]
    assert moved["x"] > .3 and moved["y"] > .3


def check_brightness(page):
    for slider in ("#fleet-brightness", f"#adjust-{MAC}"):
        level = page.locator(slider)
        old = int(level.input_value())
        key = "ArrowLeft" if old else "ArrowRight"
        page.route("**/api/stands", lambda route: route.abort())
        with page.expect_response(lambda r: r.request.method == "POST") as saved:
            level.press(key)
        assert saved.value.ok
        expect(page.locator("#notice-text")).to_contain_text("Can't load the stands")
        expect(level).to_have_value(str(old - 1 if old else 1))
        page.unroute("**/api/stands")
        with page.expect_response(lambda r: r.request.method == "POST") as saved:
            level.press("ArrowRight" if old else "ArrowLeft")
        assert saved.value.ok
        expect(level).to_have_value(str(old))
        expect(page.locator("#notice")).to_be_hidden()
    level = page.locator("#fleet-brightness")
    old = level.input_value()
    page.route("**/api/stands/brightness", lambda route: route.abort())
    level.press("ArrowLeft" if int(old) else "ArrowRight")
    expect(page.locator("#notice-text")).to_contain_text("Could not confirm brightness")
    page.unroute("**/api/stands/brightness")
    expect(page.locator("#fleet-level")).to_have_text(f"{old}% · Saved")
    page.click("#notice-dismiss")


def check_timeline(page, base):
    page.get_by_role("tab", name="Room").click()
    with page.expect_response(lambda r: r.request.method == "PUT"):
        page.uncheck("#place-active")
    page.get_by_role("tab", name="Release").click()
    expect(page.get_by_text("Include at least one place.")).to_be_visible()
    page.get_by_role("link", name="Include a place in Room").click()
    with page.expect_response(lambda r: r.request.method == "PUT"):
        page.check("#place-active")
    page.get_by_role("tab", name="Room").press("ArrowRight")
    expect(page.locator("#play")).to_be_enabled()
    page.click("#play")
    expect(page.locator("#play")).to_have_text("Pause")
    expect(page.locator("#preview-plan")).to_be_visible()
    page.set_viewport_size({"width": 568, "height": 320})
    assert page.locator("#preview-plan").bounding_box()["height"] >= 260
    page.locator("#preview-plan").evaluate("canvas => canvas.scrollIntoView()")
    assert page.locator("#preview-plan").evaluate(
        "canvas => document.elementFromPoint(80, canvas.getBoundingClientRect().top + 8) === canvas"
    )
    page.set_viewport_size({"width": 390, "height": 844})
    page.locator("#timeline details > summary").click()
    expect(page.locator("#preview-plan")).to_be_hidden()
    page.select_option("#preset-select", index=1)
    expect(page.locator("#preview-plan")).to_be_visible()
    page.click("#preset-end")
    page.click("#play")
    expect(page.locator("#play")).to_have_text("Play")
    original = page.request.get(base + "/api/draft").json()
    page.route("**/api/draft", lambda route: route.fulfill(status=409, json={"draft": original}))
    page.fill("#cue-seconds", "77")
    expect(page.locator("#notice-text")).to_contain_text("changed on another device")
    expect(page.locator("#cue-seconds")).to_have_value(f'{original["cues"][0]["seconds"]:g}')
    page.unroute("**/api/draft")
    page.click("#notice-dismiss")
    page.click("#cue-add")
    expect(page.locator("#cue-select")).to_have_value("1")
    page.get_by_role("tab", name="Stands").click()
    expect(page).to_have_url(base + "/#stands")
    page.go_back()
    expect(page).to_have_url(base + "/#timeline")
    expect(page.get_by_role("tabpanel")).to_have_count(1)
    expect(page.get_by_role("tab", name="Timeline")).to_have_attribute("aria-selected", "true")
    expect(page.locator("#cue-select")).to_have_value("1")
    page.locator("#cue-strip").press("ArrowLeft")
    expect(page.locator("#cue-select")).to_have_value("0")
    page.locator("#cue-strip").press("ArrowRight")
    expect(page.locator("#cue-select")).to_have_value("1")
    strip = page.locator("#cue-strip")
    width = strip.bounding_box()["width"]
    strip.click(position={"x": width / 4, "y": 5})
    expect(page.locator("#cue-select")).to_have_value("0")
    strip.click(position={"x": width * 3 / 4, "y": 5})
    expect(page.locator("#cue-select")).to_have_value("1")
    page.click("#cue-remove")
    expect(page.locator("#cue-remove")).to_be_disabled()
    page.select_option("#preset-select", index=1)
    expect(page.locator("#preview-plan")).to_be_visible()
    page.click("#preset-end")
    expect(page.locator("#cue-remove")).to_be_disabled()
    page.click("#view-live")
    expect(page.locator("#preview-status")).to_have_text("No live release yet")
    page.click("#view-draft")
    expect(page.locator("#play")).to_be_enabled()
    page.route("**/api/preview", lambda route: route.abort())
    page.reload()
    expect(page.locator("#notice-text")).to_contain_text("No preview")
    page.click("#notice-dismiss")
    expect(page.locator("#preview-status")).to_have_text("Preview unavailable")
    expect(page.locator("#play")).to_be_disabled()
    page.unroute("**/api/preview")
    page.get_by_role("button", name="Retry preview").click()
    expect(page.locator("#play")).to_be_enabled()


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

    counter = 0

    def poll(**fields):
        nonlocal counter
        counter += 1
        body = {"mac": MAC, "stand_number": 1, "boot_id": "synthetic-boot", "counter": counter,
                "test_seen": 0, "test_remaining": 0} | fields
        raw = json.dumps(body).encode()
        key = hmac.digest(KEY, MAC.encode(), "sha256")
        signature = hmac.digest(key, raw, "sha256").hex()
        return request("/stand/v1/poll", "POST", body, {"X-Stand-Signature": signature})

    with tempfile.TemporaryDirectory(prefix="device-test-browser-") as temp:
        folder = Path(temp)
        (folder / "fleet-key").write_text(KEY.hex() + "\n")
        env = os.environ | {"MANAGER_DATABASE": str(folder / "manager.sqlite3"),
                            "MANAGER_FLEET_KEY": str(folder / "fleet-key")}
        python = os.environ.get("MANAGER_PYTHON", sys.executable)
        with (folder / "server.log").open("w+") as log:
            server = subprocess.Popen([python, "-m", "uvicorn", "--factory", "manager.app:create_app",
                                       "--workers", "1", "--host", "127.0.0.1", "--port", str(port)],
                                      cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
            try:
                for _ in range(100):
                    try:
                        draft = request("/api/draft")
                        break
                    except OSError:
                        if server.poll() is not None:
                            log.seek(0)
                            raise RuntimeError(log.read())
                        time.sleep(.1)
                else:
                    raise RuntimeError("Manager failed to start")
                poll()
                draft["places"] = [{"number": 1, "x": .2, "y": .3, "active": True,
                                    "name": "Test place", "stand": 1}]
                request("/api/draft", "PUT", draft)
                with sync_playwright() as pw:
                    browser = pw.chromium.launch(headless=True, args=["--no-sandbox"])
                    page = browser.new_page()
                    page.on("dialog", lambda dialog: dialog.accept())
                    check_manager(page, base)
                    poll()
                    page.wait_for_function("document.querySelector('#test-start').disabled === false")

                    def abort_post(route):
                        if route.request.method == "POST":
                            route.abort()
                        else:
                            route.continue_()

                    page.route("**/api/device-test", abort_post)
                    page.click("#test-start")
                    page.wait_for_selector("#notice:not([hidden])")
                    assert "Device test:" in page.locator("#notice-text").inner_text()
                    page.unroute("**/api/device-test", abort_post)
                    page.click("#test-start")
                    page.wait_for_selector("#test-banner:not([hidden])")
                    assert not page.locator("#notice").is_visible(), "start retry left an error visible"

                    page.route("**/api/device-test/end", abort_post)
                    page.click("#test-end")
                    page.wait_for_selector("#notice:not([hidden])")
                    assert "Device test:" in page.locator("#notice-text").inner_text()
                    page.unroute("**/api/device-test/end", abort_post)
                    page.click("#test-end")
                    page.wait_for_function("document.querySelector('#test-status').textContent.includes(' · ending ·')")
                    assert not page.locator("#notice").is_visible(), page.locator("#notice-text").inner_text()

                    offer = poll()["device_test"]
                    poll(test_seen=offer["id"])
                    page.wait_for_selector("#test-banner[hidden]", state="attached")
                    page.click("#test-start")
                    page.wait_for_selector("#test-banner:not([hidden])")

                    def abort_draft(route):
                        if route.request.method == "PUT":
                            route.abort()
                        else:
                            route.continue_()

                    page.route("**/api/draft", abort_draft)
                    page.locator("#cue-seconds").fill("9")
                    page.wait_for_function("document.querySelector('#notice-text').textContent.includes(\"isn't saved\")")
                    message = page.locator("#notice-text").inner_text()
                    page.click("#test-end")
                    page.wait_for_function("document.querySelector('#test-status').textContent.includes(' · ending ·')")
                    assert page.locator("#notice").is_visible()
                    assert page.locator("#notice-text").inner_text() == message, "unrelated notice was cleared"
                    browser.close()
                print("Device-test retry browser regression passed")
            finally:
                server.terminate()
                server.wait(timeout=10)


if __name__ == "__main__":
    main()
