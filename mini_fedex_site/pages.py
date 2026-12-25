"""The pages as plain HTML. Every value from the database or a visitor goes through `e`, so it can only ever be text."""
from datetime import datetime, time
from html import escape

from mini_fedex.generate import STATIONS
from mini_fedex.settings import PARCELS_PER_DAY

from .controls import PROBLEMS, SINGLE, TEAM_A, TEAM_B, possible
from .data import BOOKING_LIMIT, CLEARLY_LOWER, HUBS, SCANS, local
from .work import FAULTLINE_PAGE, work

STEPS = {"stg_scans": "Clean the scans", "int_journey": "Build each parcel's journey", "fct_on_time": "Decide: on time or late",
         "on_time_daily": "Count the day"}
STATES = {"success": ("Finished", "good"), "failed": ("Failed", "bad"), "skipped": ("Not run", "bad")}
LINKS = (("/", "Dashboard"), ("/track", "Track"), ("/parcels", "Parcels"), ("/pipeline", "Pipeline"))


def e(value) -> str:
    return escape(str(value))


def day_text(value) -> str:
    return f"{value.day} {value:%B %Y}"


def page(title: str, here: str, body: str) -> str:
    links = "".join(f'<a href="{path}"{" aria-current=page" if path == here else ""}>{text}</a>' for path, text in LINKS)
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)} | Demo Parcel Network</title><link rel="icon" href="data:,"><link rel="stylesheet" href="/site.css"></head>
<body><header><a class="name" href="/"><i></i>Demo Parcel Network</a><nav>{links}
<a class="demo" href="/controls"{" aria-current=page" if here == "/controls" else ""}>Demo controls</a></nav></header>
<main>{progress(here)}{body}</main>
<footer>Demo company, synthetic data</footer>
<script src="/site.js"></script></body></html>"""


def progress(here: str) -> str:
    """What is running now, on every page. What ran last, on the two pages that start things."""
    now = work.state()
    if not now["title"] or (not now["busy"] and here not in ("/pipeline", "/controls")):
        return '<div id="work"></div>'
    lines = "".join(f"<li><time>{seconds:.0f} s</time> {e(text)}</li>" for seconds, text in now["lines"])
    state = "is running" if now["busy"] else "stopped" if now["error"] else f"took {now['seconds']:.0f} seconds"
    error = f'<p class="bad" role="alert">{e(now["error"])}</p>' if now["error"] else ""
    return f'<div id="work"><section class="work{" busy" if now["busy"] else ""}" aria-live="polite"><h2>{e(now["title"])} {state}</h2>{error}<ol>{lines}</ol></section></div>'


def message(title: str, text: str, here: str = "") -> str:
    return page(title, here, f"<h1>{e(title)}</h1><p>{e(text)}</p>")


def updating(here: str) -> str:
    return message("New numbers are being prepared", "This page fills in by itself when they are ready.", here)


def refused(text: str) -> str:
    return page("Not possible", "", f'<h1>That is not possible</h1><p role="alert">{e(text)}.</p><p><a href="/parcels">Back to parcels</a></p>')


# --- Dashboard ---

def dashboard(d: dict) -> str:
    alarm = ""
    if d["alert"]:
        sent = work.alert
        link = (f' <a href="{FAULTLINE_PAGE}/incidents/{e(sent["incident"])}">Open {e(sent["incident"])} in FAULTLINE</a>' if sent and sent["incident"] else "")
        said = f"<p>{e(sent['text'])}.{link}</p>" if sent else ""
        what = (f"<h2>There is no number for today</h2><p>The step {e(d['failed'][0])} failed, so the number was not made. Usually it is {d['usual']}%.</p>" if d["failed"] else
                f"<h2>On-time delivery is clearly lower than usual</h2><p><b>{d['pct']}%</b> today. Usually <b>{d['usual']}%</b> on this weekday. "
                f"Failed jobs: <b>{len(d['failed'])}</b>. Every step finished.</p>")
        alarm = f'<section class="alarm" role="alert">{what}{said}</section>'
    number = f'{d["pct"]}%' if d["pct"] is not None else "No number"
    late = f'{d["late"]} of {d["parcels"]:,} parcels are counted as late' if d["pct"] is not None else "Nothing was counted for today"
    return page("Dashboard", "/", f"""{alarm}
