"""Film the real software and the drawings. Each scene lasts as long as its words, and every spoken number is first found on the screen.

    python video/film.py [scene ...]

The company's website must run on port 8010 and FAULTLINE on port 8000, with a healthy start and the AI turned on.
The scenes are filmed in the order in which things happen, and join.py puts them in the order of script.md.
"""
import asyncio
import base64
import json
import re
import sys
import time
import urllib.request
from datetime import date

from playwright.async_api import async_playwright, expect

from scenes import GAP, HERE, WORK, scenes, values

SIZE, ONLY = {"width": 1920, "height": 980}, sys.argv[1:]       # the captions go under the picture, so they never cover it
SITE, FAULTLINE = "http://127.0.0.1:8010", "http://127.0.0.1:8000"
SECONDS, TEXT, VALUES = json.loads((WORK / "seconds.json").read_text()), scenes(), values()

HELPERS = """() => {
  if (window.moveCursor) return;
  const make = (style, text = '') => { const e = document.createElement('div'); e.popover = 'manual'; e.textContent = text;
    Object.assign(e.style, { position: 'fixed', margin: 0, border: 0, inset: 'auto', overflow: 'visible', pointerEvents: 'none' }, style); document.documentElement.append(e); e.showPopover(); return e; };
  const cursor = make({ width: '34px', height: '34px', borderRadius: '50%', background: 'rgba(255, 196, 0, .55)', boxShadow: '0 0 0 3px #17212b', transition: 'left .55s ease, top .55s ease', left: '960px', top: '900px', opacity: 0 });
  window.moveCursor = (x, y) => { cursor.hidePopover(); cursor.showPopover(); cursor.style.opacity = 1; const z = Number(document.documentElement.style.zoom || 1); cursor.style.left = x / z - 17 + 'px'; cursor.style.top = y / z - 17 + 'px'; };
  const badge = make({ left: '50%', top: '14px', transform: 'translateX(-50%)', background: '#ffd968', color: '#17212b', font: '700 30px "Segoe UI", sans-serif', padding: '6px 24px', display: 'none' });
  window.spedUp = (text) => { badge.textContent = text; badge.style.display = text ? 'block' : 'none'; };
  document.body.style.transition = 'transform .8s ease'; document.body.style.transformOrigin = '0 0';
  window.zoomTo = (e, scale) => { window.scrollTo(0, 0); const now = new DOMMatrix(getComputedStyle(document.body).transform); const r = e.getBoundingClientRect();
    const x = (r.x - now.e) / now.a, y = (r.y - now.f) / now.a, w = r.width / now.a, h = r.height / now.a; const s = Math.min(scale, 1800 / w, 900 / h);
    const place = (from, size, room, all) => Math.min(0, Math.max(room - all * s, room / 2 - (from + size / 2) * s));
    document.body.style.transform = `translate(${place(x, w, innerWidth, document.body.scrollWidth)}px, ${place(y, h, innerHeight, document.body.scrollHeight)}px) scale(${s})`; };
  // The recorder gets a picture only when the screen changes, and can miss a single change. So two pixels change ten times a second.
  const tick = make({ right: 0, bottom: 0, width: '2px', height: '2px' }); let n = 0;
  setInterval(() => { tick.style.background = n++ % 2 ? '#e8edf0' : '#e9eef1'; }, 100);
  // For a wide page: larger text, laid out again, instead of the same page cut off.
  window.closeUp = (e, size) => { zoomOut(); document.documentElement.style.zoom = size; e.scrollIntoView({ block: 'center', behavior: 'smooth' }); };
  window.zoomOut = () => { document.body.style.transform = 'none'; };
}"""


