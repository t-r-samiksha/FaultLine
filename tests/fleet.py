"""The invented ferry company with everything that can go wrong. Its data, its own pipeline and its connector, all in this file.

Its number is the share of crossings that arrive in time. It has two schemas: fleet_ops holds what the ships send and what people set,
fleet_dwh is what the pipeline builds. Steps: clean_calls > trips > arrivals > daily. A crossing sends three calls: left, near, arrived."""
import os
import time
from datetime import date, datetime, timedelta, timezone

import psycopg

from faultline.connectors.company import ChangedColumn, Changes, Copy, Notes, Published, Question, Records, Runs, Setting, SqlCompany, StepCheck, Steps, TheNumber
from faultline.connectors.base import Undo

OWNER_URL = os.getenv("TEST_DB_URL", "postgresql://pipeline:pipeline@127.0.0.1:5434/platform")
READER_URL = os.getenv("TEST_READER_URL", "postgresql://faultline_reader:reader@127.0.0.1:5434/platform")
TODAY, DAYS, A_DAY = date(2030, 3, 12), 57, 240        # today plus eight weeks. 40 crossings a day to each harbour
JOB, RUN_HOUR = "fleet_job", 23
HARBOURS, PIERS = ["H1", "H2", "H3", "H4", "H5", "H6"], ["North", "South"]
LATER = ("H3", "H4")            # their ships may arrive 45 minutes after the plan. H1 has 60 minutes, H5 and H6 have 20. H2 has no limit of its own, so the 10 minutes of the SQL are right for it

STEPS = {
    "clean_calls": """-- keep the first copy of each call
SELECT DISTINCT ON (crossing, kind) crossing, harbour, kind, called_at, received_at, batch
FROM fleet_ops.calls ORDER BY crossing, kind, received_at""",
    "trips": """WITH sides AS (
  SELECT crossing, max(harbour) FILTER (WHERE kind = 'arrived') AS harbour, max(called_at) FILTER (WHERE kind = 'left') AS left_at,
         max(called_at) FILTER (WHERE kind = 'near') AS near_at, max(called_at) FILTER (WHERE kind = 'arrived') AS arrived_at,
         max(received_at) FILTER (WHERE kind = 'arrived') AS arrived_received
  FROM fleet_dwh.clean_calls GROUP BY crossing)
SELECT s.*, c.due_on, c.class, s.arrived_at AT TIME ZONE 'UTC' + (SELECT v.value::int FROM fleet_ops.settings v
         WHERE v.harbour IN (s.harbour, 'all') AND v.name = 'hours_ahead' AND v.valid_from <= s.arrived_at
         ORDER BY v.harbour = 'all', v.valid_from DESC LIMIT 1) * interval '1 hour' AS arrived_local
FROM sides s JOIN fleet_ops.crossings c USING (crossing) WHERE s.arrived_at IS NOT NULL""",
    "arrivals": """-- a harbour with a new name has the limit of its old one. Without a limit, 10 minutes are allowed
SELECT t.crossing, t.harbour, t.due_on, coalesce(v.minutes, 10) AS allowed,
       t.arrived_local <= c.planned_local + coalesce(v.minutes, 10) * interval '1 minute' AS in_time
FROM fleet_dwh.trips t JOIN fleet_ops.crossings c USING (crossing)
LEFT JOIN fleet_ops.new_names n ON n.new_name = t.harbour
LEFT JOIN LATERAL (SELECT value::int AS minutes FROM fleet_ops.settings s WHERE s.name = 'allowed' AND s.harbour = coalesce(n.old_name, t.harbour)
  AND s.valid_from <= t.arrived_at ORDER BY s.valid_from DESC LIMIT 1) v ON true""",
    "daily": """SELECT due_on, count(*) AS crossings, round(100.0 * avg(in_time::int), 1) AS in_time_pct FROM fleet_dwh.arrivals GROUP BY due_on""",
}
CALLS_SERVICE = {"clean_calls": "radio_gateway", "arrivals": "tide_service"}      # services that a step asks before it starts
GONE = "DROP SCHEMA IF EXISTS fleet_ops, fleet_dwh CASCADE"


