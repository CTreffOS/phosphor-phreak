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
    canvas = page.locator("#room-plan")
    bounds = canvas.bounding_box()
    x = bounds["x"] + 53 + .2 * (bounds["width"] - 102)
    y = bounds["y"] + 59 + .3 * (bounds["height"] - 105)
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 25, y + 20)
    page.mouse.up()
    with page.expect_response(lambda r: r.request.method == "PUT") as saved:
        canvas.press("Shift+ArrowRight")
    moved = saved.value.request.post_data_json["places"][0]
    assert moved["x"] > .3 and moved["y"] > .3
    page.get_by_role("tab", name="Stands").click()
    page.route("**/static/usb/manifest.json", lambda route: route.fulfill(status=404))
    page.locator("#usb-setup > summary").click()
    expect(page.locator("#usb-setup-status")).to_contain_text("files unavailable")
    page.unroute("**/static/usb/manifest.json")
    page.locator("#usb-setup > summary").click()
    for slider in ("#fleet-brightness", f"#adjust-{MAC}"):
        level = page.locator(slider)
        old = int(level.input_value())
        key = "ArrowLeft" if old else "ArrowRight"
        with page.expect_response(lambda r: r.request.method == "POST") as saved:
            level.press(key)
        assert saved.value.ok
        expect(level).to_have_value(str(old - 1 if old else 1))
        with page.expect_response(lambda r: r.request.method == "POST") as saved:
            level.press("ArrowRight" if old else "ArrowLeft")
        assert saved.value.ok
        expect(level).to_have_value(str(old))
    page.get_by_role("tab", name="Room").click()
    page.get_by_role("tab", name="Room").press("ArrowRight")
    expect(page.locator("#play")).to_be_enabled()
    page.click("#play")
    expect(page.locator("#play")).to_have_text("Pause")
    page.click("#play")
    expect(page.locator("#play")).to_have_text("Play")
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
    page.click("#cue-remove")
    expect(page.locator("#cue-remove")).to_be_disabled()
    page.select_option("#preset-select", index=1)
    expect(page.locator("#preview-plan")).to_be_visible()
    page.click("#preset-end")
    expect(page.locator("#cue-remove")).to_be_disabled()
    page.click("#view-live")
    expect(page.locator("#preview-status")).to_contain_text("no release plays yet")
    page.click("#view-draft")
    expect(page.locator("#play")).to_be_enabled()
    assert not external, external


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