<section class="today">
  <div><h1>Delivered on time, {day_text(d["day"])}</h1><p class="big{" bad" if d["alert"] else ""}">{number}</p></div>
  <dl><div><dt>Usual on this weekday</dt><dd>{d["usual"]}%</dd></div><div><dt>Late today</dt><dd class="late">{late}</dd></div>
  <div><dt>Last pipeline run</dt><dd class="runstate">{run_summary(d["steps"])}</dd></div></dl>
</section>
<section><h2>Last four weeks</h2>{trend(d["days"], d["usual"], d["low"])}</section>
{stations(d["stations"])}""")


def stations(rows: list[dict]) -> str:
    if not rows:
        return ""
    body = "".join(f'<tr><td>{e(r["station"])}</td><td>{r["parcels"]}</td><td class="{"bad" if r["late"] >= 3 * max(r["late_before"], 5) else ""}">{r["late"]}</td><td>{r["late_before"]}</td></tr>' for r in rows)
    return f"""<section><h2>Late parcels by station</h2><div class="wide"><table class="numbers"><thead><tr><th>Station code</th><th>Parcels today</th><th>Late today</th><th>Late a week ago</th></tr></thead>
<tbody>{body}</tbody></table></div></section>"""


def run_summary(steps: list[dict]) -> str:
    if not steps:
        return "It has not run yet"
    failed = [s["job"] for s in steps if s["status"] == "failed"]
    if failed:
        return f'<span class="bad">{e(failed[0])} failed</span>'
    return f'<span class="good">All {len(steps)} steps finished</span>, {steps[-1]["finished_at"]:%H:%M} UTC'


def trend(days: list[dict], usual: float | None, low_today: bool) -> str:
    """A line from 80% to 100%. The scale is written on it, because it does not start at zero."""
    if not days:
        return "<p>No numbers yet.</p>"
    wide, high, low = 1000, 220, 80
    up = lambda pct: high - (min(max(float(pct), low), 100) - low) * high / (100 - low)
    at = [(52 + n * (wide - 80) / max(len(days) - 1, 1), up(d["pct"])) for n, d in enumerate(days)]
    grid = "".join(f'<line x1="52" x2="{wide}" y1="{up(v)}" y2="{up(v)}"/><text x="0" y="{up(v) + 5}">{v}%</text>' for v in (80, 85, 90, 95, 100))
    x, y = at[-1]
    now = days[-1]
    marks = "".join(f'<text x="{at[n][0]}" y="{high + 30}" text-anchor="{"start" if n == 0 else "end"}">{days[n]["day"].day} {days[n]["day"]:%B}</text>' for n in sorted({0, len(days) - 1}))
    normal = f'<line class="usual" x1="52" x2="{wide}" y1="{up(usual)}" y2="{up(usual)}"/>' if usual is not None else ""
    return f"""<svg class="trend{" low" if low_today else ""}" viewBox="0 -16 {wide} {high + 52}" role="img" aria-label="On-time delivery by day, newest {now["pct"]}%">
<g class="grid">{grid}{marks}</g>{normal}<polyline points="{" ".join(f"{a:.1f},{b:.1f}" for a, b in at)}"/>
<circle cx="{x:.1f}" cy="{y:.1f}" r="8"/><text class="now" text-anchor="end" x="{x - 16:.1f}" y="{y + (8 if low_today else 34):.1f}">{now["pct"]}%</text></svg>"""


# --- Track ---

def search(number: str = "") -> str:
    return f"""<form class="search" action="/track"><label for="parcel">Tracking number</label>