def day_start(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=timezone.utc)


MIDNIGHT, BEGAN = day_start(TODAY), day_start(TODAY - timedelta(days=90))

TABLES = f"""{GONE}; CREATE SCHEMA fleet_ops; CREATE SCHEMA fleet_dwh;
DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{JOB}') THEN CREATE ROLE {JOB} NOLOGIN; END IF; END $$;
CREATE TABLE fleet_ops.crossings (crossing text PRIMARY KEY, class text, pier text, harbour text, due_on date, planned_local timestamp, planned_left timestamptz);
CREATE TABLE fleet_ops.calls (call_no bigint, crossing text, harbour text, kind text, called_at timestamptz, received_at timestamptz, batch text);
CREATE TABLE fleet_ops.new_names (new_name text PRIMARY KEY, old_name text);
CREATE TABLE fleet_ops.settings (harbour text, name text, value text, valid_from timestamptz, PRIMARY KEY (harbour, name, valid_from));
CREATE TABLE fleet_ops.change_log (ref text PRIMARY KEY, layer text, target text, summary text, before_ref text, after_ref text, effective_at timestamptz);
CREATE TABLE fleet_ops.sql_versions (step text, version int, body text, deployed_at timestamptz, PRIMARY KEY (step, version));
CREATE TABLE fleet_ops.runs (run_no int, step text, version int, status text, started_at timestamptz, finished_at timestamptz, day date, message text);
CREATE TABLE fleet_ops.notes (note_no serial, at timestamptz, author text, body text);
CREATE TABLE fleet_ops.services (name text PRIMARY KEY, running boolean, daily_limit int);
CREATE TABLE fleet_dwh.published (run_no int, day date, in_time_pct numeric, crossings int, PRIMARY KEY (run_no, day));
"""

# mix() is a number from 0 to n-1 that is always the same for the same crossing and seed. Local time is 2 hours ahead of UTC.
FILL = f"""
CREATE FUNCTION pg_temp.mix(text, int) RETURNS int LANGUAGE sql IMMUTABLE AS 'SELECT ((hashtextextended($1, 0) % $2 + $2) % $2)::int';
INSERT INTO fleet_ops.crossings
SELECT 'F' || to_char(d, 'YYMMDD') || '-' || n, CASE WHEN n % 40 = 0 THEN 'medical' ELSE 'passenger' END,
       CASE WHEN pg_temp.mix('p{{seed}}' || d || n, 2) = 0 THEN 'North' ELSE 'South' END, 'H' || (n % 6 + 1), d,
       d + interval '10 hours' + pg_temp.mix('t' || n, 600) * interval '1 minute', (d + interval '6 hours' + pg_temp.mix('t' || n, 600) * interval '1 minute') AT TIME ZONE 'UTC'
FROM (SELECT date '{TODAY}' - g AS d FROM generate_series(0, {DAYS - 1}) g) days, generate_series(1, {A_DAY}) n;
WITH trip AS (
  SELECT c.*, planned_left + pg_temp.mix('l{{seed}}' || crossing, 10) * interval '1 minute' AS left_at,
         planned_local AT TIME ZONE 'UTC' - interval '2 hours' + (CASE WHEN harbour IN ('H3', 'H4') THEN 15 + pg_temp.mix('a{{seed}}' || crossing, 14) ELSE pg_temp.mix('a{{seed}}' || crossing, 35) - 40 END
           + CASE WHEN pg_temp.mix('w{{seed}}' || crossing, 100) >= 4 THEN 0 WHEN harbour IN ('H3', 'H4') THEN 31 WHEN harbour = 'H2' THEN 51 ELSE 101 END) * interval '1 minute' AS arrived_at
  FROM fleet_ops.crossings c)
INSERT INTO fleet_ops.calls SELECT row_number() OVER (ORDER BY due_on, crossing, k.place), crossing, harbour, k.kind, k.at, k.at + (5 + pg_temp.mix(crossing || k.kind, 20)) * interval '1 second',
       to_char(due_on, 'YYYYMMDD') || '-' || harbour
FROM trip CROSS JOIN LATERAL (VALUES (1, 'left', left_at), (2, 'near', arrived_at - interval '12 minutes'), (3, 'arrived', arrived_at)) k(place, kind, at);
INSERT INTO fleet_ops.settings SELECT h, 'allowed', CASE WHEN h IN ('H3', 'H4') THEN '45' WHEN h = 'H1' THEN '60' ELSE '20' END, timestamptz '{BEGAN}' FROM unnest(ARRAY{HARBOURS}) h WHERE h <> 'H2'
  UNION ALL SELECT h, 'hours_ahead', '2', timestamptz '{BEGAN}' FROM unnest(ARRAY['all'] || ARRAY{HARBOURS}) h;
INSERT INTO fleet_ops.settings VALUES ('H6', 'allowed', '21', '{MIDNIGHT - timedelta(days=14)}');       -- an old harmless change that nobody logged
INSERT INTO fleet_ops.services VALUES ('radio_gateway', true, 5000), ('tide_service', true, 5000);
ANALYZE fleet_ops.crossings; ANALYZE fleet_ops.calls;
"""


