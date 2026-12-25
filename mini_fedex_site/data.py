"""Everything the website reads and the parcels it writes. It is the company's own site, so it uses the company's own login."""
import re
from contextlib import contextmanager
from datetime import datetime, time, timedelta
from statistics import median
from zoneinfo import ZoneInfo

import psycopg
from psycopg.rows import dict_row

from injector.faults import MERGED
from mini_fedex import pipeline, settings
from mini_fedex.generate import CHICAGO, SERVICE, STATIONS

CLEARLY_LOWER = 2.0         # percentage points under the usual number. Then the company raises its own alert
BOOKING_LIMIT = 20
HUBS = {"MEM": "Hub MEM", "IND": "Hub IND"}
SCANS = {"HUB_DEPARTED": "Left the hub", "OUT_FOR_DELIVERY": "Out for delivery", "DELIVERED": "Delivered"}
DAY_ENDS = time(16, 59)     # Chicago. The pipeline runs at 17:00 there, so a later scan would be in the future


class Updating(Exception):
    """The tables are being rebuilt, or there is no data yet."""


class CannotRead(Exception):
    """The database refuses, for example because a column has another name now."""


class Refused(Exception):
    """The visitor asked for something that is not possible. The message says why."""


@contextmanager
def reading():
    """Reads only, and never waits long, so a page cannot hold up the pipeline."""
    try:
        with settings.connect() as conn:
            conn.row_factory = dict_row
            conn.execute("SET default_transaction_read_only = on; SET lock_timeout = 400; SET statement_timeout = 8000")
            conn.commit()
            yield conn
    except (psycopg.errors.UndefinedColumn, psycopg.errors.InsufficientPrivilege) as error:
        raise CannotRead(error.diag.message_primary) from None
    except (psycopg.errors.UndefinedTable, psycopg.errors.LockNotAvailable, psycopg.OperationalError):
        raise Updating from None


def last_run(conn) -> list[dict]:
    """The newest run of each step, in the order of the pipeline."""
    rows = {r["job"]: r for r in conn.execute("SELECT DISTINCT ON (job) * FROM job_runs ORDER BY job, run_id DESC")}
    return [rows[step] for step in settings.MODEL_ORDER if step in rows]


def usual(conn, day) -> float | None:
    """The middle of the same weekday in the eight weeks before, as it was first published."""
    past = conn.execute("""SELECT DISTINCT ON (day) on_time_pct AS pct FROM published_results
        WHERE day < %s AND day >= %s::date - 56 AND (%s::date - day) %% 7 = 0 ORDER BY day, run_no""", (day, day, day)).fetchall()
    return round(float(median(r["pct"] for r in past)), 1) if past else None


def health(conn) -> dict:
    """Today's number beside the usual one. A failed run leaves the old number in its table, so then there is none for today."""
    steps, today = last_run(conn), settings.TODAY
    failed = [s["job"] for s in steps if s["status"] == "failed"]
    row = conn.execute("SELECT on_time_pct AS pct, parcels, late_parcels AS late FROM on_time_daily WHERE promise_date = %s", (today,)).fetchone()
    row = None if failed else row
    normal = usual(conn, today)
    pct = float(row["pct"]) if row else None
    low = pct is not None and normal is not None and normal - pct >= CLEARLY_LOWER
    return {"day": today, "pct": pct, "usual": normal, "failed": failed, "low": low, "alert": low or bool(failed), "steps": steps,
            "parcels": row and row["parcels"], "late": row and row["late"]}


