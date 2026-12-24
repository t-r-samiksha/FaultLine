"""Read Mini FedEx. All SQL and all parcel knowledge lives here, not in the engine."""
import hashlib
import os
import re
import secrets
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Iterator

import psycopg
from psycopg import sql

from .base import (Check, DomainCheck, Fact, LastRun, NotAvailable, PlatformBusy, PlatformError,
                   PlatformUnavailable, Undo)

READER_URL = os.getenv("PLATFORM_DB_URL",
                       "postgresql://faultline_reader:reader@127.0.0.1:5434/platform")

# Tables that must never be copied unless we know which column to replace.
HOLDS_TRACKING_NUMBERS = {"shipments", "raw_scans"}

# Append-only: what each earlier run said about every day. A rebuild cannot change them.
HISTORY_TABLES = ["published_results", "published_steps", "published_groups"]

# Average times are in UTC, so weeks on both sides of a clock change would differ by an hour.
SCANS = """
SELECT s.promise_date AS day,
       100.0 * count(x.tracking_no) / count(DISTINCT s.tracking_no) AS rows_per_100,
       100.0 * (count(x.tracking_no) - count(DISTINCT (x.tracking_no, x.event_type))
                FILTER (WHERE x.tracking_no IS NOT NULL)) / nullif(count(x.tracking_no), 0) AS duplicate_pct,
       avg(extract(epoch FROM x.received_at - x.event_at)) AS delay_seconds
FROM shipments s LEFT JOIN stg_scans x ON x.tracking_no = s.tracking_no
WHERE s.promise_date = ANY(%s) GROUP BY 1 ORDER BY 1"""

SCAN_TIMES = """
SELECT s.promise_date AS day, x.event_type AS value,
       avg(extract(epoch FROM x.event_at - (s.promise_date::timestamp AT TIME ZONE 'UTC'))) / 60 AS number
FROM shipments s JOIN stg_scans x ON x.tracking_no = s.tracking_no
WHERE s.promise_date = ANY(%s) GROUP BY 1, 2 ORDER BY 1, 2"""

SCAN_SHARES = """
SELECT s.promise_date AS day, x.event_type AS value,
       100.0 * count(*) / sum(count(*)) OVER (PARTITION BY s.promise_date) AS number
FROM shipments s JOIN stg_scans x ON x.tracking_no = s.tracking_no
WHERE s.promise_date = ANY(%s) GROUP BY 1, 2 ORDER BY 1, 2"""

JOURNEYS = """
SELECT s.promise_date AS day,
       100.0 * count(j.tracking_no) / count(DISTINCT s.tracking_no) AS rows_per_100,
       100.0 * (count(j.tracking_no) - count(DISTINCT j.tracking_no))
           / nullif(count(j.tracking_no), 0) AS duplicate_pct,
       100.0 * count(*) FILTER (WHERE j.tracking_no IS NOT NULL AND
           (j.hub_departed_at IS NULL OR j.out_for_delivery_at IS NULL OR j.delivered_local IS NULL))
           / nullif(count(j.tracking_no), 0) AS missing_pct,
       avg(extract(epoch FROM j.delivered_local - j.promise_date)) / 60 AS delivered_minute
FROM shipments s LEFT JOIN int_journey j ON j.tracking_no = s.tracking_no
WHERE s.promise_date = ANY(%s) GROUP BY 1 ORDER BY 1"""

ON_TIME = """
SELECT j.promise_date AS day,
       100.0 * count(f.tracking_no) / count(DISTINCT j.tracking_no) AS rows_per_100,
       100.0 * (count(f.tracking_no) - count(DISTINCT f.tracking_no))
           / nullif(count(f.tracking_no), 0) AS duplicate_pct,
       100.0 * avg(f.on_time::int) AS on_time_pct
FROM int_journey j LEFT JOIN fct_on_time f ON f.tracking_no = j.tracking_no
WHERE j.promise_date = ANY(%s) GROUP BY 1 ORDER BY 1"""

DASHBOARD = """
SELECT x.day, 100.0 * count(DISTINCT d.promise_date) AS rows_per_100, d.on_time_pct,
       abs(d.on_time_pct - round(100.0 * avg(f.on_time::int), 1)) AS recount_gap
FROM unnest(%s::date[]) AS x(day) LEFT JOIN on_time_daily d ON d.promise_date = x.day
LEFT JOIN fct_on_time f ON f.promise_date = d.promise_date
GROUP BY x.day, d.on_time_pct ORDER BY 1"""

# The newest day with shipments must have a number. Shipments promised for later days do not count,
# so "today" is the day of the platform's newest scan or job. If the job that makes the number did not
# succeed in its last run, the number for that day is left over from an earlier run and does not count.
HISTORY = """
WITH clock AS (
    SELECT (greatest({newest_scan}, (SELECT max(started_at) FROM job_runs)) AT TIME ZONE 'UTC')::date AS today
), due AS ({due}
), numbers AS ({numbers}
), last_run AS (SELECT status FROM job_runs WHERE job = '{step}' ORDER BY run_id DESC LIMIT 1
), all_days AS (
    SELECT coalesce(n.day, d.day) AS day,
           CASE WHEN d.day IS NULL OR (SELECT status FROM last_run) = 'success' THEN n.value END AS value
    FROM numbers n FULL JOIN due d ON d.day = n.day
)
SELECT day, value FROM all_days
WHERE day > (SELECT max(day) FROM all_days) - %s ORDER BY 1"""

# What a day's number was when it was first published, and what the platform shows now.
PUBLISHED = """
WITH published AS ({published}), numbers AS ({numbers}),
first AS (SELECT DISTINCT ON (day) day, value, count(*) OVER (PARTITION BY day) AS runs
          FROM published ORDER BY day, run_no)
SELECT f.day, f.value AS first, n.value AS now, f.runs FROM first f LEFT JOIN numbers n ON n.day = f.day
WHERE f.day > (SELECT max(day) FROM first) - %s ORDER BY 1"""

