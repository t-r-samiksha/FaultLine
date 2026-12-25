"""Use the website like a visitor, in a real browser: book, scan, run, track and reset. Needs Playwright and the site on port 8010.

    python mini_fedex_site/check_in_browser.py FOLDER_FOR_PICTURES
"""
import sys
import time
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

SITE, OUT = "http://127.0.0.1:8010", Path(sys.argv[1])


def press(page: Page, button: str) -> float:
    """Press a button that starts slow work, watch the real progress on the page, and wait until it has ended."""
    began = time.time()
    page.get_by_role("button", name=button, exact=True).click()
    page.locator(".work.busy").wait_for(timeout=10_000)
    page.locator(".work:not(.busy)").wait_for(timeout=90_000)
    assert "took" in page.locator(".work h2").inner_text(), page.locator(".work").inner_text()
    return time.time() - began


def fits(page: Page) -> None:
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), f"{page.url} is wider than the screen"


with sync_playwright() as p:
    browser = p.chromium.launch()
    page, problems = browser.new_page(viewport={"width": 1440, "height": 900}), []
    page.on("console", lambda m: problems.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda error: problems.append(str(error)))
    page.goto(f"{SITE}/controls")
    print(f"Reset: {press(page, 'Back to healthy'):.1f} s")
    page.goto(SITE)
    healthy = page.locator(".big").inner_text()
    page.screenshot(path=OUT / "site-dashboard.png", full_page=True)
    page.goto(f"{SITE}/parcels")
    page.get_by_label("To station").select_option("S03")
    page.get_by_role("button", name="Book parcel").click()
    number = page.locator(".booked h3").first.inner_text()
    for at in ("04:05", "09:10", "11:20"):
        page.locator("input[type=time]").first.fill(at)
        page.get_by_role("button", name="Record scan").first.click()
        page.wait_for_load_state()
    page.screenshot(path=OUT / "site-parcels.png", full_page=True)
    page.goto(f"{SITE}/pipeline")
    page.screenshot(path=OUT / "site-pipeline.png", full_page=True)
    print(f"Run: {press(page, 'Run now'):.1f} s")
    page.goto(f"{SITE}/track")
    page.get_by_label("Tracking number").fill(number)
    page.get_by_role("button", name="Track").click()
    assert page.locator(".stamp").inner_text().lower() == "on time"
    page.screenshot(path=OUT / "site-track.png", full_page=True)
    print(f"Healthy {healthy}. {number} was booked, scanned and tracked: {page.locator('.stamp').inner_text()}")
    phone = browser.new_page(viewport={"width": 390, "height": 844})
    for path in ("/", "/track?parcel=" + number, "/parcels", "/pipeline", "/controls"):
        phone.goto(SITE + path)
        fits(phone)
    phone.goto(SITE)
    phone.screenshot(path=OUT / "site-phone.png", full_page=True)
    page.goto(f"{SITE}/controls")
    print(f"Reset: {press(page, 'Back to healthy'):.1f} s")
    page.goto(f"{SITE}/track?parcel={number}")
    assert "There is no parcel" in page.locator("h1").inner_text()
    page.goto(SITE)
    assert page.locator(".big").inner_text() == healthy
    print("Console errors:", [text for text in problems if "404" not in text and "503" not in text] or "none")
    browser.close()
