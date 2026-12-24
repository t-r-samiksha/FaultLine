"""Deploy the pipeline's steps, run the newest build of each one, and publish the results."""
import hashlib
import time
from datetime import date, datetime, timedelta

import psycopg
from psycopg import sql

from . import settings

JOB_ACCOUNT = "courier_job"
RUN_HOUR = 22           # UTC, after the last visit of the day

# The system inventory: what each system can write to.
SYSTEMS = {
    "nightly pipeline": settings.STEPS + ["published_results"],
    "driver app": ["van_taps"], "booking desk": ["bookings"], "rules desk": ["rule_history"],
    "staff logins": [], "archive": [], "pager": [],
}


def deploy(conn, step: str, body: str, at: datetime) -> str:
    """Save a new build of a step and return its name, which is a short hash of the SQL."""
    build = hashlib.sha256(body.encode()).hexdigest()[:7]
    conn.execute("INSERT INTO sql_library VALUES (%s, %s, %s, %s)", (step, build, body, at))
    return build


def newest_build(conn, step: str) -> tuple[str, str]:
    """The name and the SQL of the build that runs next."""
    return conn.execute("SELECT build, body FROM sql_library WHERE step = %s ORDER BY live_from DESC LIMIT 1",
                        (step,)).fetchone()


def change_rule(conn, rule: str, value: str, at: datetime) -> str:
    """Give a rule a new value from a moment on. The old value stays in the history, and is returned."""
    before = conn.execute("SELECT value FROM rule_history WHERE rule = %s ORDER BY starts_at DESC LIMIT 1",
                          (rule,)).fetchone()[0]
    conn.execute("INSERT INTO rule_history VALUES (%s, %s, %s)", (rule, value, at))
    return before


def run(conn, day: date = settings.TODAY) -> int:
    """Rebuild every table, as if in the evening of `day`, then publish. Returns the run number.

    If a step fails, its old table stays, the steps after it do not run, and nothing is published."""
    began = time.monotonic()

    def clock() -> datetime:
        return settings.midnight(day) + timedelta(hours=RUN_HOUR, seconds=time.monotonic() - began)

    run_no = conn.execute("SELECT coalesce(max(run_no), 0) + 1 FROM run_log").fetchone()[0]
    failed = None
    for step in settings.STEPS:
        build, body = newest_build(conn, step)
        started, rows = clock(), None
        if failed:
            state, message = "not run", f"{failed} stopped with an error"
        else:
            try:
                rows = rebuild(conn, step, body)
                state, message = "ok", None
            except psycopg.Error as error:
                failed, state, message = step, "error", f"[{JOB_ACCOUNT}] {error.diag.message_primary}"
        conn.execute("INSERT INTO run_log VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                     (run_no, step, build, state, rows, started, clock(), message))
    if not failed:
        publish(conn, run_no, clock())
    return run_no


def rebuild(conn, step: str, body: str) -> int:
    """Replace one table, using the job account. A failure leaves the old table as it was."""
    table = sql.Identifier(step)
    with conn.transaction():
        conn.execute(sql.SQL("DROP TABLE IF EXISTS {}").format(table))
        conn.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(JOB_ACCOUNT)))
        rows = conn.execute(sql.SQL("CREATE TABLE {} AS ").format(table) + sql.SQL(body)).rowcount
        conn.execute(sql.SQL("ANALYZE {}").format(table))      # so the next step is planned well
        conn.execute("RESET ROLE")
    return rows


def publish(conn, run_no: int, at: datetime) -> None:
    """Add what this run says about every day. Rows from earlier runs are never touched."""
    with conn.transaction():
        conn.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(JOB_ACCOUNT)))
        conn.execute("INSERT INTO published_results SELECT %s, visit_on, first_visit_pct, parcels, %s "
                     "FROM first_visit_daily", (run_no, at))
        conn.execute("RESET ROLE")


def daily(conn, days: int = 7) -> list[tuple]:
    """Newest days last: (day, parcels, number now, number when the day was first published)."""
    rows = conn.execute("""
        SELECT d.visit_on, d.parcels, d.first_visit_pct,
               (SELECT p.first_visit_pct FROM published_results p WHERE p.day = d.visit_on ORDER BY p.run_no LIMIT 1)
        FROM first_visit_daily d ORDER BY d.visit_on DESC LIMIT %s""", (days,)).fetchall()
    return rows[::-1]