def dashboard() -> dict:
    with reading() as conn:
        found = health(conn)
        found["days"] = conn.execute("SELECT promise_date AS day, on_time_pct AS pct FROM on_time_daily WHERE promise_date > %s "
                                     "AND promise_date < %s ORDER BY 1", (settings.TODAY - timedelta(days=28), settings.TODAY)).fetchall()
        if found["pct"] is not None:
            found["days"].append({"day": settings.TODAY, "pct": found["pct"]})
        found["stations"] = [] if found["failed"] else conn.execute("""
            SELECT station_code AS station, count(*) FILTER (WHERE promise_date = %(d)s) AS parcels,
                   count(*) FILTER (WHERE promise_date = %(d)s AND NOT on_time) AS late,
                   count(*) FILTER (WHERE promise_date = %(d)s::date - 7 AND NOT on_time) AS late_before
            FROM fct_on_time WHERE promise_date IN (%(d)s, %(d)s::date - 7)
            GROUP BY 1 HAVING count(*) FILTER (WHERE promise_date = %(d)s) > 0 ORDER BY 3 DESC, 1""", {"d": settings.TODAY}).fetchall()
    return found


def example(conn) -> str | None:
    """A parcel for one of the two stations that a team will merge. It arrived after 10:30 and well before its promise of 12:00.

    It is chosen by where and when it was delivered, not by what the pipeline says about it, so it stays the same parcel."""
    row = conn.execute("""SELECT s.tracking_no FROM shipments s JOIN raw_scans r USING (tracking_no)
        JOIN delivery_promise p ON p.station_code = s.dest_station AND p.service = s.service
        WHERE s.promise_date = %s AND s.dest_station = ANY(%s) AND r.event_type = 'DELIVERED' AND s.tracking_no < %s
          AND r.event_at AT TIME ZONE 'America/Chicago' - s.promise_date BETWEEN interval '10:45' AND p.promised_time - time '00:15'
        ORDER BY s.tracking_no LIMIT 1""", (settings.TODAY, list(MERGED), booked_from())).fetchone()
    return row and row["tracking_no"]


def booked_from() -> str:
    """Numbers from here on are booked on the website. The created parcels stay below."""
    return f"T{settings.TODAY:%Y%m%d}90000"


def parcel(number: str) -> dict | None:
    with reading() as conn:
        found = conn.execute("""SELECT s.*, p.promised_time AS own_promise, f.promised_time AS used_promise, f.on_time, f.delivered_local
            FROM shipments s LEFT JOIN delivery_promise p ON p.station_code = s.dest_station AND p.service = s.service
            LEFT JOIN fct_on_time f USING (tracking_no) WHERE s.tracking_no = %s""", (number,)).fetchone()
        if found:
            found["promise"] = found["own_promise"] or settings.STANDARD_PROMISE
            found["scans"] = conn.execute("SELECT event_type, station_code, event_at, received_at FROM raw_scans WHERE tracking_no = %s "
                                          "ORDER BY event_at, scan_id", (number,)).fetchall()
            found["failed"] = [s["job"] for s in last_run(conn) if s["status"] == "failed"]
        return found


def track_examples() -> dict:
    """The story's parcel, and one that really is late whatever the pipeline says."""
    with reading() as conn:
        late = conn.execute("""SELECT s.tracking_no FROM shipments s JOIN raw_scans r USING (tracking_no)
            JOIN delivery_promise p ON p.station_code = s.dest_station AND p.service = s.service
            WHERE s.promise_date = %s AND r.event_type = 'DELIVERED'
              AND r.event_at AT TIME ZONE 'America/Chicago' - s.promise_date > p.promised_time + interval '10 minutes'
            ORDER BY s.tracking_no LIMIT 1""", (settings.TODAY,)).fetchone()
        return {"story": example(conn), "late": late and late["tracking_no"]}


def pipeline_page() -> dict:
    with reading() as conn:
        runs = {r["job"]: r for r in last_run(conn)}
        steps = conn.execute("SELECT DISTINCT ON (model) model, version, sql_text, deployed_at FROM deployed_models ORDER BY model, version DESC").fetchall()
        steps.sort(key=lambda s: settings.MODEL_ORDER.index(s["model"]))
        changes = conn.execute("SELECT * FROM change_log ORDER BY coalesce(recorded_at, effective_at) DESC, change_id LIMIT 30").fetchall()
    return {"steps": [s | {"run": runs.get(s["model"])} for s in steps], "changes": changes}


