#!/usr/bin/env python3
"""Synthetic USB controls and bundle loading; not hardware/signature sign-off."""
import hashlib
import base64
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import zlib
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from browser_manager import admin_url

ROOT = Path(__file__).resolve().parents[1]


def main():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    base = f"http://127.0.0.1:{port}"

    def request(path, method="GET", body=None):
        raw = None if body is None else json.dumps(body).encode()
        with urllib.request.urlopen(urllib.request.Request(
                base + path, data=raw, method=method,
                headers={"Content-Type": "application/json", "X-Manager": "1"}), timeout=5) as response:
            return json.load(response)

    with tempfile.TemporaryDirectory(prefix="usb-browser-") as temp:
        folder = Path(temp)
        (folder / "key").write_text(bytes(range(32)).hex())
        env = os.environ | {"MANAGER_DATABASE": str(folder / "db"),
                            "MANAGER_FLEET_KEY": str(folder / "key")}
        with (folder / "server.log").open("w+") as log:
            server = subprocess.Popen(
                [os.environ.get("MANAGER_PYTHON", sys.executable), "-m", "uvicorn",
                 "--factory", "manager.app:create_app", "--workers", "1",
                 "--host", "127.0.0.1", "--port", str(port)],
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
                for number, mac in [(1, "aabbccddeeff"), (2, "112233445566")]:
                    request("/api/provision", "POST", {"number": number, "mac": mac})
                draft["places"] = [
                    {"number": number, "x": .2 * number, "y": .3, "active": True,
                     "name": f"Test place {number}", "stand": number} for number in (1, 2)]
                request("/api/draft", "PUT", draft)
                with sync_playwright() as pw:
                    browser = pw.chromium.launch(headless=True, args=["--no-sandbox"])
                    page = browser.new_page(viewport={"width": 390, "height": 844})
                    requests = []
                    page.on("request", lambda request: requests.append(request.url))
                    page.add_init_script(
                        "Object.defineProperty(navigator, 'serial', "
                        "{value: {requestPort: async () => ({})}})")
                    legacy = {"version": "legacy", "sha256": "c" * 64, "size": 2,
                              "usb_recovery": True}
                    rows = [legacy]
                    fetched = []
                    payloads = {}
                    for version, data in [("1.2.3", b"first"), ("2.0.0", b"second")]:
                        sha = hashlib.sha256(data).hexdigest()
                        rows.append({"version": version, "sha256": sha, "size": len(data),
                                     "usb_recovery": True, "bundle": True,
                                     "bundle_id": sha, "source_commit": "a" * 40})
                        payloads[sha] = data
                    library = []
                    uploads = []

                    def firmware_library(route):
                        if route.request.method == "POST":
                            uploads.append(route.request.post_data_json)
                            library.append(rows[1])
                            route.fulfill(json=rows[1])
                        else:
                            route.fulfill(json=library)

                    page.route("**/api/firmware", firmware_library)

                    def bundle_file(route):
                        url = route.request.url
                        fetched.append(url)
                        sha, filename = url.split("/bundle/")
                        data = payloads[sha.rsplit("/", 1)[1]]
                        if filename == "manifest.json":
                            roles = [("bootloader", "bootloader.bin", 0),
                                     ("partition_table", "partition-table.bin", 0x8000),
                                     ("ota_data", "ota-data.bin", 0xf000),
                                     ("application", "application.bin", 0x20000)]
                            route.fulfill(json={"version": "fixture", "source_commit": "a" * 40,
                                "files": [{"role": role, "name": name, "address": address,
                                           "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
                                          for role, name, address in roles]})
                        else:
                            route.fulfill(body=data)

                    page.route("**/api/firmware/*/bundle/*", bundle_file)
                    page.route("**/static/usb/esptool.js", lambda route: route.fulfill(
                        content_type="application/javascript", body="""
                        export class Transport { async disconnect() {} }
                        export class ESPLoader {
                          chip = {CHIP_NAME: "ESP32-C3", readMac: async () => "aa:bb:cc:dd:ee:ff"};
                          async main() {}
                          async detectFlashSize() { return "4MB"; }
                          async getSecurityInfo() { return {parsedFlags: {}, flashCryptCnt: 0}; }
                          async readFlash(address, length) {
                            const fixture = globalThis.usbFixture;
                            if (fixture) {
                              if (address === 0x8000) return new Uint8Array(fixture.table);
                              if (address === 0x11000) return new Uint8Array(fixture.identity);
                              if (address === 0x200000) return new Uint8Array(length);
                            }
                            return new Uint8Array(length).fill(255);
                          }
                        }
                        """))
                    page.goto(admin_url(base, "stands"))
                    page.locator("#usb-setup > summary").click()
                    expect(page.locator("#usb-setup")).to_contain_text("No complete signed bundles stored.")
                    expect(page.locator("#usb-setup .image-upload input")).to_be_enabled()
                    review = page.get_by_role("button", name="Choose USB port and review")
                    expect(review).to_be_disabled()
                    expect(page.get_by_role("tab", name="Room", exact=True)).to_be_enabled()
                    library.append(legacy)
                    page.locator("#usb-setup > summary").click()
                    page.locator("#usb-setup > summary").click()
                    expect(page.locator("#usb-setup")).to_contain_text("No complete signed bundles stored.")
                    expect(page.locator("#usb-image option")).to_have_count(1)
                    expect(review).to_be_disabled()
                    page.locator("#usb-setup").get_by_text("Import a signed firmware bundle (.zip)", exact=True).click()
                    upload = page.locator("#usb-setup .image-upload")
                    upload.locator("input").set_input_files({
                        "name": "signed-bundle.zip", "mimeType": "application/zip", "buffer": b"test bundle"})
                    upload.get_by_role("button", name="Validate and upload").click()
                    expect(page.locator("#usb-setup-status")).to_contain_text("1.2.3 is in the library and selected")
                    assert uploads == [{"bundle": base64.b64encode(b"test bundle").decode()}]
                    upload.locator("input").set_input_files({
                        "name": "too-large.zip", "mimeType": "application/zip",
                        "buffer": bytes(3 * 1024 * 1024 + 1)})
                    upload.get_by_role("button", name="Validate and upload").click()
                    expect(upload.get_by_role("status")).to_contain_text("exceeds 3 MiB")
                    assert len(uploads) == 1
                    library.append(rows[2])
                    page.locator("#usb-setup > summary").click()
                    page.locator("#usb-setup > summary").click()
                    expect(page.locator("#usb-image option")).to_have_count(2)
                    assert "legacy" not in page.locator("#usb-image").inner_text()
                    assert "unsigned" not in page.locator("#usb-image").inner_text()
                    dialogs = []
                    page.on("dialog", lambda dialog: (dialogs.append(dialog.message), dialog.dismiss()))
                    for row in rows[1:]:
                        page.select_option("#usb-image", row["sha256"])
                        review.click()
                        expect(page.locator("#usb-setup-status")).to_have_text("Nothing written.")
                        assert row["version"] in dialogs[-1]
                        assert "USB setup" in dialogs[-1]
                        root = base + f"/api/firmware/{row['sha256']}/bundle/"
                        assert set(fetched[-5:]) == {root + filename for filename in (
                            "manifest.json", "bootloader.bin", "partition-table.bin",
                            "ota-data.bin", "application.bin")}
                    identity = b"PPID\x01\x01" + bytes(32)
                    identity += zlib.crc32(identity).to_bytes(4, "little")
                    page.evaluate("fixture => {globalThis.usbFixture = fixture}", {
                        "table": list(payloads[rows[2]["sha256"]]), "identity": list(identity)})
                    review.click()
                    expect(page.locator("#usb-setup-status")).to_have_text("Nothing written.")
                    assert "USB upgrade of Stand 1" in dialogs[-1]
                    assert "stand number, test network and stored release stay" in dialogs[-1]
                    dialog_count = len(dialogs)
                    page.evaluate("globalThis.usbFixture.table = [0]")
                    review.click()
                    expect(page.locator("#usb-setup-status")).to_contain_text("another partition layout")
                    expect(page.locator("#usb-setup-status")).to_contain_text("matching layout")
                    expect(page.locator("#usb-setup-status")).to_contain_text("docs/rettung.md")
                    expect(page.locator("#usb-setup-status")).not_to_contain_text("firmware.upgrade")
                    assert len(dialogs) == dialog_count
                    expect(page.locator("#download-image option")).to_have_count(3)
                    assert not any("/static/usb/manifest.json" in url for url in requests)
                    page.get_by_role("tab", name="Room", exact=True).click()
                    page.select_option("#place-select", "0")
                    expect(page.locator("#place-stand")).to_have_value("1")
                    with page.expect_response(lambda response:
                            response.url.endswith("/api/draft") and response.request.method == "PUT"):
                        page.select_option("#place-stand", "2")
                    assert [place["stand"] for place in request("/api/draft")["places"]] == [2, None]
                    page.get_by_role("tab", name="Timeline", exact=True).click()
                    expect(page.locator("#play")).to_be_enabled()
                    page.locator("#play").click()
                    expect(page.locator("#play")).to_have_text("Pause")
                    expect(page.locator("#view-draft")).to_have_attribute("aria-pressed", "true")
                    expect(page.locator("#preview-status")).to_contain_text("/ 6.0 s")
                    page.locator("#play").click()
                    page.locator("#view-live").click()
                    expect(page.locator("#preview-status")).to_have_text("No live release yet")
                    browser.close()
                print("USB bundle choices, imports, matching files, Room assignments and Timeline smoke passed")
            finally:
                server.terminate()
                server.wait(timeout=10)


if __name__ == "__main__":
    main()