FIRST_STEPS = """
SELECT DISTINCT ON (measure, item, day) day, measure, item, value FROM published_steps
WHERE step = %s AND day = ANY(%s) ORDER BY measure, item, day, run_no"""

FIRST_GROUPS = """
SELECT DISTINCT ON (day, field, value) day, field, value, records, bad, priority_bad FROM published_groups
WHERE metric = %s AND day = ANY(%s) ORDER BY day, field, value, run_no"""

ON_TIME_VALUE = "SELECT promise_date AS day, on_time_pct AS value FROM on_time_daily"

# Parcels can disappear while the on-time percentage still looks normal. Counting them against the
# shipments that were due avoids a false alarm on a quiet day.
COUNTED_VALUE = """SELECT d.promise_date AS day, 100.0 * d.parcels / s.due AS value
FROM on_time_daily d JOIN (SELECT promise_date, count(*) AS due FROM shipments GROUP BY 1) s
  ON s.promise_date = d.promise_date"""

# What the pipeline made of every parcel that was due on one day.
PARCEL_RESULTS = """
SELECT s.tracking_no AS record, s.priority,
       CASE WHEN f.tracking_no IS NULL THEN 'missing' WHEN f.on_time THEN 'good'
            WHEN NOT f.on_time THEN 'bad' ELSE 'unknown' END AS result
FROM shipments s LEFT JOIN fct_on_time f ON f.tracking_no = s.tracking_no
WHERE s.promise_date = %s"""

# Do the scans of the late parcels make sense? A hub's usual latest time is the middle of its past latest times.
LATE_JOURNEYS = """
WITH hub AS (
    SELECT s.promise_date, s.origin_hub, j.tracking_no,
           (j.hub_departed_at AT TIME ZONE h.timezone) - s.promise_date AS left_hub
    FROM int_journey j JOIN shipments s ON s.tracking_no = j.tracking_no
    JOIN stations h ON h.station_code = s.origin_hub WHERE s.promise_date = ANY(%s)
), latest AS (
    SELECT origin_hub, max(left_hub) AS left_hub FROM hub WHERE promise_date <> %s GROUP BY origin_hub, promise_date
), usual AS (
    SELECT origin_hub, percentile_cont(0.5) WITHIN GROUP (ORDER BY left_hub) AS left_hub FROM latest GROUP BY 1
)
SELECT count(*) AS late,
       count(*) FILTER (WHERE j.delivered_at > j.delivered_received_at + interval '5 minutes') AS future_scan,
       count(*) FILTER (WHERE j.delivered_at < j.out_for_delivery_at) AS wrong_order,
       count(*) FILTER (WHERE hub.left_hub > usual.left_hub + interval '15 minutes') AS left_hub_late
FROM fct_on_time f JOIN shipments s ON s.tracking_no = f.tracking_no
JOIN int_journey j ON j.tracking_no = f.tracking_no
LEFT JOIN hub ON hub.tracking_no = f.tracking_no LEFT JOIN usual ON usual.origin_hub = s.origin_hub
WHERE f.promise_date = %s AND NOT f.on_time {group}"""

# column in LATE_JOURNEYS -> (kind of check, what it says, what it means). Bad data comes first:
# a delay cannot be read from a clock that is wrong.
JOURNEY_CHECKS = {
    "future_scan": ("future scan", "were stamped as delivered after the server received the scan",
                    "bad source data"),
    "wrong_order": ("scan order", "were delivered before they went out for delivery", "bad source data"),
    "left_hub_late": ("hub departure", "also left their hub later than usual", "real delay"),
}

JOB_RUNS = """
SELECT job, status, started_at, finished_at, log_text FROM job_runs
WHERE started_at >= %s AND started_at < %s ORDER BY run_id"""

# What an error in a job log is about: (kind, pattern that finds the object).
ERRORS = [("schema", r"column \W?(?:\w+\.)?(\w+)\W? does not exist"),
          ("schema", r"relation \W?(?:\w+\.)?(\w+)\W? does not exist"),
          ("denial", r"permission denied for (?:table|view|relation|schema) \W?(\w+)"),
          ("quota", r"quota exceeded for \W?(\w+)"),
          ("outage", r"(\w+)\W? is (?:unavailable|unreachable)")]

# The current time would give another answer in the sandbox. age() with one value also uses today.
CURRENT_TIME = re.compile(
    r"\b(?:now|clock_timestamp|statement_timestamp|transaction_timestamp|timeofday)\s*\("
    r"|\b(?:current_date|current_time|current_timestamp|localtime|localtimestamp)\b"
    r"|'\s*(?:now|today|yesterday|tomorrow)\s*'|\bage\s*\([^,()]*\)", re.IGNORECASE)

# Severity: this many bad parcels of this priority make an incident S1, however small it is.
PRIORITY, PRIORITY_LIMIT = "healthcare", 10

GROUPS = """
SELECT s.promise_date AS day, g.field, g.value, count(*) AS records,
       count(*) FILTER (WHERE {bad}) AS bad,
       count(*) FILTER (WHERE {bad} AND s.priority = '{priority}') AS priority_bad
FROM shipments s {join} fct_on_time f ON f.tracking_no = s.tracking_no
CROSS JOIN LATERAL (VALUES {fields}) AS g(field, value)
WHERE s.promise_date = ANY(%s) GROUP BY 1, 2, 3 ORDER BY 1, 2, 3"""