<div><input id="parcel" name="parcel" value="{e(number)}" maxlength="40" autocomplete="off" required><button>Track</button></div></form>"""


def track_start(found: dict) -> str:
    rows = [(found["story"], "Promised by 12:00, delivered before 12:00"), (found["late"], "Delivered after its promise")]
    items = "".join(f'<li><a href="/track?parcel={e(n)}">{e(n)}</a> {text}</li>' for n, text in rows if n)
    return page("Track", "/track", f"<h1>Where is the parcel?</h1>{search()}<section><h2>Parcels to try</h2><ul class=\"try\">{items}</ul></section>")


def track_unknown(number: str) -> str:
    return page("Not found", "/track", f"<h1>There is no parcel {e(number)}</h1><p>A tracking number starts with T and has 13 digits.</p>{search(number)}")


def track(p: dict) -> str:
    arrived = next((s["event_at"] for s in reversed(p["scans"]) if s["event_type"] == "DELIVERED"), None)
    word, look = {True: ("On time", "good"), False: ("Late", "bad"), None: ("Not counted yet", "")}[p["on_time"]]
    stops = "".join(f'<li><time>{local(s["event_at"]):%H:%M}</time><h3>{e(SCANS.get(s["event_type"], s["event_type"]))}</h3><p>{e(s["station_code"])}</p></li>' for s in p["scans"])
    used = f'{p["used_promise"]:%H:%M}' if p["used_promise"] else "not used yet"
    counted = p["delivered_local"]
    facts = [("Promised to the customer", f'by {p["promise"]:%H:%M}'), ("Delivered", f"at {local(arrived):%H:%M}" if arrived else "not yet"),
             ("Promise the pipeline used", used)]
    if counted and arrived and counted.replace(second=0) != local(arrived).replace(tzinfo=None, second=0):
        facts.append(("Delivery time the pipeline used", f"{counted:%H:%M}"))
    other = p["used_promise"] and p["used_promise"] != p["promise"]
    why = {None: "The pipeline has not counted this parcel. It does that in its next run, once the parcel is delivered."}.get(p["on_time"], "")
    if p["failed"]:
        why = f'The last pipeline run failed at {p["failed"][0]}, so this result is from an earlier run.'
    return page(p["tracking_no"], "/track", f"""{search(p["tracking_no"])}
<section class="ticket"><div class="top"><div><h1>{e(p["tracking_no"])}</h1><p>{e(HUBS.get(p["origin_hub"], p["origin_hub"]))} to station {e(p["dest_station"])}, {day_text(p["promise_date"])}{", healthcare" if p["priority"] == "healthcare" else ""}</p></div>
<p class="stamp {look}">{word}</p></div>
{scale(p["promise"], p["used_promise"], local(arrived).time() if arrived else None)}
<dl class="facts">{"".join(f'<div class="{"differs" if name == "Promise the pipeline used" and other else ""}"><dt>{name}</dt><dd>{value}</dd></div>' for name, value in facts)}</dl>
{f"<p>{e(why)}</p>" if why else ""}</section>
<section><h2>Journey</h2>{f'<ol class="route">{stops}</ol>' if stops else "<p>Booked. It has no scans yet.</p>"}</section>""")


def scale(promise: time, used: time | None, arrived: time | None) -> str:
    """One morning as a line, with the promise, the promise that the pipeline used, and the arrival."""
    minute = lambda t: t.hour * 60 + t.minute
    first, last = 480, max(840, *(minute(t) + 30 for t in (promise, used, arrived) if t))
    x = lambda t: 20 + (min(max(minute(t), first), last) - first) * 960 / (last - first)
    hours = "".join(f'<line x1="{x(time(h))}" x2="{x(time(h))}" y1="74" y2="84"/><text x="{x(time(h))}" y="106" text-anchor="middle">{h}:00</text>' for h in range(8, last // 60 + 1, 1 if last <= 900 else 2))
    marks = f'<g class="promise"><line x1="{x(promise)}" x2="{x(promise)}" y1="34" y2="74"/><text x="{x(promise) + 8}" y="46">Promise {promise:%H:%M}</text></g>'
    if used and used != promise:
        marks += f'<g class="used"><line x1="{x(used)}" x2="{x(used)}" y1="34" y2="74"/><text x="{x(used) - 8}" y="46" text-anchor="end">Used by the pipeline {used:%H:%M}</text></g>'
    if arrived:
        marks += f'<g class="arrived"><circle cx="{x(arrived)}" cy="74" r="11"/><text x="{x(arrived)}" y="22" text-anchor="middle">Delivered {arrived:%H:%M}</text><line x1="{x(arrived)}" x2="{x(arrived)}" y1="28" y2="62"/></g>'
    return f'<svg class="scale" viewBox="0 0 1000 114" role="img" aria-label="Promise, promise used and delivery on one line"><line class="axis" x1="20" x2="980" y1="74" y2="74"/>{hours}{marks}</svg>'


# --- Parcels ---

def parcels(rows: list[dict], station: str = "") -> str:
    left, share = BOOKING_LIMIT - len(rows), 100 / PARCELS_PER_DAY
    options = lambda names: "".join(f'<option value="{e(v)}">{e(t)}</option>' for v, t in names)
    booking = f"""<form method="post" action="/parcels/book" class="fields">
