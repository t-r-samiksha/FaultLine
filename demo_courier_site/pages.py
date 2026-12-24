"""The two pages as plain HTML. Every value from the database goes through `e`, so it can only ever be text."""
from html import escape

ENDINGS = {"DOOR": "Handed over at the door", "NEIGHBOUR": "Left with a neighbour", "LOCKER": "Left in a locker",
           "NOBODY_HOME": "Nobody was home"}
STEPS = {"clean_taps": "Clean the drivers' taps", "first_visits": "Find each first visit",
         "visit_results": "Decide what was delivered", "first_visit_daily": "Count the day"}
STATES = {"ok": "Finished", "error": "Failed", "not run": "Did not run"}


def e(value) -> str:
    return escape(str(value))


def day(value) -> str:
    return f"{value.day} {value:%B %Y}"


def page(title: str, here: str, body: str) -> str:
    links = "".join(f'<a href="{path}"{" aria-current=page" if path == here else ""}>{text}</a>'
                    for path, text in (("/track", "Track a parcel"), ("/ops", "Today's deliveries")))
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)} | Demo Courier</title><link rel="icon" href="data:,"><link rel="stylesheet" href="/site.css"></head>
<body><header><a class="name" href="/track"><i class="door"></i>Demo Courier</a><nav>{links}</nav>
<p class="fiction">Fictional demo company</p></header>
<main>{body}</main>
<footer>Demo Courier does not exist. Every parcel, town and number here is invented for a demo.</footer>
<script src="/site.js"></script></body></html>"""


def updating(here: str) -> str:
    return page("Updating", here, "<h1>New numbers are being prepared</h1><p>This page fills in by itself when they are ready.</p>")


# --- /ops ---

def ops(d: dict) -> str:
    pct, usual = float(d["today"]["pct"]), round(float(d["usual"]), 1) if d["usual"] is not None else None
    opened, low = round(pct), usual is not None and usual - pct >= 2
    doors = "".join(f'<i class="door{"" if n < opened else " missed"}"></i>' for n in range(100))
    compared = f'Usually {usual}% on this weekday' if usual is not None else "No earlier weeks to compare with"
    return page("Today's deliveries", "/ops", f"""
<section class="street">
  <h1>{opened} of 100 doors opened on the first visit</h1>
  <div class="doors" role="img" aria-label="{opened} of 100 doors opened">{doors}</div>
  <p class="figure{' low' if low else ''}"><b>{pct}%</b> of {d["today"]["parcels"]:,} parcels on {day(d["today"]["day"])}. {compared}{", so today is low" if low else ""}.</p>
</section>
<section><h2>Last four weeks</h2>{trend(d["days"], low)}</section>
<div class="pair">
<section><h2>By depot</h2><table><thead><tr><th>Depot</th><th>Parcels</th><th>Today</th><th>A week ago</th></tr></thead><tbody>
{"".join(f'<tr><td>{e(r["town"])}</td><td>{r["parcels"]}</td><td><b>{share(r["pct"])}</b></td><td>{share(r["week_ago"])}</td></tr>' for r in d["depots"])}
</tbody></table></section>
<section><h2>Last nightly run</h2><p>{summary(d["steps"])}</p><table><thead><tr><th>Step</th><th>Result</th><th>Rows</th></tr></thead><tbody>
{"".join(f'<tr><td>{e(STEPS.get(s["step"], s["step"]))}</td><td class="state {"good" if s["state"] == "ok" else "bad"}">{e(STATES.get(s["state"], s["state"]))}</td><td>{"-" if s["rows_made"] is None else format(s["rows_made"], ",")}</td></tr>' for s in d["steps"])}
</tbody></table></section></div>""")


def share(value) -> str:
    return "no data" if value is None else f"{value}%"


def summary(steps: list[dict]) -> str:
    if not steps:
        return "The pipeline has not run yet."
    failed = sum(s["state"] == "error" for s in steps)
    return f"Run {steps[0]['run_no']}, {steps[0]['began']:%H:%M} UTC. {failed or 'No'} failed step{'' if failed == 1 else 's'}."


def trend(days: list[dict], low_today: bool) -> str:
    """A line from 70% to 100%. The scale is written on it, because it does not start at zero."""
    wide, high, low = 1000, 200, 70
    at = [(40 + n * (wide - 60) / max(len(days) - 1, 1), high - (min(max(float(d["pct"]), low), 100) - low) * high / (100 - low)) for n, d in enumerate(days)]
    grid = "".join(f'<line x1="40" x2="{wide}" y1="{y}" y2="{y}"/><text x="0" y="{y - 6}">{v}%</text>'
                   for v in (70, 80, 90, 100) for y in [high - (v - low) * high / (100 - low)])
    x, y = at[-1]
    marks = "".join(f'<text x="{at[n][0]}" y="{high + 26}" text-anchor="{"start" if n == 0 else "end"}">{days[n]["day"].day} {days[n]["day"]:%b}</text>'
                    for n in sorted({0, len(days) - 1}))
    return f"""<svg class="trend" viewBox="0 -12 {wide} {high + 44}" role="img" aria-label="First visit deliveries by day, now {days[-1]["pct"]}%">