class Scene:
    """One browser window that is filmed. A picture is saved whenever the screen changes."""

    def __init__(self, browser, name: str):
        self.browser, self.name, self.frames, self.fast, self.cues, self.saving, self.folder = browser, name, [], [], [], set(), WORK / "frames" / name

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

        def start_keeping(event):
            task = asyncio.ensure_future(keep(event))
            self.saving.add(task)
            task.add_done_callback(self.saving.discard)
        self.film_line.on("Page.screencastFrame", start_keeping)
        await self.film_line.send("Page.startScreencast", {"format": "jpeg", "quality": 93, "everyNthFrame": 2})
        self.start = time.time()
        self.fast.clear()           # nothing before the first picture counts
        await asyncio.sleep(0.3)

    async def __aexit__(self, kind, *_):
        if kind is None:
            await asyncio.sleep(0.3)
            await self.film_line.send("Page.stopScreencast")
            while self.saving:          # every picture is saved and answered before the page closes
                await asyncio.gather(*self.saving)
            (self.folder / "scene.json").write_text(json.dumps({"start": self.start, "end": time.time(), "frames": self.frames, "fast": self.fast, "cues": self.cues}))
            print(f"{self.name}: {len(self.frames)} pictures, {time.time() - self.start:.1f} s filmed", flush=True)
        await self.page.close()

    async def say(self, n: int, *actions):
        """Do the actions while paragraph n is spoken, then wait until it has ended."""
        self.cues.append((time.time(), n))
        ends, cuts = time.time() + SECONDS[f"{self.name}-{n}"] + GAP, len(self.fast)
        for action in actions:
            await action
        ends += sum((end - began) * (1 - 1 / times) for began, end, times in self.fast[cuts:])       # what is cut out is not heard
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

    async def close_up(self, spot, size: float = 1.8, wait: float = 0):
        await asyncio.sleep(wait)
        if await self.page.evaluate("!['', 'none'].includes(document.body.style.transform)"):
            await self.out()            # the place of the spot is known only after the zoom has ended
        await spot.evaluate("(e, s) => closeUp(e, s)", size)
        await asyncio.sleep(0.9)

    async def out(self, wait: float = 0):
        await asyncio.sleep(wait)
        await self.page.evaluate("zoomOut()")
        await asyncio.sleep(0.9)

    async def shows(self, text: str):
        """A spoken number must be on the screen."""
        await expect(self.page.locator("body")).to_contain_text(text, timeout=1000)

    # --- Drawings ---

    async def draw(self, name: str, *parts: str):
        """These parts are there from the first picture on."""
        await self.page.goto((HERE / "drawings.html").as_uri())
        await self.page.evaluate("([n, v, p]) => { draw(n, v); show(...p); }", [name, VALUES, parts])
        await self.page.evaluate(HELPERS)
        await asyncio.sleep(0.8)

    async def js(self, code: str, wait: float = 0):
        await asyncio.sleep(wait)
        await self.page.evaluate(code)

    async def open(self, address: str, ready: str):
        """Another real page in the same scene. Its loading is cut out."""
        began = time.time()
        await self.page.goto(address)
        await self.page.locator(ready).first.wait_for()
        await self.page.evaluate(HELPERS)
        await asyncio.sleep(0.15)
        self.fast.append((began, time.time(), 1000))

    def box(self, title: str):
        return self.page.locator(f"section:has(> h2:text('{title}'))").first


def ask(path: str) -> dict:
    with urllib.request.urlopen(f"{FAULTLINE}/api/v1{path}", timeout=10) as answer:
        return json.load(answer)


async def newest(after: str | None = None, over: bool = True) -> dict:
    """Wait for an incident that is not `after`."""
    while True:
        row = ((await asyncio.to_thread(ask, "/incidents?limit=1"))["items"] or [None])[0]
        if row and row["incident_id"] != after and (not over or row["status"] in ("verdict_ready", "closed_false_alarm", "closed_report_only", "failed")):
            return await asyncio.to_thread(ask, f"/incidents/{row['incident_id']}")
        await asyncio.sleep(0.2)


async def press(browser, button: str, path: str = "/controls") -> None:
    """Press a real button of the company's website and wait until its work is done. Not filmed."""
    page = await browser.new_page()
    await page.goto(SITE + path)
    await page.get_by_role("button", name=button, exact=True).click()
    await page.locator(".work.busy").wait_for(timeout=10_000)
    await page.locator(".work:not(.busy)").wait_for(timeout=200_000)
    await page.close()