def connect() -> psycopg.Connection:
    return psycopg.connect(OWNER_URL, options="-c work_mem=64MB -c jit=off -c search_path=fleet_ops,fleet_dwh -c timezone=UTC", connect_timeout=5)


def build(conn, seed: int = 1) -> None:
    """Healthy data and the first version of every step. Nothing has run yet."""
    conn.execute(TABLES)
    conn.execute(FILL.format(seed=seed))
    for step, body in STEPS.items():
        deploy(conn, step, body, BEGAN)
    conn.execute(f"""GRANT USAGE ON SCHEMA fleet_ops TO {JOB}; GRANT USAGE, CREATE ON SCHEMA fleet_dwh TO {JOB}; GRANT SELECT ON ALL TABLES IN SCHEMA fleet_ops TO {JOB};
GRANT USAGE ON SCHEMA fleet_ops, fleet_dwh TO faultline_reader; GRANT SELECT ON ALL TABLES IN SCHEMA fleet_ops, fleet_dwh TO faultline_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE {JOB} IN SCHEMA fleet_dwh GRANT SELECT ON TABLES TO faultline_reader""")


def deploy(conn, step: str, body: str, at: datetime) -> int:
    version = conn.execute("SELECT coalesce(max(version), 0) + 1 FROM fleet_ops.sql_versions WHERE step = %s", (step,)).fetchone()[0]
    conn.execute("INSERT INTO fleet_ops.sql_versions VALUES (%s, %s, %s, %s)", (step, version, body, at))
    return version


def log(conn, ref: str, layer: str, target: str, summary: str, at: datetime, before=None, after=None) -> None:
    conn.execute("INSERT INTO fleet_ops.change_log VALUES (%s, %s, %s, %s, %s, %s, %s)", (ref, layer, target, summary, before, after, at))