<g class="grid">{grid}{marks}</g><polyline points="{" ".join(f"{a:.1f},{b:.1f}" for a, b in at)}"/>
<circle{" class=low" if low_today else ""} cx="{x:.1f}" cy="{y:.1f}" r="7"/><text class="now" text-anchor="end" x="{x + 8:.1f}" y="{y + 38 if low_today else y - 18:.1f}">{days[-1]["pct"]}%</text></svg>"""


# --- /track ---

def search(ref: str = "") -> str:
    return f"""<form action="/track"><label for="parcel">Parcel number</label>
<div><input id="parcel" name="parcel" value="{e(ref)}" placeholder="DC2027031800001" maxlength="40" autocomplete="off" required><button>Track parcel</button></div></form>"""


def track_start(found: list[dict]) -> str:
    rows = "".join(f'<li><a href="/track?parcel={e(x["parcel_ref"])}">{e(x["parcel_ref"])}</a> '
                   f'{"The driver corrected a tap" if x["corrected"] else e(ENDINGS.get(x["outcome"], x["outcome"]))}</li>' for x in found)
    return page("Track a parcel", "/track", f"<h1>Where is your parcel?</h1>{search()}<h2>Invented parcels to try</h2><ul class=\"try\">{rows}</ul>")


def track_unknown(ref: str) -> str:
    return page("Not found", "/track", f"<h1>No parcel has the number {e(ref)}</h1><p>Check the number. It starts with DC and has 13 digits.</p>{search(ref)}")


def track(p: dict) -> str:
    stops = [f'<li><time>{day(p["visit_on"])}</time><h3>Out for delivery from {e(p["town"])}</h3><p>{e(p["tier"]).capitalize()} parcel</p></li>']
    for tap in p["taps"]:
        words, home = ENDINGS.get(tap["outcome"], tap["outcome"]), tap["outcome"] != "NOBODY_HOME"
        stops.append(f'<li class="{"undone" if tap["corrected"] else "home" if home else "away"}"><time>{tap["tapped_at"]:%H:%M} UTC, {day(tap["tapped_at"])}</time>'
                     f'<h3>{e(words)}</h3><p>Van {tap["van_no"]}{". The driver corrected this a few minutes later" if tap["corrected"] else ""}</p></li>')
    delivered = any(t["outcome"] != "NOBODY_HOME" and not t["corrected"] for t in p["taps"])
    counted = {True: "delivered on the first visit", False: "not delivered on the first visit", None: "not counted yet"}[p["first_time"]]
    return page(p["parcel_ref"], "/track", f"""{search(p["parcel_ref"])}
<h1>{"Your parcel was delivered" if delivered else "Your parcel is still with us"}</h1>
<ol class="route">{"".join(stops)}</ol>
<p class="counted">In the company's numbers this parcel is <b>{counted}</b>.</p>""")