def is_value(name: str, seen) -> None:
    assert str(VALUES[name]) == str(seen), f"values.json says {name} = {VALUES[name]}, and the software shows {seen}"


async def healthy(browser) -> str:
    """Back to the healthy start. Returns the newest incident, so the next one can be recognised."""
    await asyncio.sleep(4)          # the watcher looks every 3 seconds, so an unfinished run is known now
    before = (await newest())["incident_id"]
    await press(browser, "Back to healthy")
    return (await newest(before))["incident_id"]


def film(name: str) -> bool:
    return not ONLY or name in ONLY


async def main_story(browser):
    before = await healthy(browser)
    page = await browser.new_page()
    await page.goto(f"{SITE}/track")
    parcel = (await page.locator("a[href*='parcel=T']").first.get_attribute("href")).split("parcel=")[1]
    await page.close()
    await press(browser, "Merge two stations")
    before = (await newest(before))["incident_id"]
    async with Scene(browser, "with") as s:
        await s.open(f"{FAULTLINE}/live", "h1")
        await s.film()
        team_b = asyncio.ensure_future(press(browser, "Tidy up the SQL"))

        async def starts():
            found = (await newest(before, over=False))["incident_id"]
            await expect(s.page.locator("body")).to_contain_text(found, timeout=20_000)
            await expect(s.page.locator("body")).to_contain_text("% with promised_time", timeout=60_000)
            return found
        opened = asyncio.ensure_future(starts())
        await s.say(0, s.sped_up(8, opened), s.zoom(s.box("by day"), 1.9))
        incident = opened.result()
        await s.say(1, s.zoom(s.box("Where it breaks"), 1.9), s.point(s.page.get_by_text("First wrong step"), 1))
        await expect(s.page.locator(".suspects li").first).to_be_visible(timeout=60_000)
        await s.say(2, s.zoom(s.page.locator(".suspects li").nth(2), 1.9), s.zoom(s.page.locator(".suspects li").nth(2), 1.9, 0.3))      # again, because the page grows
        await team_b
    report = await newest(before)
    assert report["verdict"]["verdict"] == "PROVEN" and len(report["verdict"]["cause_ids"]) == 2, report["verdict"]
    group = {g["name"]: g["records"] for g in report["impact"]["groups"]}
    recent = [x for x in report["suspects"] if not x["older"]]
    is_value("wrongly_late", group["wrongly_bad"]), is_value("normal", round(report["detection"]["expected"]))
    is_value("bad", round(report["detection"]["actual"])), is_value("changes", len(recent))
    VALUES["change_list"] = [x["summary"].split(";")[0] for x in recent]
    assert report["incident_id"] == incident, (report["incident_id"], incident)
    page = f"{FAULTLINE}/incidents/{incident}"

    if film("problem"):
        async with Scene(browser, "problem") as s:
            await s.draw("problem", "small", "ground", "door", "parcel")
            await s.film()
            await s.say(0, s.js("show('promise')", 0.8), s.js("go('parcel', {left: '1230px'}); show('clock', 'time')", 2), s.js("show('stamp')", 1.8))
            await s.open(f"{SITE}/track?parcel={parcel}", ".stamp")
            await s.shows(f"at {VALUES['time']}"), await s.shows("by 12:00")
            await s.say(1, s.zoom(s.page.locator(".ticket"), 1.7), s.point(s.page.locator(".stamp")))
            await s.draw("many", "t")
            await s.say(2, s.js("show('all', 'n')", 1.2))
    if film("alert"):
        async with Scene(browser, "alert") as s:
            await s.open(SITE, ".alarm")
            await s.film()
            await s.say(0, s.zoom(s.page.locator(".alarm"), 1.7), s.zoom(s.page.locator(".trend"), 1.6, 2.6))
            await s.open(f"{SITE}/pipeline", "table")
            await s.say(1, s.zoom(s.page.locator("table").first, 1.7), s.point(s.page.locator("tbody tr").nth(2).locator("td").nth(2)))
            await s.open(SITE, ".alarm")
            await s.say(2, s.zoom(s.page.locator(".today"), 1.7))
    if film("cause"):
        async with Scene(browser, "cause") as s:
            await s.draw("cause", "join", "s7", "s8")
            await s.film()
            await s.say(0, s.js("go('s7', {left: '290px'}); go('s8', {left: '290px'})", 3), s.js("hide('s7', 's8'); show('s70')", 0.6))
            await s.say(1, s.js("show('l1', 'lookup')", 1), s.js("show('l2', 'promise')", 1.6), s.js("show('parcel', 'verdict'); go('parcel', {}, 'ok')", 0.6))
            await s.js("hide('join', 'parcel', 'verdict'); show('tidy')")
            await s.say(2, s.js("go('lookup', {}, 'gone')", 2.6), s.js("hide('lookup')", 0.6))
            await s.js("hide('tidy'); show('both')")
            await s.say(3, s.js("hide('l2', 'promise'); show('hole')", 1), s.js("show('standard')", 4))
            await s.say(4, s.js("show('parcel', 'late'); go('parcel', {}, 'late')"))
    if film("without"):
        async with Scene(browser, "without") as s:
            await s.draw("without", "t", "who")
            await s.film()
            await s.say(0, s.js("show('list')", 1.6))
            await s.say(1, s.js("show('a')", 1), s.js("show('b')", 3.4))
            await s.say(2, s.js("show('x')", 0.4), s.js("show('q')", 3))
    if film("proof"):
        async with Scene(browser, "proof") as s:
            await s.draw("copy", "t", "real", "realp")
            await s.film()
            await s.say(0, s.js("show('wall', 'copy')", 3.4), s.js("show('s1', 's2')", 3))
            await s.open(page, "table.grid")
            cells = s.page.locator("table.grid tbody td")
            await s.shows("96.4%"), await s.shows("87.7%")
            await s.zoom(s.box("Proof"), 2.4)
            await s.say(1, s.point(cells.nth(0)), s.point(cells.nth(2), 1), s.point(cells.nth(1), 1))
            await s.say(2, s.point(cells.nth(3)))
    if film("evidence"):
        async with Scene(browser, "evidence") as s:
            await s.open(page, "table.impact")
            await s.film()
            await s.say(0, s.zoom(s.box("Impact"), 2.2), s.point(s.page.locator("table.impact tbody tr").first), s.out(1.6),
                        s.point(s.box("Impact").get_by_role("button").first, 0, click=True))
            await s.page.keyboard.press("Escape")
            assert report["report"]["written_by"] == "llm", "the AI must be on"
            orders = s.page.locator(".assistant").get_by_text("Instructions found in the data").first
            await s.say(1, s.zoom(s.box("In plain words"), 1.9), s.zoom(s.page.locator(".assistant"), 1.9, 3.4), s.point(orders))
    async with Scene(browser, "fix") as s:
        await s.open(f"{page}/approval", "h1")
        await s.close_up(s.page.locator("h1"))
        await s.film()
        rows = s.page.locator("table.fixes tbody tr")
        await s.say(0, s.point(s.page.get_by_role("button", name="Draft and test fixes"), 0, click=True), s.sped_up(8, rows.first.wait_for(timeout=240_000)), s.close_up(rows.nth(0), 1.6), s.point(rows.nth(0).get_by_text("Recommended")))
        hidden = re.search(r"(\d+) parcels that really were late", await rows.nth(1).inner_text())[1]
        is_value("hidden", hidden)
        await s.say(1, s.close_up(rows.nth(1), 1.6), s.point(rows.nth(1).get_by_text("really were late")), s.point(rows.nth(1).get_by_text("Rejected"), 1.5))
        approve = s.page.get_by_role("button", name=re.compile("Approve this patch"))
        await s.say(2, s.close_up(approve), s.point(approve, 0.4, click=True))
        async with s.page.expect_download() as download:
            await s.page.get_by_role("link", name="Download the approved patch").click()
        patch = WORK / f"{incident}.patch"
        await (await download.value).save_as(patch)
        await s.open(f"{SITE}/pipeline", "#patchfile")
        await s.page.get_by_label("Patch file").set_input_files(patch)
        await expect(s.page.locator("textarea[name=patch]")).not_to_have_value("")
        await s.close_up(s.page.get_by_role("button", name="Deploy and run"), 1.6)
        await s.point(s.page.get_by_role("button", name="Deploy and run"), 0, click=True)
        await s.page.locator(".work.busy").wait_for(timeout=10_000)
        await s.close_up(s.page.locator(".work"), 1.6)
        await s.sped_up(8, s.page.locator(".work:not(.busy)").wait_for(timeout=200_000))
        await s.open(SITE, ".big")
        await s.shows("96.4%")
        saying = asyncio.ensure_future(s.say(3, s.zoom(s.page.locator(".today"), 1.7), s.open(f"{SITE}/track?parcel={parcel}", ".stamp.good"),
                                             s.zoom(s.page.locator(".ticket"), 1.7)))
        await saying


