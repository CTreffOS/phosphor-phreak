import base64

from playwright.sync_api import expect, sync_playwright

from browser_manager import admin_url, manager


def refresh_live(page):
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")


def check_public(page, base, cue):
    def image(*cues):
        response = page.request.post(base + "/api/preview", headers={"X-Manager": "1"},
                                     data={"places": [], "cues": list(cues)})
        assert response.ok, response.text()
        return base64.b64encode(response.body()).decode()

    page.route("**/chaos-west-*.png", lambda route: route.abort(), times=1)
    page.goto(base + "/")
    expect(page.get_by_role("status")).to_contain_text("Retrying")
    refresh_live(page)
    expect(page.get_by_role("status")).to_contain_text("Preview")
    page.route("**/api/public/live", lambda route: route.abort(), times=1)
    refresh_live(page)
    expect(page.get_by_role("status")).to_contain_text("Reconnecting")
    expect(page.get_by_role("status")).to_contain_text("Stand preview")
    page.get_by_role("button", name="Pause view").click()
    expect(page.get_by_role("status")).to_contain_text("Paused")
    page.get_by_role("button", name="Go live").click()
    expect(page.get_by_role("status")).to_contain_text("Preview")
    waiting = page.request.get(base + "/api/public/live").json()
    start = waiting["now"] + 500_000
    playing = {"revision": 1, "start_time": start, "positions": [[128, 128, True]], "top_edge": "",
               "pp01": image(dict(cue, seconds=0.5)), "confirmed": 1}
    replies = iter([waiting | {"next_start": start}, {"now": start, "playing": playing, "next_start": None}])
    page.route("**/api/public/live", lambda route: route.fulfill(json=next(replies)), times=2)
    refresh_live(page)
    expect(page.get_by_role("status")).to_contain_text("Show 1", timeout=2500)
    expect(page.locator("footer")).to_contain_text("/ 00:00.5")
    page.get_by_role("button", name="Pause view").click()
    strip = page.get_by_title("Color at the center of the room")
    position = strip.locator("div").get_attribute("style")
    pending = []
    page.route("**/api/public/live", pending.append, times=1)
    with page.expect_request("**/api/public/live"):
        page.get_by_role("button", name="Go live").click()
    expect(page.get_by_role("status")).to_contain_text("Syncing")
    red = dict(cue, effect="Solid", seconds=60, base="ff000000")
    blue = dict(red, seconds=0.1, base="0000ff00")
    next_show = dict(playing, revision=2, pp01=image(red, blue), top_edge="Stage",
                     positions=[[128, 128, True], [32, 32, False]])
    expect(strip.locator("div")).to_have_attribute("style", position)
    pending.pop().fulfill(json={"now": start, "playing": next_show, "next_start": None})
    expect(page.get_by_role("status")).to_contain_text("Show 2")
    expect(page.get_by_role("status")).to_contain_text("1 of 2 stands confirmed")
    expect(page.get_by_text("Unconfirmed", exact=True)).to_be_visible()
    expect(page.get_by_text("Top edge faces Stage")).to_be_visible()
    gradient = strip.evaluate("el => getComputedStyle(el).backgroundImage")
    assert "rgb(255, 0, 0)" in gradient and "rgb(0, 0, 255)" in gradient
    page.get_by_role("button", name="Map").click()
    expect(page.get_by_role("button", name="Map")).to_have_attribute("aria-pressed", "true")
    page.get_by_role("button", name="Room").click()
    expect(page.get_by_role("button", name="Room")).to_have_attribute("aria-pressed", "true")
    page.get_by_role("button", name="Full screen").press("Enter")
    page.keyboard.press("Shift+Tab")
    expect(page.locator("main")).to_have_attribute("data-idle", "true")
    expect(page.get_by_role("button", name="Map")).to_be_focused()
    expect(page.locator("footer")).to_have_css("opacity", "1")
    page.get_by_role("button", name="Exit full screen").click()
    page.get_by_role("link", name="Admin login").click()
    expect(page).to_have_url(admin_url(base))


if __name__ == "__main__":
    with manager() as (base, _, draft), sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, args=["--no-sandbox"])
        check_public(browser.new_page(), base, draft["cues"][0])
        browser.close()