@dataclass
class Metric:
    step: str               # the step that makes it
    value: str              # a query for {day, value}
    bad: str                # which records are bad
    join: str               # how shipments join to fct_on_time to find them
    fields: dict[str, str]  # descriptive fields that bad records can share, and where to find them
    published: str          # a query for {run_no, day, value} in the append-only record


SHIPMENT_FIELDS = {"origin_hub": "s.origin_hub", "service": "s.service", "priority": "s.priority"}
METRICS = {
    "on_time_pct": Metric("on_time_daily", ON_TIME_VALUE, "NOT f.on_time", "JOIN",
                          {"station_code": "f.station_code"} | SHIPMENT_FIELDS,
                          "SELECT run_no, day, on_time_pct AS value FROM published_results"),
    "parcels_counted_pct": Metric("on_time_daily", COUNTED_VALUE, "f.tracking_no IS NULL", "LEFT JOIN",
                                  {"station_code": "s.dest_station"} | SHIPMENT_FIELDS,
                                  """SELECT p.run_no, p.day, 100.0 * p.parcels_counted / s.due AS value
FROM published_results p JOIN (SELECT promise_date, count(*) AS due FROM shipments GROUP BY 1) s
  ON s.promise_date = p.day"""),
}

LAST_RUNS = """
SELECT DISTINCT ON (job) job, version FROM job_runs ORDER BY job, run_id DESC"""

# Reset data starts again at run ID 1, with nearly the same times. xmin is the number of the database
# transaction that wrote the row, so it tells two such runs apart.
NEWEST_RUN = """
SELECT DISTINCT ON (job) job, run_id, version, status, started_at, finished_at, xmin::text AS written_by
FROM job_runs ORDER BY job, run_id DESC"""
ENDED = {"success", "failed", "skipped"}

# Shorter than the second after which the database looks for deadlocks, so we always give way first.
LOCK_WAIT = "-c lock_timeout=500"

READABLE_TABLES = """
SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'platform' AND c.relkind = 'r' AND has_table_privilege(c.oid, 'SELECT') ORDER BY 1"""

LOGGED = """
SELECT c.change_id AS ref, c.layer, c.target, c.summary, c.before_ref, c.after_ref, c.effective_at,
       true AS logged
FROM change_log c WHERE c.effective_at >= %s AND c.effective_at < %s
UNION ALL
SELECT 'unlogged ' || m.model || ' v' || m.version, 'code', m.model,
       'Version ' || m.version || ' was deployed but is not in the change log',
       'v' || (m.version - 1), 'v' || m.version, m.deployed_at, false
FROM deployed_models m
WHERE m.deployed_at >= %s AND m.deployed_at < %s AND m.version > 1
  AND NOT EXISTS (SELECT 1 FROM change_log c WHERE c.layer = 'code' AND c.after_ref = 'v' || m.version
                  AND split_part(c.target, '.', 1) = m.model)
ORDER BY effective_at, ref"""

# Every new value of a setting in the period, with the value before it.
NEW_SETTINGS = """
SELECT * FROM (
    SELECT table_name, key, setting, value, valid_from,
           lag(value) OVER (PARTITION BY table_name, key, setting ORDER BY valid_from) AS before
    FROM settings_history) h
WHERE valid_from >= %s AND valid_from < %s AND value IS DISTINCT FROM before ORDER BY valid_from, table_name, key"""

# The data rules. Only a repeated scan or an unknown value breaks one. A late parcel never does.
SCAN_TYPES = ["HUB_DEPARTED", "OUT_FOR_DELIVERY", "DELIVERED"]

COPIES = """SELECT scan_id, batch_id, received_at, row_number() OVER (
               PARTITION BY tracking_no, event_type ORDER BY received_at, scan_id) AS copy FROM raw_scans"""
REPEATED_BATCHES = f"""
SELECT batch_id, count(*) AS scans, min(received_at) AS first_at FROM ({COPIES}) c
WHERE copy > 1 AND received_at >= %s AND received_at < %s GROUP BY 1 ORDER BY 1"""

UNKNOWN_TYPES = """
SELECT event_type AS value, count(*) AS scans, min(event_at) AS first_at FROM raw_scans
WHERE event_type <> ALL(%s) AND received_at >= %s AND received_at < %s GROUP BY 1 ORDER BY 1"""

UNKNOWN_STATIONS = """
SELECT station_code AS value, count(*) AS scans, min(event_at) AS first_at FROM raw_scans
WHERE station_code NOT IN (SELECT station_code FROM stations) AND received_at >= %s AND received_at < %s
GROUP BY 1 ORDER BY 1"""

# Which normal scan types do the parcels with the unknown type lack?
MISSING_TYPES = """
WITH p AS (SELECT DISTINCT tracking_no FROM raw_scans WHERE event_type = %s)
SELECT k.type, count(*) AS lacking, (SELECT count(*) FROM p) AS parcels
FROM p CROSS JOIN unnest(%s::text[]) AS k(type)
WHERE NOT EXISTS (SELECT 1 FROM raw_scans r WHERE r.tracking_no = p.tracking_no AND r.event_type = k.type)
GROUP BY 1 ORDER BY 1"""

# A column as the change log names it: event_at, or event_at timestamptz.
COLUMN = re.compile(r"(\w+)(?:\s+([a-z][a-z ]*))?")

# column in the query -> (name to show, smallest change that matters, smallest normal variation)
NUMBERS = {
    "rows_per_100": ("rows per 100 input records", 2, 0.5),
    "duplicate_pct": ("duplicate %", 0.5, 0.1),
    "missing_pct": ("records with missing times %", 0.5, 0.1),
    "delay_seconds": ("average seconds from scan to server", 60, 5),
    "delivered_minute": ("average local delivery time, minutes after midnight", 5, 1),
    "on_time_pct": ("on-time %", 2, 0.5),
    "recount_gap": ("gap between the number and a recount", 0.1, 0.02),
}