async def not_obvious(browser):
    before = await healthy(browser)
    await press(browser, "Merge that nobody logged")
    report = await newest(before)
    rounds = report["rounds"]
    assert report["verdict"]["verdict"] == "PROVEN" and rounds[-1]["check_id"] == "test_older_changes", rounds
    assert (rounds[0]["chosen_by"], rounds[0]["check_id"], rounds[0]["changed"]) == ("ai", "test_noted_change", "The case is still open"), rounds
    cause = next(x for x in report["suspects"] if x["suspect_id"] in report["verdict"]["cause_ids"])
    is_value("days", (date.fromisoformat(report["detection"]["day"]) - date.fromisoformat(cause["effective_at"][:10])).days)
    async with Scene(browser, "unsure") as s:
        await s.open(f"{FAULTLINE}/incidents/{report['incident_id']}", ".rounds")
        items = s.page.locator(".rounds li")
        asked, last = items.nth(0), items.nth(len(rounds) - 1)
        await s.film()
        await s.say(0, s.zoom(s.page.locator(".suspects li").filter(has_text=cause["summary"]).first, 1.9))
        await s.say(1, s.close_up(asked, 1.7), s.point(asked.locator(".who"), 1.8))
        await s.say(2, s.close_up(last, 1.7), s.point(last.locator("dd").last), s.close_up(s.page.locator(".title"), 1.8, 0.8))


