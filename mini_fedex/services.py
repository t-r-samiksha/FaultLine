"""Two services outside the database that jobs of the pipeline call before they start. A small table stands in for them.

A real job would send requests to them. Here it looks in the table, and stops with the same kind of error a real one would log."""
from . import settings

TABLE = """
CREATE TABLE IF NOT EXISTS services (
    name        text PRIMARY KEY,
    running     boolean NOT NULL,
    daily_limit int NOT NULL            -- calls that the pipeline's account may make in a day
)"""
USED_BY = {"stg_scans": "scan_gateway", "fct_on_time": "promise_api"}
DAILY_LIMIT, CALLS = 5000, settings.PARCELS_PER_DAY         # one call for each of today's parcels


class ServiceError(Exception):
    """What the service answered."""


def start_again(conn) -> None:
    conn.execute(TABLE)
    conn.execute("TRUNCATE services")
    for name in USED_BY.values():
        conn.execute("INSERT INTO services VALUES (%s, true, %s)", (name, DAILY_LIMIT))


def call(conn, job: str) -> None:
    """Before a job starts. A service that nobody set up yet, in an older database, works."""
    name = USED_BY.get(job)
    row = conn.execute("SELECT running, daily_limit FROM services WHERE name = %s", (name,)).fetchone()
    if row and not row[0]:
        raise ServiceError(f"{name} is unavailable: connection refused")
    if row and row[1] < CALLS:
        raise ServiceError(f"quota exceeded for {name}: {row[1]} calls a day are allowed and {CALLS} are needed")
