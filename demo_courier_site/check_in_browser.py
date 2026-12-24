"""Look at the website in a real browser before and after a fault. Needs Playwright, and the site running on port 8020.

    python demo_courier_site/check_in_browser.py FOLDER_FOR_PICTURES
"""
import subprocess
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

SITE, OUT, ROOT = "http://127.0.0.1:8020", Path(sys.argv[1]), Path(__file__).parent.parent
PYTHON = sys.argv[2] if len(sys.argv) > 2 else "python"



def platform(*command: str) -> None:
    subprocess.run([PYTHON, "manage_demo_courier.py", *command], cwd=ROOT, check=True, stdout=subprocess.DEVNULL)


platform("setup")
with sync_playwright() as p:
    browser = p.chromium.launch()
    wide, phone = browser.new_page(viewport={"width": 1920, "height": 1080}), browser.new_page(viewport={"width": 390, "height": 844})
    problems = []
    for page in (wide, phone):
        page.on("console", lambda m: problems.append(m.text) if m.type == "error" else None)
    wide.goto(f"{SITE}/ops")
    before = wide.locator(".figure b").inner_text()
    assert not wide.locator(".figure.low").count(), "it must be healthy first"
    wide.screenshot(path=OUT / "courier-ops-healthy.png", full_page=True)
    phone.goto(f"{SITE}/track")
    phone.screenshot(path=OUT / "courier-track-phone.png", full_page=True)
    wide_track = browser.new_page(viewport={"width": 1920, "height": 1080})
    wide_track.goto(f"{SITE}/track")
    wide_track.locator(".try a").first.click()
    wide_track.locator(".route").wait_for()
    number = wide_track.locator("#parcel").input_value()
    print("Tracked:", number, "|", wide_track.locator(".counted").inner_text())
    platform("break", "double_tap")
    wide.locator(".figure.low").wait_for(timeout=30_000)        # the open page changes by itself
    print("Main number:", before, "->", wide.locator(".figure b").inner_text())
    wide.screenshot(path=OUT / "courier-ops-broken.png", full_page=True)
    phone.goto(f"{SITE}/ops")
    phone.screenshot(path=OUT / "courier-ops-phone.png", full_page=True)
    assert phone.evaluate("document.documentElement.scrollWidth") <= 390, "wider than the phone"
    wide_track.goto(f"{SITE}/track?parcel={number}")
    print("The same parcel now:", wide_track.locator(".counted").inner_text())
    wide_track.screenshot(path=OUT / "courier-track.png", full_page=True)
    print("Console errors:", [text for text in problems if "503" not in text] or "none")
    browser.close()