async def storm(browser):
    before = await healthy(browser)
    await press(browser, "Storm at a hub")
    report = await newest(before)
    async with Scene(browser, "real") as s:
        await s.open(f"{FAULTLINE}/incidents/{report['incident_id']}", ".title")
        await s.film()
        await s.shows("No known change caused this"), await s.shows("real delay")
        await s.say(0, s.close_up(s.box("by day"), 1.8), s.close_up(s.page.locator(".title"), 1.8, 1.6), s.point(s.page.locator(".verdict").first))


async def the_rest(browser):
    if film("connect"):
        async with Scene(browser, "connect") as s:
            await s.draw("connect", "t")
            await s.film()
            await s.say(0, s.js("show('n1', 't1')", 3))
            await s.say(1, s.js("show('n2', 't2')", 0.4), s.js("show('n3', 't3')", 4.6))
            await s.open(f"{FAULTLINE}/connect", "table.connection")
            await s.say(2, s.close_up(s.page.locator("table.connection"), 1.6), s.close_up(s.box("Best verdict"), 1.9, 3))
    if film("close"):
        async with Scene(browser, "close") as s:
            await s.draw("close", "a")
            await s.film()
            await s.say(0, s.js("show('b')", 3.6))
            await s.js("hide('a', 'b')")
            await s.say(1, s.js("show('r', 'by')", 1), s.js("show('l')", 4))
            await s.js("hide('r', 'l', 'by')")
            await s.say(2, s.js("show('e')"), s.js("show('f', 'small')", 3.5))
            await asyncio.sleep(1.2)


PARTS = {main_story: {"with", "problem", "alert", "cause", "without", "proof", "evidence", "fix"}, not_obvious: {"unsure"}, storm: {"real"}, the_rest: {"connect", "close"}}


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        for part, names in PARTS.items():
            if not ONLY or names & set(ONLY):
                await part(browser)


asyncio.run(main())