def run(conn, day: date = TODAY) -> None:
    """The company's own pipeline: every step from its newest SQL, as an account with few rights. After a failure the old tables stay."""
    number = conn.execute("SELECT coalesce(max(run_no), 0) + 1 FROM fleet_ops.runs").fetchone()[0]
    newest = conn.execute("SELECT max(finished_at) + interval '1 minute' FROM fleet_ops.runs").fetchone()[0]
    at, failed = max(filter(None, (day_start(day) + timedelta(hours=RUN_HOUR), newest))), None
    at += timedelta(microseconds=time.time_ns() // 1000 % 10**6)        # as in real life, no two runs begin at exactly the same time
    for step in STEPS:
        version, body = conn.execute("SELECT version, body FROM fleet_ops.sql_versions WHERE step = %s ORDER BY version DESC LIMIT 1", (step,)).fetchone()
        status, message = ("skipped", f"Not run, because {failed} failed") if failed else ("success", None)
        if not failed:
            try:
                ask_service(conn, CALLS_SERVICE.get(step))
                with conn.transaction():
                    conn.execute(f"DROP TABLE IF EXISTS fleet_dwh.{step} CASCADE; SET LOCAL ROLE {JOB}")
                    conn.execute(f"CREATE TABLE fleet_dwh.{step} AS {body}")
                    conn.execute("RESET ROLE")
                    conn.execute(f"ANALYZE fleet_dwh.{step}")
            except (psycopg.Error, OSError) as error:
                failed, status = step, "failed"
                message = "ERROR: " + (error.diag.message_primary if isinstance(error, psycopg.Error) else str(error))
        conn.execute("INSERT INTO fleet_ops.runs VALUES (%s, %s, %s, %s, %s, %s, %s, %s)", (number, step, version, status, at, at + timedelta(seconds=20), day, message))
        at += timedelta(seconds=30)
    if not failed:
        conn.execute("INSERT INTO fleet_dwh.published SELECT %s, due_on, in_time_pct, crossings FROM fleet_dwh.daily WHERE due_on <= %s", (number, day))


def ask_service(conn, name: str | None) -> None:
    row = name and conn.execute("SELECT running, daily_limit FROM fleet_ops.services WHERE name = %s", (name,)).fetchone()
    if row and not row[0]:
        raise OSError(f"{name} is unavailable: connection refused")
    if row and row[1] < A_DAY:
        raise OSError(f"quota exceeded for {name}: {row[1]} calls a day are allowed and {A_DAY} are needed")


def run_yesterday(conn) -> None:
    """The tables as yesterday's run left them, without today."""
    if conn.execute("SELECT count(*) FROM fleet_ops.runs").fetchone()[0]:
        return
    run(conn, TODAY - timedelta(days=1))
    conn.execute("DELETE FROM fleet_dwh.clean_calls WHERE crossing IN (SELECT crossing FROM fleet_ops.crossings WHERE due_on = %s)", (TODAY,))
    for table in ("trips", "arrivals", "daily"):
        conn.execute(f"DELETE FROM fleet_dwh.{table} WHERE due_on = %s", (TODAY,))


# --- The connector, in the short way ---

# What the ships send may be wrong without anybody writing it down: a batch that came twice, or a kind of call that nobody knows.
# Read as JSON, so that a column with a new name gives nothing here instead of an error that hides every other change.
CALLS = "(SELECT j->>'batch' AS batch, j->>'kind' AS kind, j->>'crossing' AS crossing, (j->>'call_no')::bigint AS call_no, (j->>'received_at')::timestamptz AS received_at, (j->>'called_at')::timestamptz AS called_at FROM (SELECT to_jsonb(k) AS j FROM fleet_ops.calls k) rows_as_json) sent"
COPIES = "SELECT call_no, batch, received_at, row_number() OVER (PARTITION BY crossing, kind ORDER BY received_at, call_no) AS copy FROM fleet_ops.calls"
KINDS = "('left', 'near', 'arrived')"
EVERY_CHANGE = f"""
SELECT ref, layer, target, summary, before_ref, after_ref, effective_at, true AS logged, layer = 'network' AS rewrites, split_part(target, '.', 2) AS harbour, split_part(target, '.', 3) AS name FROM fleet_ops.change_log
UNION ALL
SELECT 'unlogged ' || step || ' v' || version, 'code', step, 'Version ' || version || ' was deployed but is not in the change log', 'v' || version - 1, 'v' || version, deployed_at, false, false, NULL, NULL
FROM fleet_ops.sql_versions v WHERE version > 1 AND NOT EXISTS (SELECT 1 FROM fleet_ops.change_log c WHERE c.layer = 'code' AND c.target = v.step AND c.after_ref = 'v' || v.version)
UNION ALL
SELECT 'unlogged settings.' || harbour || '.' || name, 'config', 'settings.' || harbour || '.' || name, name || ' of ' || harbour || ' was changed but is not in the change log', before, value, valid_from, false, false, harbour, name
FROM (SELECT *, lag(value) OVER (PARTITION BY harbour, name ORDER BY valid_from) AS before FROM fleet_ops.settings) h WHERE valid_from > '{BEGAN}'
  AND NOT EXISTS (SELECT 1 FROM fleet_ops.change_log c WHERE c.layer = 'config' AND c.target = 'settings.' || h.harbour || '.' || h.name AND c.after_ref = h.value)
UNION ALL
SELECT 'batch ' || batch, 'source', 'fleet_ops.calls', count(*) || ' calls of batch ' || batch || ' had already arrived earlier', NULL, batch, min(received_at), false, true, NULL, NULL FROM (SELECT batch, received_at, row_number() OVER (PARTITION BY crossing, kind ORDER BY received_at, call_no) AS copy FROM {CALLS} WHERE kind IS NOT NULL) c WHERE copy > 1 AND received_at IS NOT NULL GROUP BY batch
UNION ALL
SELECT 'calls.kind = ' || kind, 'source', 'fleet_ops.calls', count(*) || ' calls have the unknown kind ' || kind, NULL, kind, min(called_at), false, true, NULL, 'kind' FROM {CALLS} WHERE kind NOT IN {KINDS} GROUP BY kind"""


class PutHarboursBack:
    """The crossing still says where the ship was going."""
    layer = "network"

    def make(self, company, change):
        return Undo(f"Use {change['before_ref']} again instead of {change['after_ref']}", "fleet_ops.calls",
                    "UPDATE fleet_ops.calls k SET harbour = c.harbour FROM fleet_ops.crossings c WHERE c.crossing = k.crossing AND k.harbour = %s", params=(change["after_ref"],))


class RepairCalls:
    """Leave out what came twice, or read an unknown kind as the one kind that these crossings lack. If that is not clear, it is not guessed."""
    layer = "source"

    def make(self, company, change):
        if change["ref"].startswith("batch "):
            return Undo(f"Leave out the second copy of batch {change['after_ref']}", "fleet_ops.calls", f"DELETE FROM fleet_ops.calls WHERE call_no IN (SELECT call_no FROM ({COPIES}) c WHERE copy > 1 AND batch = %s)", params=(change["after_ref"],))
        if change["name"] != "kind":
            return None
        lacking = company.conn.execute(f"""WITH odd AS (SELECT DISTINCT crossing FROM fleet_ops.calls WHERE kind = %s)
SELECT k, count(*) = (SELECT count(*) FROM odd) FROM odd, unnest(ARRAY{KINDS.replace('(', '[').replace(')', ']')}) k WHERE NOT EXISTS (SELECT 1 FROM fleet_ops.calls c WHERE c.crossing = odd.crossing AND c.kind = k) GROUP BY k""", (change["after_ref"],)).fetchall()
        if len(lacking) != 1 or not lacking[0][1]:
            return None
        return Undo(f"Read {change['after_ref']} as {lacking[0][0]}", "fleet_ops.calls", "UPDATE fleet_ops.calls SET kind = %s WHERE kind = %s", params=(lacking[0][0], change["after_ref"]))


LATE = "FROM fleet_dwh.arrivals a JOIN fleet_dwh.trips t USING (crossing) JOIN fleet_ops.crossings c USING (crossing) WHERE a.due_on = %s AND NOT a.in_time"


class Fleet(SqlCompany):
    name, title, schemas, default_url = "fleet", "Example Ferries", ["fleet_ops", "fleet_dwh"], READER_URL
    run_every, time_now_sql = timedelta(days=1), "SELECT greatest((SELECT max(finished_at) FROM fleet_ops.runs), (SELECT max(effective_at) FROM fleet_ops.change_log))"
    number = TheNumber("in_time_pct", "Arrivals in time", step="daily", sql="SELECT due_on AS day, in_time_pct AS value FROM fleet_dwh.daily")
    records = Records("crossings", good="in time", bad="late", groups=["harbour", "pier"], priority="class", important="medical", step="arrivals", sql="""
SELECT c.due_on AS day, c.crossing AS record, CASE WHEN a.crossing IS NULL THEN 'missing' WHEN a.in_time THEN 'good' ELSE 'bad' END AS result,
       c.planned_left AS happened_at, c.class, coalesce(a.harbour, c.harbour) AS harbour, c.pier
FROM fleet_ops.crossings c LEFT JOIN fleet_dwh.arrivals a ON a.crossing = c.crossing""")
    steps = Steps("SELECT step, version, body AS sql FROM fleet_ops.sql_versions")
    runs = Runs(f"SELECT run_no AS run, step, version, status, started_at, finished_at, day, message, '{JOB}' AS account FROM fleet_ops.runs")
    changes = Changes(EVERY_CHANGE)
    undo = [Setting("fleet_ops.settings", "value", {"harbour": "harbour", "name": "name"}, since="valid_from"), ChangedColumn(), PutHarboursBack(), RepairCalls()]
    notes = Notes("SELECT 'NOTE-' || note_no AS ref, at, author, body AS text FROM fleet_ops.notes")
    published = Published("SELECT day, run_no AS run, in_time_pct AS value FROM fleet_dwh.published")
    copies = {"fleet_ops.crossings": Copy(private=["crossing"], day="due_on"), "fleet_ops.new_names": Copy(), "fleet_ops.settings": Copy(),
              "fleet_ops.calls": Copy(private=["crossing"], where="crossing IN (SELECT crossing FROM fleet_ops.crossings WHERE due_on = ANY(%s))")}
    checks = [StepCheck("clean_calls", "average seconds from a call to the server", "SELECT c.due_on AS day, avg(extract(epoch FROM k.received_at - k.called_at)) AS number FROM fleet_dwh.clean_calls k JOIN fleet_ops.crossings c USING (crossing) GROUP BY 1", 60, 5),
              StepCheck("clean_calls", "average minutes from leaving on plan to the call", "SELECT c.due_on AS day, avg(extract(epoch FROM k.called_at - c.planned_left)) / 60 AS number FROM fleet_dwh.clean_calls k JOIN fleet_ops.crossings c USING (crossing) GROUP BY 1", 5, 1),
              StepCheck("trips", "trips for 100 crossings", "SELECT c.due_on AS day, 100.0 * count(t.crossing) / count(*) AS number FROM fleet_ops.crossings c LEFT JOIN fleet_dwh.trips t USING (crossing) GROUP BY 1"),
              StepCheck("trips", "average minutes from the plan to the arrival, local time", "SELECT t.due_on AS day, avg(extract(epoch FROM t.arrived_local - c.planned_local)) / 60 AS number FROM fleet_dwh.trips t JOIN fleet_ops.crossings c USING (crossing) GROUP BY 1", 5, 1),
              StepCheck("arrivals", "% of trips in time", "SELECT due_on AS day, 100.0 * avg(in_time::int) AS number FROM fleet_dwh.arrivals GROUP BY 1")]
    questions = [Question("future call", f"SELECT count(*) AS bad, count(*) FILTER (WHERE t.arrived_at > t.arrived_received + interval '5 minutes') AS explained {LATE}", "{explained} of {bad} late crossings called their arrival after the server had received it", "bad source data", real=False),
                 Question("call order", f"SELECT count(*) AS bad, count(*) FILTER (WHERE t.arrived_at < t.near_at) AS explained {LATE}", "{explained} of {bad} late crossings arrived before they were near", "bad source data", real=False),
                 Question("departure", f"SELECT count(*) AS bad, count(*) FILTER (WHERE t.left_at > c.planned_left + interval '30 minutes') AS explained {LATE}", "{explained} of {bad} late crossings also left later than planned", "real delay", real=True)]
    does_not_touch = ["crew app", "ticket office", "backup job", "timetable screen"]
    titles = {"clean_calls": "Calls, cleaned", "trips": "Each trip", "arrivals": "In time or late", "daily": "The daily number", "harbour": "Harbour", "pier": "Pier"}
    history = ["fleet_dwh.published"]
