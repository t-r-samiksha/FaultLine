"""Keep an append-only record of what each run said about every day. Rows from earlier runs are never touched."""
from datetime import date, datetime

import psycopg

from . import settings

PUBLISHED = ["published_results", "published_steps", "published_groups"]


def shares(step: str, column: str, measure: str) -> str:
    """The % of a day's records that hold each value of a column."""
    return f"""SELECT '{measure}' AS measure, coalesce({column}::text, '(empty)') AS item, promise_date AS day,
       100.0 * count(*) / sum(count(*)) OVER (PARTITION BY promise_date) AS value
FROM {step} WHERE promise_date <= %(day)s GROUP BY 2, 3"""


def columns(query: str, *measures: str) -> str:
    """Turn a query with one column for each measurement into one row for each."""
    pairs = ", ".join(f"('{name}', {name}::numeric)" for name in measures)
    return f"SELECT m.measure, '' AS item, q.day, m.value FROM ({query}) q CROSS JOIN LATERAL (VALUES {pairs}) m(measure, value)"


# The health measurements of each step: (step, query for measure, item, day and value).
MEASUREMENTS = [
    ("stg_scans", columns("""SELECT s.promise_date AS day,
       100.0 * count(x.tracking_no) / count(DISTINCT s.tracking_no) AS rows_per_100,
       100.0 * (count(x.tracking_no) - count(DISTINCT (x.tracking_no, x.event_type))
                FILTER (WHERE x.tracking_no IS NOT NULL)) / nullif(count(x.tracking_no), 0) AS duplicate_pct,
       avg(extract(epoch FROM x.received_at - x.event_at)) AS delay_seconds
FROM shipments s LEFT JOIN stg_scans x ON x.tracking_no = s.tracking_no
WHERE s.promise_date <= %(day)s GROUP BY 1""", "rows_per_100", "duplicate_pct", "delay_seconds")),
    ("stg_scans", """SELECT 'scan_minute', x.event_type, s.promise_date,
       avg(extract(epoch FROM x.event_at - (s.promise_date::timestamp AT TIME ZONE 'UTC'))) / 60
FROM shipments s JOIN stg_scans x ON x.tracking_no = s.tracking_no WHERE s.promise_date <= %(day)s GROUP BY 2, 3"""),
    ("stg_scans", """SELECT 'scan_type_pct', x.event_type, s.promise_date,
       100.0 * count(*) / sum(count(*)) OVER (PARTITION BY s.promise_date)
FROM shipments s JOIN stg_scans x ON x.tracking_no = s.tracking_no WHERE s.promise_date <= %(day)s GROUP BY 2, 3"""),
    ("int_journey", columns("""SELECT s.promise_date AS day,
       100.0 * count(j.tracking_no) / count(DISTINCT s.tracking_no) AS rows_per_100,
       100.0 * (count(j.tracking_no) - count(DISTINCT j.tracking_no)) / nullif(count(j.tracking_no), 0) AS duplicate_pct,
       100.0 * count(*) FILTER (WHERE j.tracking_no IS NOT NULL AND
           (j.hub_departed_at IS NULL OR j.out_for_delivery_at IS NULL OR j.delivered_local IS NULL))
           / nullif(count(j.tracking_no), 0) AS missing_pct,
       avg(extract(epoch FROM j.delivered_local - j.promise_date)) / 60 AS delivered_minute
FROM shipments s LEFT JOIN int_journey j ON j.tracking_no = s.tracking_no
WHERE s.promise_date <= %(day)s GROUP BY 1""", "rows_per_100", "duplicate_pct", "missing_pct", "delivered_minute")),
    ("int_journey", shares("int_journey", "station_code", "station_pct")),
    ("fct_on_time", columns("""SELECT j.promise_date AS day,
       100.0 * count(f.tracking_no) / count(DISTINCT j.tracking_no) AS rows_per_100,
       100.0 * (count(f.tracking_no) - count(DISTINCT f.tracking_no)) / nullif(count(f.tracking_no), 0) AS duplicate_pct,
       100.0 * avg(f.on_time::int) AS on_time_pct
FROM int_journey j LEFT JOIN fct_on_time f ON f.tracking_no = j.tracking_no
WHERE j.promise_date <= %(day)s GROUP BY 1""", "rows_per_100", "duplicate_pct", "on_time_pct")),
    ("fct_on_time", shares("fct_on_time", "promised_time", "promised_time_pct")),
    ("fct_on_time", shares("fct_on_time", "station_code", "station_pct")),
    ("on_time_daily", columns("""SELECT d.promise_date AS day, 100.0 AS rows_per_100, d.on_time_pct,
       abs(d.on_time_pct - round(100.0 * avg(f.on_time::int), 1)) AS recount_gap
FROM on_time_daily d LEFT JOIN fct_on_time f ON f.promise_date = d.promise_date
WHERE d.promise_date <= %(day)s GROUP BY 1, d.on_time_pct""", "rows_per_100", "on_time_pct", "recount_gap")),
]

# metric -> which parcels are bad, how to find them, and the station they belong to.
GROUPS = {"on_time_pct": ("NOT f.on_time", "JOIN", "f.station_code"),
          "parcels_counted_pct": ("f.tracking_no IS NULL", "LEFT JOIN", "s.dest_station")}


def publish(conn, day: date, at: datetime) -> None:
    """Add what this run says about every day up to `day`. A measurement that cannot be made is left out."""
    run_no = conn.execute("SELECT coalesce(max(run_no), 0) + 1 FROM published_results").fetchone()[0]
    values = {"run_no": run_no, "day": day, "at": at}
    conn.execute("INSERT INTO published_results SELECT %(run_no)s, promise_date, on_time_pct, parcels, %(at)s "
                 "FROM on_time_daily WHERE promise_date <= %(day)s AND on_time_pct IS NOT NULL", values)
    for step, query in MEASUREMENTS:
        add(conn, f"INSERT INTO published_steps SELECT %(run_no)s, '{step}', q.* FROM ({query}) q(measure, item, day, value)",
            values)
    for metric, (bad, join, station) in GROUPS.items():
        add(conn, f"""INSERT INTO published_groups
SELECT %(run_no)s, '{metric}', s.promise_date, g.field, g.value, count(*), count(*) FILTER (WHERE {bad}),
       count(*) FILTER (WHERE {bad} AND s.priority = 'healthcare')
FROM shipments s {join} fct_on_time f ON f.tracking_no = s.tracking_no
CROSS JOIN LATERAL (VALUES ('station_code', {station}), ('origin_hub', s.origin_hub), ('service', s.service),
                           ('priority', s.priority)) AS g(field, value)
WHERE s.promise_date <= %(day)s AND g.value IS NOT NULL GROUP BY 3, 4, 5""", values)


def add(conn, statement: str, values: dict) -> None:
    """A renamed column must not stop the pipeline, only this measurement."""
    try:
        with conn.transaction():
            conn.execute(statement, values)
    except psycopg.Error:
        pass


def start_again(conn) -> None:
    conn.execute((settings.MODELS_DIR.parent / "db" / "published.sql").read_text(encoding="utf-8"))