# --- Booking and scanning ---

def bookings() -> list[dict]:
    with reading() as conn:
        return conn.execute("""SELECT s.tracking_no, s.dest_station, s.origin_hub, s.priority,
              array_remove(array_agg(r.event_type ORDER BY r.event_at), NULL) AS scans
            FROM shipments s LEFT JOIN raw_scans r USING (tracking_no)
            WHERE s.promise_date = %s AND s.tracking_no >= %s GROUP BY 1, 2, 3, 4 ORDER BY 1 DESC""", (settings.TODAY, booked_from())).fetchall()


def writing():
    """A short write that gives up instead of waiting behind the pipeline."""
    conn = settings.connect()
    conn.execute("SET lock_timeout = 1500")
    return conn


def book(hub: str, station: str, healthcare: bool) -> str:
    if hub not in HUBS or station not in STATIONS:
        raise Refused("Choose a hub and a station from the list")
    with writing() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(8010)")      # so two visitors never get the same number
        count, last = conn.execute("SELECT count(*), max(tracking_no) FROM shipments WHERE promise_date = %s AND tracking_no >= %s",
                                   (settings.TODAY, booked_from())).fetchone()
        if count >= BOOKING_LIMIT:
            raise Refused(f"All {BOOKING_LIMIT} bookings of today are used. \"Back to healthy\" on the Demo controls page removes them")
        number = f"T{int((last or booked_from())[1:]) + 1}"
        conn.execute("INSERT INTO shipments VALUES (%s, %s, %s, %s, %s, %s)",
                     (number, SERVICE, "healthcare" if healthcare else "standard", hub, station, settings.TODAY))
    return number


def scan(number: str, event: str, at: str) -> None:
    """Record the next scan of a booked parcel, at a local time of the demo day."""
    if event not in SCANS or not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", at):
        raise Refused("Give the scan a time, such as 09:30")
    if number < booked_from():
        raise Refused("Only a parcel that was booked on this page can be scanned here")
    when = datetime.combine(settings.TODAY, time.fromisoformat(at), CHICAGO)
    with writing() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(8010)")
        row = conn.execute("SELECT origin_hub, dest_station FROM shipments WHERE tracking_no = %s", (number,)).fetchone()
        if row is None:
            raise Refused("There is no booked parcel with this number")
        hub, station = row
        done = conn.execute("SELECT count(*), max(event_at) FROM raw_scans WHERE tracking_no = %s", (number,)).fetchone()
        wanted = list(SCANS)[done[0]] if done[0] < len(SCANS) else None
        if event != wanted:
            raise Refused(f"The next scan of this parcel is: {SCANS[wanted]}" if wanted else "This parcel has all its scans")
        if done[1] and when <= done[1]:
            raise Refused(f"This scan must be later than the one before it, at {done[1].astimezone(CHICAGO):%H:%M}")
        if when.time() > DAY_ENDS:
            raise Refused(f"The day ends at {DAY_ENDS:%H:%M}, when the pipeline starts")
        place = hub if event == "HUB_DEPARTED" else code_now(conn, station)
        conn.execute("INSERT INTO raw_scans SELECT max(scan_id) + 1, %s, %s, %s, %s, %s, %s FROM raw_scans",
                     (number, place, event, when, when + timedelta(seconds=20), f"{settings.TODAY:%Y%m%d}-{place}"))


def code_now(conn, station: str) -> str:
    """The code that this station's scanners send today. After a merge that is a new one."""
    row = conn.execute("""SELECT r.station_code FROM raw_scans r JOIN shipments s USING (tracking_no)
        WHERE s.dest_station = %s AND s.promise_date = %s AND r.event_type = 'OUT_FOR_DELIVERY' ORDER BY r.scan_id LIMIT 1""",
                       (station, settings.TODAY)).fetchone()
    return row[0] if row else station


def local(moment: datetime) -> datetime:
    return moment.astimezone(ZoneInfo("America/Chicago"))
