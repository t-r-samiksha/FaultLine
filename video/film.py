"""Film the real product. Every scene lasts as long as its words, and every number that is spoken is first found on the screen.

    python video/film.py FOLDER_OF_A_FRESH_CLONE PYTHON_WITH_THE_LIBRARIES [scene ...]

FOLDER is a clone in which `docker compose build` was run once, with web/dist and the .env of the demo. Port 5434, 5435, 8000,
8001 and 8020 must be free, and Demo Courier's database must run. Set COMPOSE_PROJECT_NAME to keep other containers apart.
"""
import asyncio
import base64
import html
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.async_api import async_playwright, expect

from scenes import GAP, HERE, WORK, scenes

CLONE, PYTHON, ONLY = Path(sys.argv[1]), sys.argv[2], sys.argv[3:]
SIZE = {"width": 1920, "height": 980}       # the captions go under the picture, so they never cover it
MINI = os.getenv("MINI_URL", "http://127.0.0.1:8000")
COURIER, SITE = "http://127.0.0.1:8001", "http://127.0.0.1:8020"
SECONDS, TEXT = json.loads((WORK / "seconds.json").read_text()), scenes()

HELPERS = """() => {
  if (window.moveCursor) return;
  const make = (style, text = '') => { const e = document.createElement('div'); e.popover = 'manual'; e.textContent = text;
    Object.assign(e.style, { position: 'fixed', margin: 0, border: 0, inset: 'auto', overflow: 'visible', pointerEvents: 'none' }, style); document.documentElement.append(e); e.showPopover(); return e; };
  const cursor = make({ width: '34px', height: '34px', borderRadius: '50%', background: 'rgba(255, 196, 0, .55)', boxShadow: '0 0 0 3px #17212b', transition: 'left .55s ease, top .55s ease', left: '960px', top: '900px', opacity: 0 });
  window.moveCursor = (x, y) => { cursor.hidePopover(); cursor.showPopover(); cursor.style.opacity = 1; cursor.style.left = x - 17 + 'px'; cursor.style.top = y - 17 + 'px'; };
  const badge = make({ left: '50%', top: '14px', transform: 'translateX(-50%)', background: '#ffd968', color: '#17212b', font: '700 30px "Segoe UI", sans-serif', padding: '6px 24px', display: 'none' });
  window.spedUp = (text) => { badge.textContent = text; badge.style.display = text ? 'block' : 'none'; };
  document.body.style.transition = 'transform .8s ease'; document.body.style.transformOrigin = '0 0';
  window.zoomTo = (e, scale) => { window.scrollTo(0, 0); const now = new DOMMatrix(getComputedStyle(document.body).transform); const r = e.getBoundingClientRect();
    const x = (r.x - now.e) / now.a, y = (r.y - now.f) / now.a, w = r.width / now.a, h = r.height / now.a; const s = Math.min(scale, 1800 / w, 900 / h);
    const place = (from, size, room, all) => Math.min(0, Math.max(room - all * s, room / 2 - (from + size / 2) * s));
    document.body.style.transform = `translate(${place(x, w, innerWidth, document.body.scrollWidth)}px, ${place(y, h, innerHeight, document.body.scrollHeight)}px) scale(${s})`; };
  window.zoomOut = () => { document.body.style.transform = 'none'; };
}"""


