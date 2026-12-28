"""The whole story in a real browser: two teams change Tadam, FAULTLINE proves it, a person approves the fix and deploys it at Tadam.

Start with fresh data:   docker compose down -v && docker compose up -d --build
Needs:                   pip install playwright && playwright install chromium
Then:                    python web/e2e/tadam_story.py [folder for the pictures]
"""
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

TADAM, PAGE = "http://127.0.0.1:8030", "http://127.0.0.1:8000"
SHOTS = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).parents[1] / "screenshots")
PARCEL = "TDM000073177"
# The same mistake as in the first incident, in other words
REWRITTEN = """SELECT j.tracking_no,
       coalesce((SELECT max(d.promised_time) FROM ops.delivery_promises d
                 WHERE d.station_code = j.delivery_station AND d.service_code = j.service_code), TIME '10:30') AS promised_time
FROM pipeline.parcel_journeys j
WHERE j.delivered_at IS NOT NULL"""


def say(text):
    print(f"{time.strftime('%H:%M:%S')}  {text}", flush=True)


def ask(path):
    with urllib.request.urlopen(f"{PAGE}/api/v1{path}", timeout=30) as answer:
        return json.load(answer)


def newest():
    return (ask("/incidents?limit=1")["items"] or [{"incident_id": None}])[0]


def finished(before, seconds=240):
    """FAULTLINE starts by itself. Nobody presses anything on its page."""
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        now = newest()
        if now["incident_id"] != before and now["status"] in ("verdict_ready", "closed_false_alarm", "closed_report_only"):
            return ask(f"/incidents/{now['incident_id']}")
        time.sleep(1)
    raise AssertionError(f"No finished investigation after {before}: {newest()}")


def log_in(browser, name):
    page = browser.new_context(viewport={"width": 1440, "height": 1000}).new_page()
    page.goto(f"{TADAM}/staff/login")
    page.get_by_label("Email").fill(f"{name}@tadam.example")
    page.get_by_label("Password").fill(os.getenv(f"STAFF_PASSWORD_{name.upper()}", f"local-demo-{name}"))
    page.get_by_role("button", name="Log in").click()
    expect(page.get_by_role("heading", name="Dashboard")).to_be_visible()
    return page


def published(page):
    expect(page).to_have_url(re.compile(r"pipeline/runs/\d+"))
    expect(page.get_by_role("heading", name="Published")).to_be_visible(timeout=60_000)


def close_day(page):
    page.get_by_role("link", name="Close the day").click()
    page.get_by_role("button", name="Close the day").click()
    page.get_by_role("dialog").get_by_role("button", name="Close the day").click()
    published(page)


def run_now(page):
    page.goto(f"{TADAM}/staff/pipeline")
    page.get_by_role("button", name="Run now").click()
    page.get_by_role("dialog").get_by_role("button", name="Run now").click()
    published(page)


def deploy(page, step, sql=None, title=""):
    """The draft that waits there, or the text that a person pastes."""
    page.goto(f"{TADAM}/staff/pipeline/steps/{step}")
    page.get_by_role("button", name="New draft" if sql else "Open draft").click()
    if sql:
        page.get_by_label("Title").fill(title)
        page.get_by_label("SQL", exact=True).fill(sql)
    page.get_by_role("button", name="Check", exact=True).click()
    expect(page.get_by_text("It runs, and the columns are the same as now.")).to_be_visible()
    page.get_by_role("button", name="Deploy", exact=True).click()
    page.get_by_role("dialog").get_by_role("button", name="Deploy").click()
    expect(page.get_by_role("dialog")).to_have_count(0)


def shot(page, name):
    page.wait_for_timeout(500)
    page.screenshot(path=SHOTS / f"{name}.png", full_page=True)


def causes(report):
    return sorted(s["summary"] for s in report["suspects"] if s["suspect_id"] in report["verdict"]["cause_ids"])


def verdict(report):
    return (report.get("verdict") or {}).get("verdict")


def recovered(page, number):
    expect(page.get_by_text("Recovered. The number and the records are right again.")).to_be_visible(timeout=120_000)
    assert ask(f"/incidents/{number}")["fix"] == "resolved"


def approve(page, number):
    page.goto(f"{PAGE}/incidents/{number}/approval")
    page.get_by_role("button", name="Draft and test fixes").click()
    expect(page.get_by_text("A tested fix is waiting for your decision")).to_be_visible(timeout=180_000)
    page.get_by_label("Your name").fill("Asha Rao")
    page.get_by_role("button", name="Approve this patch").click()
    expect(page.get_by_role("link", name="Apply it in your own system")).to_be_visible()