@contextmanager
def platform_errors():
    """Say why the platform could not be read, for callers that will try again."""
    try:
        yield
    except psycopg.errors.LockNotAvailable:
        raise PlatformBusy("The platform's tables are locked") from None
    except psycopg.Error as error:
        raise PlatformUnavailable(f"The platform cannot be read: {error}") from None


def shares(table: str, column: str) -> str:
    """SQL for the % of records holding each value. Only called with names from this file."""
    return f"""
SELECT promise_date AS day, coalesce({column}::text, '(empty)') AS value,
       100.0 * count(*) / sum(count(*)) OVER (PARTITION BY promise_date) AS number
FROM {table} WHERE promise_date = ANY(%s) GROUP BY 1, 2 ORDER BY 1, 2"""


def version_number(ref: str | None) -> int | None:
    match = re.fullmatch(r"v(\d+)", ref or "")
    return int(match[1]) if match else None


def change_row(ref: str, layer: str, target: str, summary: str, effective_at: str, after_ref: str) -> dict:
    """A change that we found in the platform itself, not in its change log."""
    return {"ref": ref, "layer": layer, "target": target, "summary": summary, "before_ref": None,
            "after_ref": after_ref, "effective_at": effective_at, "logged": False, "ran": None}


def without_comments(text: str) -> str:
    """Text inside quotes is matched first, so a quoted '--' does not start a comment."""
    return re.sub(r"('(?:[^']|'')*')|--[^\n]*|/\*.*?\*/", lambda m: m[1] or " ", text, flags=re.DOTALL)


def read_error(log: str | None) -> dict | None:
    """Pick the error out of a job log. The rest of the log is never kept, and never followed."""
    line = next((part for part in (log or "").splitlines() if part.startswith("ERROR")), None)
    if line is None:
        return None
    account = re.search(r"^account=(\w+)", log, re.MULTILINE)
    error = {"kind": "other", "object": None, "account": account and account[1], "text": line[:300]}
    for kind, pattern in ERRORS:
        if match := re.search(pattern, line, re.IGNORECASE):
            return error | {"kind": kind, "object": match[1]}
    return error


def plain(value):
    """Turn a database value into a JSON value."""
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    if isinstance(value, Decimal):
        return round(float(value), 4)
    return value.isoformat() if isinstance(value, date) else value


def read_last_run(conn) -> LastRun | None:
    rows = conn.execute(NEWEST_RUN).fetchall()
    if not rows:
        return None
    return LastRun(key=hashlib.sha256(repr([[str(value) for value in row] for row in rows]).encode()).hexdigest(),
                   finished=all(row[3] in ENDED for row in rows))