class Scene:
    """One browser window that is filmed. A picture is saved whenever the screen changes."""

    def __init__(self, browser, name: str):
        self.browser, self.name, self.frames, self.fast, self.cues, self.folder = browser, name, [], [], [], WORK / "frames" / name

    async def __aenter__(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        for old in self.folder.glob("*.jpg"):
            old.unlink()
        self.page = await self.browser.new_page(viewport=SIZE)
        return self

    async def film(self):
        """Start after the first page has loaded."""
        await self.page.evaluate(HELPERS)
        self.film_line = await self.page.context.new_cdp_session(self.page)

        async def keep(event):
            path = self.folder / f"{len(self.frames):05d}.jpg"
            path.write_bytes(base64.b64decode(event["data"]))
            self.frames.append((event["metadata"]["timestamp"], path.name))
            await self.film_line.send("Page.screencastFrameAck", {"sessionId": event["sessionId"]})
        self.film_line.on("Page.screencastFrame", lambda event: asyncio.ensure_future(keep(event)))
        await self.film_line.send("Page.startScreencast", {"format": "jpeg", "quality": 93, "everyNthFrame": 2})
        self.start = time.time()
        await asyncio.sleep(0.5)

    async def __aexit__(self, kind, *_):
        if kind is None:
            await asyncio.sleep(0.3)
            (self.folder / "scene.json").write_text(json.dumps({"start": self.start, "end": time.time(), "frames": self.frames, "fast": self.fast, "cues": self.cues}))
            print(f"{self.name}: {len(self.frames)} pictures, {time.time() - self.start:.1f} s filmed", flush=True)
        await self.page.close()

    async def say(self, n: int, *actions):
        """Do the actions while paragraph n is spoken, then wait until it has ended."""
        self.cues.append((time.time(), n))
        ends = time.time() + SECONDS[f"{self.name}-{n}"] + GAP
        for action in actions:
            await action
        await asyncio.sleep(max(0, ends - time.time()))

    async def sped_up(self, times: int, work):
        """Waiting that the video shows faster, with a label on the screen."""
        await self.page.evaluate("t => spedUp(t)", f"Sped up {times}x")
        began = time.time()
        result = await work
        self.fast.append((began, time.time(), times))
        await self.page.evaluate("spedUp('')")
        return result

    async def point(self, spot, wait: float = 0, click: bool = False):
        await asyncio.sleep(wait)
        box = await spot.bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        await self.page.evaluate("([x, y]) => moveCursor(x, y)", [x, y])
        await asyncio.sleep(0.7)
        if click:
            await spot.click()
            await self.page.wait_for_load_state()
            await self.page.evaluate(HELPERS)           # a click can open another page
            await self.page.evaluate("([x, y]) => moveCursor(x, y)", [x, y])

    async def zoom(self, spot, scale: float, wait: float = 0):
        await asyncio.sleep(wait)
        await spot.evaluate("(e, s) => zoomTo(e, s)", scale)
        await asyncio.sleep(0.9)

    async def out(self, wait: float = 0):
        await asyncio.sleep(wait)
        await self.page.evaluate("zoomOut()")
        await asyncio.sleep(0.9)

    async def shows(self, text: str):
        """A spoken number must be on the screen."""
        await expect(self.page.locator("body")).to_contain_text(text, timeout=1000)

    # --- The stage: terminal, file and cards ---

    async def stage(self, part: str, inner: str = "", look: str = ""):
        await self.page.goto((HERE / "stage.html").as_uri())
        await self.page.evaluate("([p, h, c]) => { const e = document.getElementById(p); e.hidden = false; e.innerHTML = h; e.className = c; repaint(); }", [part, inner, look])

    async def write(self, text: str, look: str = ""):
        await self.page.evaluate("([t, c]) => { const s = document.createElement(c === 'b' ? 'b' : 'span'); s.className = c; s.textContent = t; const t2 = document.getElementById('terminal'); t2.append(s); t2.scrollTop = t2.scrollHeight; repaint(); }", [text, look])

    async def type(self, command: str):
        await self.write("\n> ")
        for start in range(0, len(command), 3):
            await self.write(command[start:start + 3], "b")
            await asyncio.sleep(0.05)
        await self.write("\n")

    async def run(self, command: list[str], shown: str | None = None, keep=lambda line: True):
        """Run a real command and show each line when it is written."""
        await self.type(shown or " ".join(command))
        process = await asyncio.create_subprocess_exec(*command, cwd=CLONE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        lines = []
        async for line in process.stdout:
            lines.append(line.decode("utf-8", "replace").rstrip())
            if keep(lines[-1]) and not self.page.is_closed():        # a command can last longer than its scene
                await self.write(lines[-1] + "\n")
        assert await process.wait() == 0, lines[-5:]
        return lines


def ask(url: str):
    with urllib.request.urlopen(url, timeout=10) as answer:
        return json.load(answer)


async def newest(api: str, after: str | None = None, over: bool = True) -> dict:
    """Wait for an incident that is not `after`."""
    while True:
        try:
            rows = await asyncio.to_thread(ask, f"{api}/api/v1/incidents?limit=1")
            row = (rows["items"] or [None])[0]
            if row and row["incident_id"] != after and (not over or row["status"] in ("verdict_ready", "closed_false_alarm", "failed")):
                return row
        except OSError:
            pass
        await asyncio.sleep(0.15)


def compose(*words: str) -> list[str]:
    return ["docker", "compose", *words]


async def quiet(command: list[str], **more):
    process = await asyncio.create_subprocess_exec(*command, cwd=CLONE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **more)
    out, _ = await process.communicate()
    assert process.returncode == 0, out.decode("utf-8", "replace")[-800:]
    return out.decode("utf-8", "replace")


async def first_company(browser):
    """Scenes start, notice, proof, evidence, hook and honesty, in the order in which they happen."""
    await quiet(compose("down", "-v"))          # start without earlier reports
    async with Scene(browser, "start") as s:
        await s.stage("terminal")
        await s.film()
        ready = asyncio.ensure_future(s.run(compose("up", "--build", "-d"), "docker compose up --build -d", lambda line: "Container" in line or "Built" in line))
        await s.say(0)
        if not ready.done():
            await s.sped_up(8, ready)
        await ready
        before = await newest(MINI)
        assert before["result"] == "normal", before
        breaking = asyncio.ensure_future(s.run(compose("run", "--rm", "platform", "break", "station_merge"), None, lambda line: "Container" not in line))
        await s.say(1)
    async with Scene(browser, "notice") as s:
        await s.page.goto(f"{MINI}/live")
        await expect(s.page.get_by_role("heading", name="No incident")).to_be_visible()
        await s.film()
        found = await s.sped_up(8, newest(MINI, before["incident_id"], over=False))
        await breaking
        first = found["incident_id"]
        await expect(s.page.locator("body")).to_contain_text(first)
        await s.say(0)
        await s.say(1, s.point(s.page.get_by_role("heading", name="Where it breaks", exact=True), 3.2), s.point(s.page.get_by_role("heading", name="Suspects", exact=True), 1.5))
        await s.say(2, s.point(s.page.get_by_role("heading", name="Proof", exact=True)))
        row = await newest(MINI, before["incident_id"])
        assert row["verdict"] == "PROVEN", row
    proof = "section:has(> h2:text-is('Proof'))"
    async with Scene(browser, "proof") as s:
        await s.page.goto(f"{MINI}/incidents/{first}")
        cells = s.page.locator(f"{proof} tbody td")
        await cells.first.wait_for()
        await s.film()
        await s.shows("96.4%"), await s.shows("87.7%")
        await s.say(0, s.zoom(s.page.locator(proof), 2.6), s.point(cells.nth(1), 1), s.point(cells.nth(2), 0.8))
        await s.say(1, s.point(cells.nth(3)))
        await s.say(2, s.out(), s.zoom(s.page.locator(".title"), 1.7), s.point(s.page.locator(".verdict").first))
    async with Scene(browser, "evidence") as s:
        await s.page.goto(f"{MINI}/incidents/{first}")
        why = s.page.locator("section:has(> h2:text-is('Why'))")
        await why.wait_for()
        await why.evaluate("e => window.scrollTo(0, e.offsetTop - 200)")
        await s.film()
        await s.shows("173")
        await s.say(0, s.point(why.get_by_role("button").last, 0.6, click=True))
        await s.page.keyboard.press("Escape")
        await s.say(1, s.zoom(s.page.locator("section:has(> h2:text('Impact'))"), 2.4), s.point(s.page.locator("section:has(> h2:text('Impact')) tbody tr").first))
        helper = s.page.locator(".assistant")
        await s.say(2, s.out(), s.zoom(helper, 2), s.point(helper.get_by_text("Instructions found in the data").first, 4))
    async with Scene(browser, "hook") as s:
        await s.stage("terminal")
        await s.film()
        lines = asyncio.ensure_future(s.run(compose("run", "--rm", "platform", "status"), None, lambda line: "Container" not in line))
        await s.say(0)
        printed = await lines
        assert all(any(day in line and pct in line for line in printed) for day, pct in (("2027-01-11", "96.1%"), ("2027-01-12", "87.7%")))
        await s.shows("Failed jobs: 0")
        await s.say(1)
        await s.stage("card", "<h1>FAULTLINE</h1><p>finds which changes broke a business number, and proves it.</p><p class=small>All companies and data in this video are invented.</p>")
        await s.say(2)
    before = await newest(MINI)
    await quiet(compose("run", "--rm", "platform", "break", "hub_storm"))
    storm = await newest(MINI, before["incident_id"])
    async with Scene(browser, "honesty") as s:
        await s.page.goto(f"{MINI}/incidents/{storm['incident_id']}")
        chart = s.page.locator("section:has(> h2:text('by day'))")
        await chart.wait_for()
        await s.film()
        await s.shows("82.6%"), await s.shows("No known change caused this"), await s.shows("real delay"), await s.shows("297 of 297 late parcels also left their hub")
        await s.say(0, s.zoom(chart, 1.9))
        await s.say(1, s.out(), s.zoom(s.page.locator("section:has(> h2:text-is('What we know'))"), 1.7))
        await s.say(2, s.out(), s.zoom(s.page.locator(".title"), 1.6), s.point(s.page.locator(".verdict").first))


async def second_company(browser):
    """Scenes courier, connector, second and close."""
    env = os.environ | {"LLM_ENABLED": "false"}
    assert not list((CLONE / "runs").glob("INC-*.json")), "the clone holds earlier reports"
    site = subprocess.Popen([PYTHON, "-m", "demo_courier_site"], cwd=CLONE)
    api = None
    try:
        await quiet([PYTHON, "manage_demo_courier.py", "setup"])
        await quiet([PYTHON, "manage_demo_courier.py", "break", "double_tap"])
        async with Scene(browser, "courier") as s:
            await s.page.goto(f"{SITE}/ops")
            await s.film()
            await s.shows("85.0%")
            await s.say(0, s.point(s.page.locator(".figure b"), 1.5))
            await s.page.goto(f"{SITE}/track")
            await s.page.evaluate(HELPERS)
            await s.point(s.page.locator(".try a").first, click=True)
            await s.page.locator(".route").wait_for()
            await s.page.evaluate(HELPERS)
            await s.shows("Handed over at the door"), await s.shows("not delivered on the first visit")
            await s.say(1, s.zoom(s.page.locator("main"), 1.35), s.point(s.page.get_by_text("Handed over at the door")), s.point(s.page.locator(".counted b"), 1.2))
        connector = "faultline/connectors/demo_courier.py"
        lines = (CLONE / connector).read_text(encoding="utf-8").splitlines()
        assert len(lines) == 266
        added = (await quiet(["git", "log", "--diff-filter=A", "--format=%h", "--", connector])).split()[-1]
        async with Scene(browser, "connector") as s:
            await s.stage("file", f"<h1>{connector}, {len(lines)} lines</h1><div>" + "\n".join(f"<i>{n}</i>{html.escape(line)}" for n, line in enumerate(lines, 1)) + "</div>")
            await s.film()
            await s.say(0, scroll(s, 4.6), s.stage("terminal"),
                        s.run(["git", "diff", "--stat", f"{added}~1", added, "--", "faultline/engine"], None), s.write("(nothing: no line of the engine changed)\n"))
        api = subprocess.Popen([PYTHON, "-m", "faultline.api", "--platform", "demo_courier", "--port", "8001"], cwd=CLONE, env=env)
        while True:
            try:
                ask(f"{COURIER}/api/v1/health")
                break
            except OSError:
                await asyncio.sleep(0.1)
        async with Scene(browser, "second") as s:
            await s.page.goto(f"{COURIER}/live")
            await s.film()
            row = await newest(COURIER)
            assert row["verdict"] == "PROVEN" and len(row["causes"]) == 2, row
            grid = s.page.locator("section:has(> h2:text-is('Proof'))")
            await grid.wait_for()
            await s.shows("85%")
            await s.say(0, s.zoom(s.page.locator(".title"), 1.5), s.out(1.6), s.zoom(grid, 2.4), s.point(grid.locator("tbody td").nth(3)))
            rows = [r for path in sorted((HERE.parent / "bench").glob("results-*.json")) for r in json.loads(path.read_text(encoding="utf-8"))]
            right = {m: sum(r[m]["grade"] == "right" for r in rows) for m in ("llm_alone", "without_replay", "faultline")}
            assert right["faultline"] == len(rows) == 19, right
            await s.stage("card", f"<h1>{right['faultline']} of {len(rows)} faults right</h1><table>"
                          f"<tr><td>{right['faultline']} of {len(rows)}</td><td>FAULTLINE</td></tr><tr><td>{right['without_replay']} of {len(rows)}</td><td>FAULTLINE without replay</td></tr>"
                          f"<tr><td>{right['llm_alone']} of {len(rows)}</td><td>A language model alone, with the same evidence</td></tr></table>"
                          "<p class=small>We wrote these faults ourselves. Not tested on a real company. Every miss is in docs/RESULTS.md.</p>")
            await s.say(1)
        async with Scene(browser, "close") as s:
            await s.stage("card", "<table><tr><td>PROVEN</td><td>undoing the changes fixes the number</td></tr><tr><td>SUPPORTED</td><td>other evidence agrees</td></tr>"
                          "<tr><td>NOT CAUSED BY A KNOWN CHANGE</td><td>such as a real delay</td></tr><tr><td>INSUFFICIENT EVIDENCE</td><td>and it lists what is missing</td></tr></table>")
            await s.film()
            await s.say(0)
            await s.stage("card", "<h1>The LLM suggests.<br>Our code proves.<br>A human decides.</h1><p>github.com/t-r-samiksha/FaultLine</p><p class=small>All companies and data in this video are invented.</p>")
            await s.say(1)
            await asyncio.sleep(1)
    finally:
        for process in (site, api):
            if process:
                process.terminate()


async def scroll(scene: Scene, seconds: float):
    """Scroll a file from its first line to its last."""
    await scene.page.evaluate("s => { const d = document.querySelector('#file div'); d.style.transition = `margin-top ${s - .6}s ease-in-out .4s`; d.style.marginTop = -(d.offsetHeight - 900) + 'px'; }", seconds)
    await asyncio.sleep(seconds)


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        for part in (first_company, second_company):
            if not ONLY or part.__name__ in ONLY:
                await part(browser)


asyncio.run(main())