<label>From<select name="hub">{options(HUBS.items())}</select></label>
<label>To station<select name="station">{options((s, s) for s in STATIONS)}</select></label>
<label class="check"><input type="checkbox" name="healthcare" value="yes"> Healthcare</label>
<button{" disabled" if left <= 0 else ""}>Book parcel</button></form>"""
    items = "".join(booked(r) for r in rows)
    return page("Parcels", "/parcels", f"""<h1>Book a parcel and scan it</h1>
<section>{booking}
<p class="limit"><b>{max(left, 0)} of {BOOKING_LIMIT} bookings left today.</b> Every booked parcel counts in the real on-time number: one parcel moves it by about {share:.2f} points.
About {CLEARLY_LOWER / share:.0f} late ones would look like a real problem, so the site stops at {BOOKING_LIMIT}.</p></section>
<section><h2>Booked today</h2>{f'<ul class="booked">{items}</ul>' if items else "<p>Nothing is booked yet. A parcel counts after its delivery scan and the next pipeline run.</p>"}</section>""")


def booked(r: dict) -> str:
    done = "".join(f"<li>{SCANS.get(s, e(s))}</li>" for s in r["scans"])
    nexts = [s for s in SCANS if s not in r["scans"]]
    form = f"""<form method="post" action="/parcels/scan" class="fields"><input type="hidden" name="parcel" value="{e(r["tracking_no"])}"><input type="hidden" name="event" value="{nexts[0]}">
<label>{SCANS[nexts[0]]} at<input type="time" name="at" required value="{ {"HUB_DEPARTED": "03:45", "OUT_FOR_DELIVERY": "08:30", "DELIVERED": "11:15"}[nexts[0]] }"></label><button>Record scan</button></form>""" if nexts else ""
    return f"""<li><h3><a href="/track?parcel={e(r["tracking_no"])}">{e(r["tracking_no"])}</a></h3><p>{e(HUBS[r["origin_hub"]])} to {e(r["dest_station"])}{", healthcare" if r["priority"] == "healthcare" else ""}</p>
<ol class="done">{done or "<li>No scans yet</li>"}</ol>{form}</li>"""


# --- Pipeline ---

def pipeline(d: dict) -> str:
    busy = " disabled" if work.busy else ""
    return page("Pipeline", "/pipeline", f"""<h1>The pipeline that makes the number</h1>
<section><div class="wide"><table><thead><tr><th>Step</th><th>SQL version</th><th>Last run</th><th>Rows</th><th>Seconds</th></tr></thead><tbody>{"".join(step(s) for s in d["steps"])}</tbody></table></div>
<form method="post" action="/pipeline/run"><button{busy}>Run now</button></form></section>
<section><h2>Deploy approved patch</h2><p>A person who approved a fix in FAULTLINE downloads its patch there and deploys it here. FAULTLINE cannot do this.</p>
<form method="post" action="/pipeline/patch" class="fields patch"><label>Patch file<input type="file" id="patchfile" accept=".patch,.diff,.txt" required></label><textarea name="patch" hidden></textarea><button{busy}>Deploy and run</button></form></section>
<section><h2>Change log</h2><div class="wide"><table><thead><tr><th>Change</th><th>What</th><th>Where</th><th>Made</th><th>Applies from</th></tr></thead><tbody>{"".join(change(c) for c in d["changes"])}</tbody></table></div></section>""")


def step(s: dict) -> str:
    run = s["run"]
    text, look = STATES.get(run["status"], (run["status"], "")) if run else ("Not run yet", "")
    seconds = f'{(run["finished_at"] - run["started_at"]).total_seconds():.1f}' if run and run["status"] == "success" else ""
    return f"""<tr><td><b>{e(STEPS.get(s["model"], s["model"]))}</b><details><summary>{e(s["model"])}.sql</summary><pre>{e(s["sql_text"])}</pre></details></td>
