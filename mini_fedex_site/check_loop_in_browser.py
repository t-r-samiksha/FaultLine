"""The whole loop in a real browser, on both sites: two teams break the number, FAULTLINE proves why, a person approves and
deploys the fix, and FAULTLINE sees the recovery by itself. Needs Playwright, the site on 8010 and FAULTLINE on 8000.

    python mini_fedex_site/check_loop_in_browser.py FOLDER_FOR_PICTURES
"""
import re
import sys
import time
from pathlib import Path

from playwright.sync_api import Page, expect, sync_playwright

SITE, FAULTLINE, OUT = "http://127.0.0.1:8010", "http://127.0.0.1:8000", Path(sys.argv[1])
began = time.time()


def say(text: str) -> None:
    print(f"{time.time() - began:5.0f} s  {text}", flush=True)


def press(page: Page, button: str) -> None:
    page.get_by_role("button", name=button, exact=True).click()
    page.locator(".work.busy").wait_for(timeout=10_000)
    page.locator(".work:not(.busy)").wait_for(timeout=200_000)
    assert "took" in page.locator(".work h2").inner_text(), page.locator(".work").inner_text()


def number(page: Page) -> str:
    page.goto(SITE)
    return page.locator(".big").inner_text()


def stamp(page: Page, parcel: str) -> str:
    page.goto(f"{SITE}/track?parcel={parcel}")
    return page.locator(".stamp").inner_text().lower()


with sync_playwright() as p:
    browser = p.chromium.launch()
    page, problems = browser.new_page(viewport={"width": 1440, "height": 900}), []
    page.on("console", lambda m: problems.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda error: problems.append(str(error)))
    page.goto(f"{SITE}/controls")
    page.screenshot(path=OUT / "site-controls.png", full_page=True)
    press(page, "Back to healthy")
    healthy = number(page)
    page.goto(f"{SITE}/track")
    parcel = page.locator("a[href*='parcel=T']").first.get_attribute("href").split("parcel=")[1]
    assert stamp(page, parcel) == "on time"
    say(f"Healthy: {healthy}, parcel {parcel} is on time")

    page.goto(f"{SITE}/controls")
    press(page, "Merge two stations")
    assert number(page) == healthy
    say("Team A alone: the number is the same")
    page.goto(f"{SITE}/controls")
    press(page, "Tidy up the SQL")
    broken = number(page)
    page.screenshot(path=OUT / "loop-broken.png", full_page=True)
    assert broken != healthy and stamp(page, parcel) == "late"
    page.screenshot(path=OUT / "loop-parcel-late.png", full_page=True)
    say(f"Both teams: {broken}, and the parcel is late")

    page.goto(f"{FAULTLINE}/live")
    page.get_by_text("Proven", exact=True).first.wait_for(timeout=240_000)
    page.get_by_role("link", name="Draft and review a fix").wait_for(timeout=60_000)
    page.screenshot(path=OUT / "loop-proven.png", full_page=True)
    say("FAULTLINE: proven")
    page.get_by_role("link", name="Draft and review a fix").click()
    incident = re.search(r"INC-\d+", page.url)[0]
    page.get_by_role("button", name="Draft and test fixes").click()
    page.get_by_label("Your name").fill("Browser Check", timeout=240_000)      # the button stays off without a name
    page.get_by_role("button", name="Approve this patch").click()
    page.get_by_text("approve by Browser Check").wait_for()
    with page.expect_download() as download:
        page.get_by_role("link", name="Download the approved patch").click()
    patch = OUT / f"{incident}.patch"
    download.value.save_as(patch)
    page.screenshot(path=OUT / "loop-approved.png", full_page=True)
    say(f"{incident}: approved and downloaded, {patch.stat().st_size} bytes")

    company = browser.new_page(viewport={"width": 1440, "height": 900})
    company.goto(f"{SITE}/pipeline")
    company.get_by_label("Patch file").set_input_files(patch)
    expect(company.locator("textarea[name=patch]")).not_to_have_value("")
    press(company, "Deploy and run")
    assert number(company) == healthy and stamp(company, parcel) == "on time"
    company.screenshot(path=OUT / "loop-parcel-on-time.png", full_page=True)
    say(f"Deployed: {healthy} again, and the parcel is on time")

    page.get_by_text("Recovered. The number and the records are right again.").wait_for(timeout=120_000)    # nobody pressed anything here
    page.screenshot(path=OUT / "loop-recovered.png", full_page=True)
    page.goto(f"{FAULTLINE}/incidents/{incident}")
    page.get_by_text("Recovered", exact=True).first.wait_for()
    page.goto(FAULTLINE)
    page.get_by_text("Fix: Recovered").first.wait_for()
    page.screenshot(path=OUT / "loop-incidents.png", full_page=True)
    say("FAULTLINE saw the recovery by itself")
    print("Console errors:", [text for text in problems if "404" not in text and "503" not in text] or "none")
    browser.close()
