"""Watch the live page in a real browser while `manage.py break` is the only thing that happens.

Needs: pip install playwright, the databases, the API on port 8000, and the page, which must use the proxy below:
    VITE_API_URL=http://127.0.0.1:8010/api/v1 npm --prefix web run dev
Then: python web/e2e/live_check.py <python with the project's libraries> [folder for the screenshots]
"""
import asyncio
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

from playwright.async_api import async_playwright, expect

ROOT, PAGE, API = Path(__file__).parents[2], "http://127.0.0.1:5173", "http://127.0.0.1:8000/api/v1"
PYTHON, SHOTS = sys.argv[1], Path(sys.argv[2] if len(sys.argv) > 2 else ROOT / "web/screenshots")


class Proxy:
    """Stands between the page and the API, so the line can be cut without stopping either."""

    def __init__(self):
        self.up, self.open = True, set()

    async def serve(self):
        self.server = await asyncio.start_server(self.join, "127.0.0.1", 8010)

    async def join(self, reader, writer):
        if not self.up:
            return writer.close()
        there_reader, there_writer = await asyncio.open_connection("127.0.0.1", 8000)
        self.open |= {writer, there_writer}
        await asyncio.gather(self.copy(reader, there_writer), self.copy(there_reader, writer), return_exceptions=True)

    async def copy(self, reader, writer):
        try:
            while data := await reader.read(65536):
                writer.write(data)
                await writer.drain()
        finally:
            writer.close()

    def cut(self):
        self.up = False
        for writer in self.open:
            writer.transport.abort()
        self.open.clear()


def ask(path):
    with urllib.request.urlopen(API + path, timeout=10) as answer:
        return json.load(answer)


def newest():
    return (ask("/incidents?limit=1")["items"] or [{"incident_id": None}])[0]


async def break_it(fault):
    process = await asyncio.create_subprocess_exec(PYTHON, "manage.py", "break", fault, cwd=ROOT, stdout=asyncio.subprocess.DEVNULL)
    assert await process.wait() == 0


async def follow(page, before, began, wanted, during=None):
    """Note everything the page shows, in order, until the verdict is there."""
    seen, runs = [], 0
    while time.monotonic() - began < 150:
        text = await page.inner_text("main")
        shown = re.search(r"INC-\d+", text)
        if not shown or shown[0] == before:
            await asyncio.sleep(0.05)
            continue
        stage = await page.locator(".progress li.now strong").all_inner_texts()
        state = (stage[0] if stage else (await page.locator(".right .verdict").all_inner_texts() or ["?"])[0])
        filled = len(re.findall(r"\d%\s+(?:Wrong|Normal)", text))
        if not seen or seen[-1][1:] != (state, filled):
            seen.append((round(time.monotonic() - began, 1), state, filled))
            print("  ", *seen[-1], flush=True)
        if during and state == "Replay" and filled > runs:
            runs = filled
            await during(filled)
        if state == wanted:
            return shown[0], seen
        await asyncio.sleep(0.05)
    raise AssertionError(f"The page never showed {wanted}: {seen}")


async def main():
    SHOTS.mkdir(parents=True, exist_ok=True)
    proxy = Proxy()
    await proxy.serve()
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page(viewport={"width": 1920, "height": 1080})
        problems = []
        page.on("pageerror", lambda error: problems.append(str(error)))
        await page.goto(f"{PAGE}/live")
        await expect(page.locator(".live")).to_have_text("Live")

        print("1. One command, nothing else. Seconds since it started, stage, grid cells filled:")
        before, began = newest()["incident_id"], time.monotonic()

        async def half(filled):
            if filled == 2:
                await page.screenshot(path=SHOTS / "live-replay.png")
        command = asyncio.create_task(break_it("station_merge"))
        incident, seen = await follow(page, before, began, "Proven", half)
        await command
        assert {"Suspects", "Replay"} <= {state for _, state, _ in seen}, seen
        assert ask(f"/incidents/{incident}")["verdict"]["verdict"] == "PROVEN"
        await expect(page.get_by_text("Happening now")).to_have_count(0)
        await page.screenshot(path=SHOTS / "live-proven.png", full_page=True)

        print("2. A claim opens its evidence")
        await page.locator(".chain .tag").last.click()
        await expect(page.get_by_role("dialog")).to_contain_text("What was asked")
        assert "Run the pipeline" in await page.locator("dialog pre").first.inner_text()
        await page.screenshot(path=SHOTS / "live-evidence.png")
        await page.get_by_role("button", name="Close").click()

        print("3. Phone width")
        phone = await browser.new_page(viewport={"width": 390, "height": 844})
        for name, path in (("phone-incidents", "/"), ("phone-proven", f"/incidents/{incident}")):
            await phone.goto(PAGE + path)
            await expect(phone.locator("h1")).to_be_visible()
            await phone.wait_for_timeout(400)
            assert await phone.evaluate("document.documentElement.scrollWidth <= innerWidth"), f"{path} is too wide"
            await phone.screenshot(path=SHOTS / f"{name}.png", full_page=True)
        await phone.goto(f"{PAGE}/")

        print("4. The connection drops in the middle of the next one")

        async def drop(filled):
            if proxy.up and filled == 1:
                proxy.cut()
                await expect(page.locator(".live")).to_contain_text("Connection lost", timeout=5000)
                await page.screenshot(path=SHOTS / "live-connection-lost.png")
                await asyncio.sleep(3)
                proxy.up = True
        command = asyncio.create_task(break_it("resent_batch"))
        second, _ = await follow(page, incident, time.monotonic(), "Proven", drop)
        await command
        await expect(page.locator(".live")).to_have_text("Live")
        await page.locator(".trace summary").click()
        steps = [int(t) for t in await page.locator(".trace li > span:first-child").all_inner_texts()]
        real = [s["step_id"] for s in ask(f"/incidents/{second}/trace")["items"]]
        assert steps == real == list(range(1, len(real) + 1)), "a step was lost or repeated"
        print(f"   {len(steps)} steps, each shown once")
        await expect(phone.locator("tbody tr").first).to_contain_text(second)      # the list had it without a reload
        await expect(phone.locator("tbody tr").first).to_contain_text("Proven")
        await page.goto(f"{PAGE}/saved")
        await expect(page.locator(".saved")).to_have_text("Saved run")
        await page.goto(f"{PAGE}/")
        await page.wait_for_selector("tbody tr")
        await page.screenshot(path=SHOTS / "live-incidents.png")
        assert problems == [], problems
        await browser.close()
    print("Passed")


asyncio.run(main())
