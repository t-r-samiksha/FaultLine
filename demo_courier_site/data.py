"""Everything the website reads. It has its own login, which can read and nothing else."""
import os
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row

SITE_URL = os.getenv("COURIER_SITE_URL", "postgresql://courier_site:site@127.0.0.1:5436/courier")


class Updating(Exception):
    """The platform has no data right now, or is writing it."""


def make_login(owner) -> None:
    """Create the website's login if it is missing. pg_read_all_data still works after a reset drops every table."""
    if not owner.execute("SELECT 1 FROM pg_roles WHERE rolname = 'courier_site'").fetchone():
        owner.execute("CREATE ROLE courier_site LOGIN PASSWORD 'site'")     # local development password only
        owner.execute("GRANT pg_read_all_data TO courier_site")


@contextmanager
def reading():
    try:
        with psycopg.connect(SITE_URL, connect_timeout=3, row_factory=dict_row, options="-c search_path=courier "
                             "-c default_transaction_read_only=on -c lock_timeout=500 -c statement_timeout=5000") as conn:
            yield conn
    except (psycopg.errors.UndefinedTable, psycopg.errors.LockNotAvailable, psycopg.OperationalError):
        raise Updating from None


def ops() -> dict:
    with reading() as conn:
        days = conn.execute("SELECT visit_on AS day, first_visit_pct AS pct, parcels FROM first_visit_daily ORDER BY 1").fetchall()
        if not days:
            raise Updating
        today = days[-1]["day"]
        # The same weekday in the eight weeks before, as it was first published.
        usual = conn.execute("""SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY pct) AS pct FROM (
            SELECT DISTINCT ON (day) first_visit_pct AS pct FROM published_results
            WHERE day < %s AND (%s::date - day) %% 7 = 0 ORDER BY day, run_no) p""", (today, today)).fetchone()["pct"]
        depots = conn.execute("""
            SELECT d.town, count(*) FILTER (WHERE v.visit_on = %s) AS parcels,
                   round(100.0 * avg(v.first_time::int) FILTER (WHERE v.visit_on = %s), 1) AS pct,
                   round(100.0 * avg(v.first_time::int) FILTER (WHERE v.visit_on = %s::date - 7), 1) AS week_ago
            FROM visit_results v JOIN depots d USING (depot_id) GROUP BY 1 ORDER BY 1""", (today, today, today)).fetchall()
        steps = conn.execute("""SELECT step, state, rows_made, began, message, run_no FROM run_log
            WHERE run_no = (SELECT max(run_no) FROM run_log) ORDER BY began""").fetchall()
    return {"today": days[-1], "days": days[-28:], "usual": usual, "depots": depots, "steps": steps}


def examples() -> list[dict]:
    """One parcel of the newest day for each way a visit can end, with a corrected tap first."""
    with reading() as conn:
        return conn.execute("""
            SELECT DISTINCT ON (t.corrected, t.outcome) t.parcel_ref, t.outcome, t.corrected
            FROM van_taps t JOIN bookings b USING (parcel_ref)
            WHERE b.visit_on = (SELECT max(visit_on) FROM first_visit_daily) AND t.tapped_at::date = b.visit_on
            ORDER BY t.corrected DESC, t.outcome, t.parcel_ref""").fetchall()


def parcel(ref: str) -> dict | None:
    with reading() as conn:
        booked = conn.execute("""SELECT b.parcel_ref, b.tier, b.visit_on, d.town, v.outcome, v.first_time
            FROM bookings b JOIN depots d USING (depot_id) LEFT JOIN visit_results v ON v.parcel_ref = b.parcel_ref
            WHERE b.parcel_ref = %s""", (ref,)).fetchone()
        if booked:
            booked["taps"] = conn.execute("SELECT outcome, tapped_at, corrected, van_no FROM van_taps "
                                          "WHERE parcel_ref = %s ORDER BY tapped_at", (ref,)).fetchall()
        return booked