def main():
    SHOTS.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.getenv("SHELL_EXE"))
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        problems = []
        page.on("pageerror", lambda error: problems.append(str(error)))
        meera, arun = log_in(browser, "meera"), log_in(browser, "arun")

        say("1. A healthy day")
        before = newest()["incident_id"]
        close_day(meera)
        report = finished(before)
        assert report["detection"]["status"] == "normal" and not verdict(report), report["detection"]

        say("2. Two stations become one. Still normal")
        meera.goto(f"{TADAM}/staff/stations/merge")
        meera.get_by_label("First station").select_option("GDY")
        meera.get_by_label("Second station").select_option("VLC")
        meera.get_by_label("Name").fill("Guindy Velachery")
        meera.get_by_label("Code").fill("GVY")
        meera.get_by_role("button", name="Merge stations").click()
        meera.get_by_label("Type GVY to confirm").fill("GVY")
        meera.get_by_role("dialog").get_by_role("button", name="Merge stations").click()
        expect(meera.get_by_role("heading", name="The stations are merged")).to_be_visible()
        before = report["incident_id"]
        close_day(meera)
        report = finished(before)
        assert report["detection"]["status"] == "normal" and not verdict(report), report["detection"]
        page.goto(f"{PAGE}/incidents/{report['incident_id']}")
        shot(page, "normal")
        healthy = report["detection"]["actual"]
        page.goto(f"{TADAM}/track/{PARCEL}")
        expect(page.get_by_role("main")).to_contain_text("Delivered on time")

        say(f"3. Simpler SQL. It was {healthy}%")
        deploy(arun, "parcel_promises")
        before = report["incident_id"]
        run_now(arun)
        began = time.monotonic()
        page.goto(f"{TADAM}/track/{PARCEL}")
        expect(page.get_by_role("main")).to_contain_text(re.compile("late", re.IGNORECASE))
        report = finished(before)
        first = report["incident_id"]
        say(f"   {first}: {report['detection']['actual']}%, {verdict(report)} after {time.monotonic() - began:.0f} s: {causes(report)}")
        assert verdict(report) == "PROVEN" and len(report["verdict"]["cause_ids"]) == 2, report["verdict"]
        page.goto(f"{PAGE}/incidents/{first}")
        expect(page.get_by_role("heading", name="The agent's notebook")).to_be_visible()
        shot(page, "proven")

        say("4. Try it: one change off is normal, both on is wrong")
        switch = page.locator("section.try [role=switch]").first
        switch.click()
        expect(page.locator("section.try .result")).to_contain_text("Normal.", timeout=60_000)
        shot(page, "try-it")
        switch.click()
        expect(page.locator("section.try .result")).to_contain_text("Still wrong", timeout=60_000)

        say("5. Evidence and phone width")
        page.locator(".tag").first.click()
        expect(page.get_by_role("dialog")).to_contain_text("What was asked")
        shot(page, "evidence")
        page.get_by_role("button", name="Close").click()
        phone = browser.new_page(viewport={"width": 390, "height": 844})
        for name, path in (("phone-incidents", "/"), ("phone-proven", f"/incidents/{first}")):
            phone.goto(PAGE + path)
            expect(phone.locator("h1")).to_be_visible()
            assert phone.evaluate("document.documentElement.scrollWidth <= innerWidth"), f"{path} is too wide"
            shot(phone, name)

        say("6. A person approves, copies the SQL and deploys it at Tadam")
        approve(page, first)
        shot(page, "fix")
        page.goto(f"{PAGE}/incidents/{first}/apply")
        sql = page.locator("section[aria-labelledby=by-hand] pre").inner_text()
        shot(page, "apply")
        deploy(arun, "parcel_promises", sql, "Fix approved in FAULTLINE")
        before = newest()["incident_id"]
        run_now(arun)
        page.goto(f"{PAGE}/incidents/{first}/approval")
        recovered(page, first)
        shot(page, "recovered")
        page.goto(f"{TADAM}/track/{PARCEL}")
        expect(page.get_by_role("main")).to_contain_text("Delivered on time")
        finished(before)

        say("7. Another incident right after: a wrong promised time")
        before = newest()["incident_id"]
        meera.goto(f"{TADAM}/staff/stations/KUK")
        expect(meera.get_by_label("Day, promised by")).to_have_value("14:00")
        meera.get_by_label("Day, promised by").fill("04:00")
        meera.get_by_role("button", name="Save changes").click()
        meera.get_by_role("dialog").get_by_role("button", name="Save changes").click()
        expect(meera.get_by_role("dialog")).to_have_count(0)
        run_now(arun)
        report = finished(before)
        second = report["incident_id"]
        say(f"   {second}: {report['detection']['actual']}%, {verdict(report)}: {causes(report)}")
        assert verdict(report) == "PROVEN" and len(report["verdict"]["cause_ids"]) == 1, report["verdict"]
        page.goto(f"{PAGE}/incidents/{second}")
        shot(page, "setting-proven")
        approve(page, second)
        meera.goto(f"{TADAM}/staff/stations/KUK")
        meera.get_by_label("Day, promised by").fill("14:00")
        meera.get_by_role("button", name="Save changes").click()
        meera.get_by_role("dialog").get_by_role("button", name="Save changes").click()
        expect(meera.get_by_role("dialog")).to_have_count(0)
        before = newest()["incident_id"]
        run_now(arun)
        page.goto(f"{PAGE}/incidents/{second}/approval")
        recovered(page, second)
        finished(before)

        say("8. Memory knows the first mistake in other words, before it goes live")
        page.goto(f"{PAGE}/check")
        page.get_by_label("Step", exact=True).select_option("parcel_promises")
        page.get_by_label(re.compile("SQL of this step")).fill(REWRITTEN)
        page.get_by_role("button", name="Check this SQL").click()
        answer = page.locator("section.checked")
        expect(answer).to_contain_text("Comes back", timeout=180_000)
        expect(answer).to_contain_text(first)
        shot(page, "memory")
        page.goto(f"{PAGE}/")
        expect(page.locator(".live")).to_have_text("Live")
        shot(page, "incidents")
        assert problems == [], problems
        browser.close()
    print("Passed")


if __name__ == "__main__":
    main()
