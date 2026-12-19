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
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
MAC = "a0b1c2d3e4f5"
KEY = bytes(range(32))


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
        env = os.environ | {"PYTHONPATH": str(ROOT / "editor"),
                            "MANAGER_DATABASE": str(folder / "manager.sqlite3"),
                            "MANAGER_FLEET_KEY": str(folder / "fleet-key")}
        python = os.environ.get("MANAGER_PYTHON", str(ROOT / ".venv/bin/python"))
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
                    page.goto(base + "/#timeline")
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