<td>v{s["version"]}</td><td class="{look}">{text}</td><td>{format(run["rows_out"], ",") if run and run["rows_out"] is not None else ""}</td><td>{seconds}</td></tr>"""


def change(c: dict) -> str:
    when = lambda t: f"{t:%d %b %H:%M}" if isinstance(t, datetime) else ""
    return f'<tr><td>{e(c["change_id"])}</td><td>{e(c["summary"])}</td><td>{e(c["target"])}</td><td>{when(c["recorded_at"] or c["effective_at"])}</td><td>{when(c["effective_at"])}</td></tr>'


# --- Demo controls ---

def controls(done: list[dict], answer: bool = False) -> str:
    names, secret = [d["name"] for d in done], any(d["secret"] for d in done)
    pair = "".join(f"""<div><h3>Team {letter}</h3><p>{e(PROBLEMS[name].story)}</p>{button(name, PROBLEMS[name].title, done)}</div>"""
                   for letter, name in (("A", TEAM_A), ("B", TEAM_B)))
    singles = "".join(f"<li><p>{e(PROBLEMS[name].story)}</p>{button(name, PROBLEMS[name].title, done)}</li>" for name in SINGLE)
    if any(names) and not secret:
        now = " and ".join(PROBLEMS[n].title.lower() for n in names)
        now = f"<p>In place now: <b>{e(now)}</b>.</p>"
    else:
        now = "<p>A surprise problem is in place.</p>" if secret else "<p>Nothing was changed from this page since the last reset.</p>"
    return page("Demo controls", "/controls", f"""<section class="notice"><h1>Demo controls</h1><p>This page is not part of the company's product. Each button makes a real change in the demo company's own database and runs its pipeline.</p></section>
<section><h2>Two teams, one problem</h2><p>Each change is harmless alone. Together, in either order, they break the number.</p><div class="teams">{pair}</div></section>
<section><h2>One problem</h2><ul class="problems">{singles}</ul></section>
<section><h2>Surprise me</h2><p>One random problem. This page keeps the answer, and FAULTLINE cannot read it.</p>
{button("surprise", "Surprise me", done)}{the_answer(done, answer) if secret else ""}</section>
<section><h2>Start again</h2>{now}<form method="post" action="/controls/healthy"><button{" disabled" if work.busy else ""}>Back to healthy</button></form>
<p>Puts the day back to its healthy start, without booked parcels, and runs the pipeline.</p></section>
<p><a href="{FAULTLINE_PAGE}/live">Watch FAULTLINE</a></p>""")


def button(name: str, title: str, done: list[dict]) -> str:
    if name in [d["name"] for d in done if not d["secret"]]:
        return '<p class="done-mark">Done</p>'
    off = " disabled" if work.busy or not possible(name, done) else ""
    return f'<form method="post" action="/controls/{name}"><button{off}>{e(title)}</button></form>'


def the_answer(done: list[dict], show: bool) -> str:
    if not show:
        return '<p><a href="/controls?answer=yes">Show the answer</a></p>'
    a = done[-1]["answer"]
    verdict = a["verdict"].replace("_", " ").lower() + (f", {a['finding']}" if a["finding"] else "")
    return f"""<div class="answer"><h3>{e(a["title"])}</h3><p>{e(a["story"])}{f" It hit {e(a['place'])}." if a["place"] else ""}</p>
<p>{f"Changes to blame: <b>{e(' and '.join(a['causes']))}</b>. " if a["causes"] else "No change is to blame. "}FAULTLINE should say: <b>{e(verdict)}</b>.</p></div>"""
