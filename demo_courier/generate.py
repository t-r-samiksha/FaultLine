"""Create eight weeks of healthy, synthetic data, one day at a time, as a real platform would receive it."""
import random
from collections import defaultdict
from datetime import date, timedelta

from . import pipeline, settings

DEPOTS = {1: "Ashby Vale", 2: "Brindle", 3: "Corran", 4: "Dunmere", 5: "Elmstow", 6: "Fenwick Bay"}    # invented towns
OUTCOMES = {"DOOR": 70, "LOCKER": 12, "NEIGHBOUR": 10, "NOBODY_HOME": 8}        # % of first visits
TIERS = {"economy": 72, "express": 25, "chilled": 3}                            # % of parcels
RULES = {"visit_window_minutes": "30", "counts_as_delivered/DOOR": "yes", "counts_as_delivered/LOCKER": "yes",
         "counts_as_delivered/NEIGHBOUR": "yes", "counts_as_delivered/NOBODY_HOME": "no"}
WRONG_TAP = 0.09        # drivers who tap NOBODY_HOME first, then correct it within 15 minutes


def make_data(seed: int) -> tuple[dict[date, list], dict[date, list]]:
    """Bookings by the day of the visit, and taps by the day they were made."""
    rng = random.Random(seed)
    bookings, taps = defaultdict(list), defaultdict(list)
    for day in settings.days():
        for n in range(settings.PARCELS_PER_DAY):
            ref, depot = f"DC{day:%Y%m%d}{n:05d}", rng.choice(list(DEPOTS))
            van = depot * 100 + rng.randint(1, 8)
            outcome = rng.choices(list(OUTCOMES), OUTCOMES.values())[0]
            bookings[day].append((ref, rng.choices(list(TIERS), TIERS.values())[0], depot, day))
            at = settings.midnight(day) + timedelta(seconds=rng.randint(7 * 3600, 19 * 3600))
            if outcome != "NOBODY_HOME" and rng.random() < WRONG_TAP:
                taps[day].append((ref, van, "NOBODY_HOME", at, True))
                at += timedelta(seconds=rng.randint(180, 900))
            taps[day].append((ref, van, outcome, at, False))
            if outcome == "NOBODY_HOME":        # a second visit the next day, which must not count
                again = settings.midnight(day) + timedelta(days=1, seconds=rng.randint(7 * 3600, 19 * 3600))
                taps[again.date()].append((ref, van, "DOOR", again, False))
    return bookings, taps


def generate(conn, seed: int = 1) -> None:
    """Start again from nothing. Every past day is loaded and run in turn, so its published numbers are real.

    Today's data is loaded but not run yet, so that a fault can be added first."""
    conn.execute((settings.FOLDER / "db" / "tables.sql").read_text(encoding="utf-8"))
    start = settings.midnight(settings.days()[0])
    with conn.cursor() as cur:
        cur.executemany("INSERT INTO depots VALUES (%s, %s)", list(DEPOTS.items()))
        cur.executemany("INSERT INTO rule_history VALUES (%s, %s, %s)", [(r, v, start) for r, v in RULES.items()])
        cur.executemany("INSERT INTO systems VALUES (%s, %s)", list(pipeline.SYSTEMS.items()))
    for step in settings.STEPS:
        pipeline.deploy(conn, step, settings.step_sql(step), start)

    bookings, taps = make_data(seed)
    tap_id = 0
    for day in settings.days():
        with conn.cursor() as cur:
            with cur.copy("COPY bookings FROM STDIN") as copy:
                for row in bookings[day]:
                    copy.write_row(row)
            with cur.copy("COPY van_taps FROM STDIN") as copy:
                for row in taps[day]:
                    tap_id += 1
                    copy.write_row((tap_id, *row))
        conn.execute("ANALYZE bookings, van_taps, rule_history")
        if day != settings.TODAY:
            pipeline.run(conn, day)