class MiniFedexConnector:
    name = "mini_fedex"
    priority_limit = PRIORITY_LIMIT
    record_words = {"records": "parcels", "good": "on time", "bad": "late"}
    main_metric, metrics = "on_time_pct", list(METRICS)
    history_tables = HISTORY_TABLES

    def __init__(self, url: str = READER_URL, hold: bool = False):
        """hold makes a reset wait until we have finished reading. A snapshot alone does not stop one."""
        self.conn = self._connect(url, LOCK_WAIT if hold else "")
        try:
            self._refuse_if_writable()
            tables = [name for name, in self.conn.execute(READABLE_TABLES)] if hold else []
            self.conn.rollback()
            # One read-only snapshot, so every fact comes from the same moment.
            self.conn.read_only = True
            self.conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
            if tables:      # before the snapshot, or a reset could slip in between
                self.conn.execute(sql.SQL("LOCK TABLE {} IN ACCESS SHARE MODE").format(
                    sql.SQL(", ").join(map(sql.Identifier, tables))))
            self.conn.execute("SELECT 1")       # opens the snapshot, so later savepoints stay inside it
            self._renamed = self._find_old_names()
        except BaseException:
            self.conn.close()
            raise
        self._salt = secrets.token_hex(16)      # makes the replacement IDs impossible to guess

    @classmethod
    def holding(cls, url: str = READER_URL) -> "MiniFedexConnector":
        with platform_errors():
            return cls(url, hold=True)

    @classmethod
    def newest_run(cls, url: str = READER_URL) -> LastRun | None:
        """One quick look for the watcher. It never waits long, and never blocks the pipeline."""
        with platform_errors(), cls._connect(url, LOCK_WAIT, tries=1) as conn:
            return read_last_run(conn)

    def last_run(self) -> LastRun | None:
        return read_last_run(self.conn)

    def release(self) -> None:
        """End the snapshot and its locks, so the pipeline can run. Later reads each see the newest data."""
        self.conn.rollback()
        self.conn.autocommit = True

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.conn.close()

    @staticmethod
    def _connect(url: str, options: str = "", tries: int = 3):
        for attempt in range(tries):
            try:
                return psycopg.connect(url, connect_timeout=5,
                                       options=f"-c search_path=platform -c statement_timeout=30000 {options}")
            except psycopg.OperationalError as error:
                last = error
        raise PlatformUnavailable(f"Cannot reach the platform after {tries} tries: {last}")

    def _refuse_if_writable(self) -> None:
        """Try a write that would change no rows. It must be refused."""
        try:
            self.conn.execute("DELETE FROM shipments WHERE false")
        except psycopg.errors.InsufficientPrivilege:
            return
        except psycopg.errors.UndefinedTable:
            raise PlatformUnavailable("The platform has no data yet.") from None
        finally:
            self.conn.rollback()
        raise PlatformError("This login can write to the platform. FAULTLINE needs a read-only login.")

    def _ask(self, query: str, params: tuple = ()) -> Fact:
        """Run one query. If a table or column is gone, the answer is empty and the request says why."""
        query = self._with_old_names(query)
        request = query.strip()
        if params:
            request += f"\n-- parameters: {plain(params)}"
        try:
            with self.conn.transaction():       # a savepoint, so one failed query does not end the snapshot
                cursor = self.conn.execute(query, params)
                names = [column.name for column in cursor.description]
                rows = [dict(zip(names, map(plain, row))) for row in cursor]
        except (psycopg.errors.UndefinedColumn, psycopg.errors.UndefinedTable, psycopg.errors.UndefinedFunction,
                psycopg.errors.DatatypeMismatch) as error:
            return Fact(f"{self.name} database", f"{request}\n-- not available: {error.diag.message_primary}", [])
        return Fact(f"{self.name} database", request, rows)

    def _columns(self, table: str) -> list[tuple[str, str]]:
        return self.conn.execute(
            "SELECT attname, format_type(atttypid, atttypmod) FROM pg_attribute "
            "WHERE attrelid = to_regclass(%s) AND attnum > 0 AND NOT attisdropped ORDER BY attnum",
            (f"platform.{table}",)).fetchall()

    def _find_old_names(self) -> dict[str, dict[str, str]]:
        """{table: {name now: old name}}, from logged schema changes that match the table as it is now."""
        renamed = {}
        for target, before, after in self.conn.execute(
                "SELECT target, before_ref, after_ref FROM change_log WHERE layer = 'schema' ORDER BY effective_at"):
            table = target.split(".")[0]
            old, new = COLUMN.fullmatch(before or ""), COLUMN.fullmatch(after or "")
            now = {name for name, _ in self._columns(table)}
            if old and new and new[1] in now and old[1] not in now:
                renamed.setdefault(table, {})[new[1]] = old[1]
        return renamed

    def _with_old_names(self, query: str) -> str:
        """Our own queries use the original column names, so give a changed table those names again."""
        views = []
        for table, names in self._renamed.items():
            if re.search(rf"\b{table}\b", query):
                columns = ", ".join(f'"{now}" AS "{names.get(now, now)}"' for now, _ in self._columns(table))
                views.append(f"{table} AS (SELECT {columns} FROM platform.{table})")
        if not views:
            return query
        query = query.strip()
        rest = f", {query[4:]}" if query.upper().startswith("WITH") else f" {query}"
        return f"WITH {', '.join(views)}{rest}"

    def _has(self, table: str, column: str) -> bool:
        names = self._renamed.get(table, {})
        return column in {names.get(now, now) for now, _ in self._columns(table)}

    def watched_metrics(self, metric: str) -> list[str]:
        return [metric] + [name for name in METRICS if name != metric]

    def metric_step(self, metric: str) -> str:
        return METRICS[metric].step

    def metric_history(self, metric: str, days: int) -> Fact:
        chosen = METRICS[metric]        # also stops any unknown metric name reaching the SQL
        dated = self._has("shipments", "promise_date")
        due = ("SELECT max(promise_date) AS day FROM shipments, clock WHERE promise_date <= today" if dated
               else "SELECT today AS day FROM clock")
        numbers = chosen.value if dated or "shipments" not in chosen.value else "SELECT NULL::date AS day, 0 AS value"
        newest_scan = "(SELECT max(received_at) FROM raw_scans)" if self._has("raw_scans", "received_at") else "NULL"
        return self._ask(HISTORY.format(newest_scan=newest_scan, due=due, numbers=numbers, step=chosen.step), (days,))

    def published_history(self, metric: str, days: int) -> Fact:
        chosen = METRICS[metric]
        return self._ask(PUBLISHED.format(published=chosen.published, numbers=chosen.value), (days,))

    def lineage(self, all_versions: bool = False) -> Fact:
        """Read the inputs of each step from its SQL. Only the pairs are kept, not the SQL."""
        newest = "" if all_versions else "DISTINCT ON (model) "
        query = f"SELECT {newest}model, sql_text FROM deployed_models ORDER BY model, version DESC"
        models = self.conn.execute(query).fetchall()
        tables = {row[0] for row in self.conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'platform'")}
        pairs = set()
        for model, text in models:
            found = re.findall(r'\b(?:FROM|JOIN)\s+(?:"?\w+"?\.)?"?(\w+)', without_comments(text), re.IGNORECASE)
            pairs |= {(name, model) for name in found if name in tables and name != model}
        return Fact(f"{self.name} deployed SQL", query + "\n-- then: table names after FROM and JOIN",
                    [list(pair) for pair in sorted(pairs)])

    def components(self) -> Fact:
        return self._ask("SELECT name, can_alter FROM components ORDER BY name")

    def step_checks(self, step: str, days: list[date]) -> list[tuple[Fact, list[Check]]]:
        """Today is measured in the tables. Past days use what was first published, because a rebuild changes them too."""
        first = self._ask(FIRST_STEPS, (step, [day for day in days if day != max(days)]))
        numbers = lambda query: self._numbers(query, days, first.result)
        by_value = lambda query, *rest, **more: self._by_value(query, days, first.result, *rest, **more)
        if step == "stg_scans":
            checks = [numbers(SCANS),
                      by_value(SCAN_TIMES, "scan_minute", "average minute of {}", 5, 1, fill=None),
                      by_value(SCAN_SHARES, "scan_type_pct", "% of scans with type {}", 2, 0.5, is_note=True)]
        elif step == "int_journey":
            checks = [numbers(JOURNEYS),
                      by_value(shares(step, "station_code"), "station_pct", "% with station_code {}", 2, 0.5, is_note=True)]
        elif step == "fct_on_time":
            checks = [numbers(ON_TIME),
                      by_value(shares(step, "promised_time"), "promised_time_pct", "% with promised_time {}", 2, 0.5),
                      by_value(shares(step, "station_code"), "station_pct", "% with station_code {}", 2, 0.5, is_note=True)]
        elif step == "on_time_daily":
            checks = [numbers(DASHBOARD)]
        else:
            return []
        return [(first, [])] + checks

    def _numbers(self, query: str, days: list[date], first: list[dict]) -> tuple[Fact, list[Check]]:
        """One check for each number column in the query."""
        fact = self._ask(query, (days,))
        checks = []
        for column, (name, min_change, floor) in NUMBERS.items():
            if fact.result and column in fact.result[0]:
                values = {r["day"]: r[column] for r in fact.result}
                values |= {r["day"]: r["value"] for r in first if r["measure"] == column}
                checks.append(Check(name, {date.fromisoformat(day): value for day, value in values.items()
                                           if value is not None}, min_change, floor))
        return fact, checks

    def _by_value(self, query: str, days: list[date], first: list[dict], measure: str, name: str, min_change: float,
                  floor: float, is_note: bool = False, fill: float | None = 0.0) -> tuple[Fact, list[Check]]:
        """One check for each value. A value that is absent on a day counts as `fill`."""
        fact = self._ask(query, (days,))
        earlier = [r | {"value": r["item"], "number": r["value"]} for r in first if r["measure"] == measure]
        rows = earlier + [r for r in fact.result if r["day"] not in {e["day"] for e in earlier}]
        seen = {date.fromisoformat(r["day"]) for r in rows}
        checks = []
        for value in sorted({r["value"] for r in rows}):
            values = {} if fill is None else dict.fromkeys(seen, fill)
            values |= {date.fromisoformat(r["day"]): r["number"] for r in rows if r["value"] == value}
            if fill is None and len(values) == 1:
                continue        # a brand-new value has nothing to compare with; its share is noted instead
            checks.append(Check(name.format(value), values, min_change, floor, is_note))
        return fact, checks

    def affected_groups(self, metric: str, days: list[date]) -> Fact:
        chosen = METRICS[metric]
        fields = ", ".join(f"('{name}', {place})" for name, place in chosen.fields.items())
        fact = self._ask(GROUPS.format(bad=chosen.bad, join=chosen.join, fields=fields, priority=PRIORITY), (days,))
        first = self._ask(FIRST_GROUPS, (metric, [day for day in days if day != max(days)]))
        published = {row["day"] for row in first.result}
        fact.result = first.result + [row for row in fact.result if row["day"] not in published]
        fact.request += f"\n-- and, for past days, as first published:\n{first.request}"
        return fact

    def priority_bad(self, metrics: list[str], day: date, field: str | None, value: str | None) -> Fact:
        first, *others = [METRICS[name] for name in metrics]
        group = f" AND {first.fields[field]} = %s" if field else ""
        bad = " OR ".join([f"({first.bad}{group})"] + [f"({other.bad})" for other in others])
        return self._ask(
            f"""SELECT count(DISTINCT s.tracking_no) AS priority_bad
FROM shipments s LEFT JOIN fct_on_time f ON f.tracking_no = s.tracking_no
WHERE s.promise_date = %s AND s.priority = %s AND ({bad})""", (day, PRIORITY) + ((value,) if field else ()))

    def first_bad_at(self, metric: str, day: date, field: str | None, value: str | None) -> Fact:
        chosen = METRICS[metric]
        group = f"AND {chosen.fields[field]} = %s" if field else ""
        return self._ask(
            f"""SELECT min(r.event_at::timestamptz) AS first_bad_at
FROM shipments s {chosen.join} fct_on_time f ON f.tracking_no = s.tracking_no
JOIN raw_scans r ON r.tracking_no = s.tracking_no
WHERE s.promise_date = %s AND {chosen.bad} {group}""", (day, value) if field else (day,))

    def changes(self, since: datetime, until: datetime) -> Fact:
        fact = self._ask(LOGGED, (since, until, since, until))
        last_run = dict(self.conn.execute(LAST_RUNS).fetchall())
        for row in fact.result:
            version = version_number(row["after_ref"])
            step = row["target"].split(".")[0]
            known = row["layer"] == "code" and version is not None and step in last_run
            row["ran"] = version <= last_run[step] if known else None
        fact.request += f"\n-- ran: compared with{LAST_RUNS}"
        for more in (self._add_settings(fact.result, since, until), self._add_broken_rules(fact.result, since, until)):
            fact.request += f"\n-- and:\n{more}"
        fact.result.sort(key=lambda row: (datetime.fromisoformat(row["effective_at"]), row["ref"]))
        return fact

    def _add_settings(self, rows: list[dict], since: datetime, until: datetime) -> str:
        """Link each new setting value to its log entry, or add it as a change nobody logged."""
        found = self._ask(NEW_SETTINGS, (since, until))
        logged = [row for row in rows if row["layer"] == "config"]
        for new in found.result:
            target = f"{new['table_name']}.{new['key']}.{new['setting']}"
            at = datetime.fromisoformat(new["valid_from"])
            entry = next((row for row in logged if "setting" not in row and row["target"] == target
                          and row["after_ref"] in (None, new["value"])
                          and abs(datetime.fromisoformat(row["effective_at"]) - at) <= timedelta(hours=1)), None)
            if entry is None:
                entry = change_row(f"unlogged {target}", "config", target,
                                   f"{target} was changed but is not in the change log", new["valid_from"],
                                   after_ref=new["value"])
                rows.append(entry)
            entry["before_ref"] = new["before"] or entry["before_ref"]
            entry["setting"] = [new["table_name"], new["key"], new["setting"], new["valid_from"]]
        return found.request

    def _add_broken_rules(self, rows: list[dict], since: datetime, until: datetime) -> str:
        """Add source data that breaks a data rule. A log entry about the same data is used if there is one."""
        logged = [row for row in rows if row["layer"] in ("source", "network")]
        batches = self._ask(REPEATED_BATCHES, (since, until))
        types = self._ask(UNKNOWN_TYPES, (SCAN_TYPES, since, until))
        stations = self._ask(UNKNOWN_STATIONS, (since, until))
        broken = [("batch", r["batch_id"], f"batch {r['batch_id']}", "raw_scans",
                   f"{r['scans']} scans in batch {r['batch_id']} had already arrived earlier", r["first_at"])
                  for r in batches.result]
        broken += [(column, r["value"], f"raw_scans.{column} = {r['value']}", f"raw_scans.{column}",
                    f"{r['scans']} scans have the unknown {column} {r['value']}", r["first_at"])
                   for column, fact in (("event_type", types), ("station_code", stations)) for r in fact.result]
        for rule, value, ref, target, summary, at in broken:
            entry = next((row for row in logged if value in re.findall(r"[\w-]+", " ".join(
                filter(None, (row["target"], row["summary"], row["after_ref"]))))), None)
            if entry is None:
                entry = change_row(ref, "source", target, summary, at, after_ref=value)
                rows.append(entry)
            entry["rewrites"] = True
            if entry["layer"] == "source":      # a logged network change has its own way to be undone
                entry["rule"] = [rule, value]
        for row in rows:
            row["clean"] = row["layer"] == "source" and "rule" not in row
        return "\n-- and:\n".join(f.request for f in (batches, types, stations))

    def notes(self, since: datetime, until: datetime) -> Fact:
        return self._ask("SELECT 'NOTE-' || note_id AS ref, written_at AS at, author, note AS text FROM ops_notes "
                         "WHERE written_at >= %s AND written_at < %s ORDER BY written_at, note_id", (since, until))

    def job_runs(self, since: datetime, until: datetime) -> Fact:
        fact = self._ask(JOB_RUNS, (since, until))
        for row in fact.result:
            row["error"] = read_error(row.pop("log_text"))
        fact.request += "\n-- error: read from log_text, the rest of the log is not kept"
        return fact

    def domain_checks(self, metric: str, days: list[date], field: str | None,
                      value: str | None) -> tuple[Fact | None, list[DomainCheck]]:
        if metric != "on_time_pct":     # parcels that disappeared have no late scans to ask about
            return None, []
        day = max(days)
        group = f"AND {METRICS[metric].fields[field]} = %s" if field else ""
        fact = self._ask(LATE_JOURNEYS.format(group=group), (days, day, day) + ((value,) if field else ()))
        if not fact.result:
            return fact, []
        counts = fact.result[0]
        late = counts["late"]
        return fact, [DomainCheck(kind, 2 * counts[column] > late if late else None,
                                  f"{counts[column]} of {late} late parcels {says}", finding)
                      for column, (kind, says, finding) in JOURNEY_CHECKS.items()]

    def uses_current_time(self, code: str) -> bool:
        return bool(CURRENT_TIME.search(without_comments(code)))

    def undo(self, change: dict, days: list[date]) -> tuple[Undo | None, str, Fact | None]:
        if change["layer"] == "code":
            return self._undo_code(change)
        if change["layer"] == "network" and change["target"] == "raw_scans.station_code":
            return self._undo_station_change(change, days)
        if change.get("setting"):
            return self._undo_setting(change)
        if change["layer"] == "schema":
            return self._undo_schema(change)
        if change.get("rule"):
            return self._undo_bad_data(*change["rule"])
        return None, "This kind of change cannot be undone in the sandbox", None

    def _undo_setting(self, change: dict) -> tuple[Undo | None, str, None]:
        if not change["before_ref"]:
            return None, f"The old value of {change['target']} is no longer known", None
        table, key, setting, valid_from = change["setting"]
        return Undo(f"Use {change['before_ref']} instead of {change['after_ref']}", "settings_history",
                    "UPDATE settings_history SET value = %s WHERE table_name = %s AND key = %s AND setting = %s "
                    "AND valid_from = %s", params=(change["before_ref"], table, key, setting, valid_from)), "", None

    def _undo_schema(self, change: dict) -> tuple[Undo | None, str, None]:
        """Give a column its old name or its old type back."""
        table = change["target"].split(".")[0]
        old, new = COLUMN.fullmatch(change["before_ref"] or ""), COLUMN.fullmatch(change["after_ref"] or "")
        if not old or not new:
            return None, f"The old or new column of {table} is not recorded", None
        now = {name for name, _ in self._columns(table)}
        if new[1] not in now or (old[1] in now and old[1] != new[1]):
            return None, f"The columns of {table} do not match this change, so it cannot be undone", None
        if old[1] != new[1]:
            command = sql.SQL("ALTER TABLE {} RENAME COLUMN {} TO {}").format(
                *map(sql.Identifier, (table, new[1], old[1])))
            label = f"Name the column {old[1]} instead of {new[1]}"
        elif old[2] and self.conn.execute("SELECT to_regtype(%s)", (old[2],)).fetchone()[0]:
            column, kind = sql.Identifier(old[1]), sql.SQL(old[2])      # COLUMN allows only letters and spaces
            command = sql.SQL("ALTER TABLE {} ALTER COLUMN {} TYPE {} USING {}::{}").format(
                sql.Identifier(table), column, kind, column, kind)
            label = f"Store {old[1]} as {old[2]} again"
        else:
            return None, f"The old type of {table}.{old[1]} is not recorded", None
        return Undo(label, table, command.as_string(self.conn), changes_shape=True), "", None

    def _undo_bad_data(self, rule: str, value: str) -> tuple[Undo | None, str, Fact | None]:
        """Leave out the repeated scans, or turn an unknown value back into the known one."""
        if rule == "batch":
            return Undo(f"Leave out the repeated scans of batch {value}", "raw_scans",
                        f"DELETE FROM raw_scans WHERE scan_id IN "
                        f"(SELECT scan_id FROM ({COPIES}) c WHERE copy > 1 AND batch_id = %s)", params=(value,)), "", None
        if rule == "station_code":      # the shipment still says where each scan was made
            return Undo(f"Put back the shipment's own station instead of {value}", "raw_scans",
                        "UPDATE raw_scans r SET station_code = CASE WHEN r.event_type = 'HUB_DEPARTED' "
                        "THEN s.origin_hub ELSE s.dest_station END FROM shipments s "
                        "WHERE s.tracking_no = r.tracking_no AND r.station_code = %s", params=(value,)), "", None
        fact = self._ask(MISSING_TYPES, (value, SCAN_TYPES))
        if not fact.result:             # nothing normal is missing, so these scans are extra
            return Undo(f"Leave out the extra scans of type {value}", "raw_scans",
                        "DELETE FROM raw_scans WHERE event_type = %s", params=(value,)), "", fact
        if len(fact.result) > 1 or fact.result[0]["lacking"] != fact.result[0]["parcels"]:
            return None, f"We cannot tell which scan type {value} replaced", fact
        original = fact.result[0]["type"]
        return Undo(f"Read {value} as {original}, the one scan type these parcels lack", "raw_scans",
                    "UPDATE raw_scans SET event_type = %s WHERE event_type = %s", params=(original, value)), "", fact

    def _undo_code(self, change: dict) -> tuple[Undo | None, str, None]:
        step = change["target"].split(".")[0]
        before, after = version_number(change["before_ref"]), version_number(change["after_ref"])
        if before is None or after is None:
            return None, "The change does not say which versions it moved between", None
        code = dict(self.conn.execute("SELECT version, sql_text FROM deployed_models WHERE model = %s "
                                      "AND version IN (%s, %s)", (step, before, after)).fetchall())
        if before not in code:
            return None, f"The earlier version v{before} of {step} is no longer stored", None
        for version in sorted(code):
            if self.uses_current_time(code[version]):
                return None, f"Not reliably replayable: {step} v{version} uses the current time", None
        return Undo(f"Run {step} v{before} instead of v{after}", step, code[before], after), "", None

    def _undo_station_change(self, change: dict, days: list[date]) -> tuple[Undo | None, str, Fact | None]:
        """The shipment still holds the original destination, so the old code can be put back."""
        old = [code.strip() for code in (change["before_ref"] or "").split(",") if code.strip()]
        new = [code.strip() for code in (change["after_ref"] or "").split(",") if code.strip()]
        if not old or not new:
            return None, "The change does not say which codes it replaced", None
        fact = self._ask("""SELECT count(*) AS scans,
       count(*) FILTER (WHERE s.dest_station <> ALL(%s)) AS without_original
FROM raw_scans r JOIN shipments s ON s.tracking_no = r.tracking_no
WHERE r.station_code = ANY(%s) AND s.promise_date = ANY(%s)""", (old + new, new, days))
        if fact.result[0]["without_original"]:
            return None, "Some scans have no matching original station, so the old codes cannot be restored", fact
        return Undo(f"Put back {', '.join(old)} instead of {', '.join(new)}", "raw_scans",
                    "UPDATE raw_scans r SET station_code = s.dest_station FROM shipments s "
                    "WHERE s.tracking_no = r.tracking_no AND r.station_code = ANY(%s)", params=(new,)), "", fact

    def code_that_ran(self) -> dict[str, str]:
        return dict(self.conn.execute(f"""SELECT DISTINCT ON (m.model) m.model, m.sql_text
FROM deployed_models m LEFT JOIN ({LAST_RUNS}) r ON r.job = m.model
WHERE r.version IS NULL OR m.version <= r.version ORDER BY m.model, m.version DESC""").fetchall())

    def metric_sql(self, metric: str) -> str:
        return METRICS[metric].value

    def record_results_sql(self) -> str:
        return PARCEL_RESULTS

    def records_due(self, day: date) -> Fact:
        return self._ask("SELECT priority, count(*) AS records FROM shipments WHERE promise_date = %s "
                         "GROUP BY 1 ORDER BY 1", (day,))

    def copy_table(self, table: str, days: list[date]) -> tuple[list[tuple[str, str]], Iterator[bytes]]:
        columns = self._columns(table)
        number = self._name_now(table, "tracking_no") if table in HOLDS_TRACKING_NUMBERS else None
        # The same tracking number always gets the same fake one, so records still match each other.
        chosen = sql.SQL(", ").join(
            sql.SQL("'P' || md5({} || {})").format(self._salt, sql.Identifier(name)) if name == number
            else sql.Identifier(name) for name, _ in columns)
        query = sql.SQL("SELECT {} FROM {}").format(chosen, sql.Identifier(table))
        if number:
            query += sql.SQL(" WHERE {} IN (SELECT {} FROM shipments WHERE {} = ANY({}))").format(
                sql.Identifier(number), sql.Identifier(self._name_now("shipments", "tracking_no")),
                sql.Identifier(self._name_now("shipments", "promise_date")), days)

        def rows() -> Iterator[bytes]:
            with self.conn.cursor().copy(sql.SQL("COPY ({}) TO STDOUT").format(query)) as copy:
                yield from (bytes(block) for block in copy)
        return columns, rows()

    def _name_now(self, table: str, original: str) -> str:
        """The current name of a column we must be able to find."""
        names = self._renamed.get(table, {})
        for now, _ in self._columns(table):
            if names.get(now, now) == original:
                return now
        raise NotAvailable(f"Column {original} of {table} cannot be found, so its rows are not safe to copy")
