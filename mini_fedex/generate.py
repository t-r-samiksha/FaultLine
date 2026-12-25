"""Create eight weeks of healthy, synthetic parcel data."""
import random
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from . import notes, pipeline, publish, services, settings

STATIONS = [f"S{n:02d}" for n in range(1, 10)]   # S01 to S09
CHICAGO = ZoneInfo("America/Chicago")
SERVICE = "PRIORITY_OVERNIGHT"
TABLES = ("stations, station_alias, delivery_promise, settings_history, shipments, raw_scans, "
          "components, deployed_models, change_log, job_runs")


def generate(conn, seed: int = 1) -> None:
    rng = random.Random(seed)
    pipeline.prepare_tables(conn)
    conn.execute("DROP SCHEMA IF EXISTS company_private CASCADE")      # its healthy copy belongs to the old data
    with conn.cursor() as cur:
        cur.execute(f"TRUNCATE {TABLES} RESTART IDENTITY")
        publish.start_again(conn)
        notes.start_again(conn)
        services.start_again(conn)
        pipeline.grant_job_access(conn, TABLES)
        cur.executemany(
            "INSERT INTO stations VALUES (%s, %s, 'America/Chicago')",
            [("MEM", "hub"), ("IND", "hub")] + [(s, "station") for s in STATIONS],
        )
        # S01 to S08 promise delivery by 12:00. S09 has no entry, so it correctly uses 10:30.
        cur.executemany(
            "INSERT INTO delivery_promise VALUES (%s, %s, '12:00')",
            [(s, SERVICE) for s in STATIONS[:8]],
        )

        cur.executemany("INSERT INTO components VALUES (%s, %s)", list(pipeline.COMPONENTS.items()))

        start = settings.day_start(settings.first_day())
        cur.execute("INSERT INTO settings_history "
                    "SELECT 'stations', station_code, 'timezone', timezone, %s FROM stations UNION ALL "
                    "SELECT 'delivery_promise', station_code || '/' || service, 'promised_time', "
                    "promised_time::text, %s FROM delivery_promise", (start, start))
        # Two weeks ago somebody replaced the old name of the same timezone, and did not log it. No time changed.
        cur.execute("UPDATE settings_history SET value = 'US/Central' WHERE key = 'MEM' AND setting = 'timezone'")
        cur.execute("INSERT INTO settings_history VALUES ('stations', 'MEM', 'timezone', 'America/Chicago', %s)",
                    (settings.day_start(settings.TODAY) - timedelta(days=14) + timedelta(hours=15),))

        shipments, scans = [], []
        for offset in range(settings.HISTORY_DAYS):
            day = settings.first_day() + timedelta(days=offset)
            midnight = datetime.combine(day, time(), CHICAGO)
            for n in range(settings.PARCELS_PER_DAY):
                tracking = f"T{day:%Y%m%d}{n:05d}"
                station = STATIONS[n % len(STATIONS)]
                hub = "MEM" if rng.random() < 0.35 else "IND"
                priority = "healthcare" if rng.random() < 0.03 else "standard"
                promised = 630 if station == "S09" else 720          # minutes after midnight
                if rng.random() < 0.97:
                    delivered = rng.randint(500, promised - 8)
                else:
                    delivered = rng.randint(promised + 5, promised + 80)
                left_hub = rng.randint(200, 240)
                out = max(left_hub + 100, delivered - rng.randint(30, 150))
                shipments.append((tracking, SERVICE, priority, hub, station, day))
                for event, minute, place in (
                    ("HUB_DEPARTED", left_hub, hub),
                    ("OUT_FOR_DELIVERY", out, station),
                    ("DELIVERED", delivered, station),
                ):
                    at = midnight + timedelta(minutes=minute)
                    received = at + timedelta(seconds=rng.randint(1, 120))
                    scans.append((len(scans) + 1, tracking, place, event, at, received,
                                  f"{day:%Y%m%d}-{place}"))

        with cur.copy("COPY shipments FROM STDIN") as copy:
            for row in shipments:
                copy.write_row(row)
        with cur.copy("COPY raw_scans FROM STDIN") as copy:
            for row in scans:
                copy.write_row(row)
        cur.execute("ANALYZE shipments, raw_scans, settings_history")      # so the first run is planned well
