"""An invented ferry company whose tables are in several schemas. Its SQL names them, and ferry_ops and ferry_build both have a table `crossings`.

Its number is the share of crossings that arrived in time. Steps: ferry_ops.crossings > ferry_build.crossings > punctual > daily."""
from datetime import date, datetime, timedelta

from psycopg import sql

from demo_connectors.mini_fedex import READER_URL
from faultline.connectors.base import Check, Fact, NotAvailable, SettingFix, Undo
from faultline.connectors.postgres import PostgresConnector, describe_error

TODAY = date(2030, 3, 11)
CLEAN = """-- one row for each crossing. Not from ferry_build.daily
SELECT c.crossing, c.line, c.rank, c.sailed_on, c.minutes_late, 'from ferry_ops.crossings' AS origin
FROM ferry_ops.crossings c
"""
PUNCTUAL = """SELECT c.crossing, c.sailed_on, c.minutes_late * 60 <= a.amount * CASE a.unit WHEN 'min' THEN 60 ELSE 1 END AS in_time
FROM ferry_build.crossings AS c, "ferry_ops"."allowed" a
WHERE a.line = c.line AND a.valid_from = (SELECT max(b.valid_from) FROM ferry_ops.allowed b WHERE b.line = c.line AND b.valid_from <= c.sailed_on)
"""
NO_UNIT = PUNCTUAL.replace("a.amount * CASE a.unit WHEN 'min' THEN 60 ELSE 1 END", "a.amount")
DAILY = """SELECT p.sailed_on, count(*) AS crossings, round(100.0 * avg(p.in_time::int), 1) AS in_time_pct FROM ferry_build.punctual p GROUP BY 1
"""
STEPS = {"ferry_build.crossings": CLEAN, "punctual": PUNCTUAL, "daily": DAILY}
SCHEMAS = ["ferry_ops", "ferry_build", "ferry_control"]
READER = f"""GRANT USAGE ON SCHEMA {', '.join(SCHEMAS)} TO faultline_reader; GRANT SELECT ON ALL TABLES IN SCHEMA {', '.join(SCHEMAS)} TO faultline_reader"""
GONE = f"DROP SCHEMA IF EXISTS {', '.join(SCHEMAS)} CASCADE"

# Ten weeks of 200 crossings a day. Ten of each day's are 25 minutes late, the others up to 7. Allowed are 600 seconds, which is 10 minutes.
TABLES = f"""{GONE}; CREATE SCHEMA ferry_ops; CREATE SCHEMA ferry_build; CREATE SCHEMA ferry_control;
CREATE TABLE ferry_ops.crossings AS SELECT 'F' || d || '-' || n AS crossing, CASE WHEN n % 2 = 0 THEN 'north' ELSE 'south' END AS line,
  CASE WHEN n % 20 = 0 THEN 'medical' ELSE 'normal' END AS rank, date '2030-01-01' + d AS sailed_on,
  (date '2030-01-01' + d) + interval '6 hours' + n * interval '1 minute' AS sailed_at, CASE WHEN n <= 10 THEN 25 ELSE n % 8 END AS minutes_late
  FROM generate_series(0, 69) d, generate_series(1, 200) n;
CREATE TABLE ferry_ops.allowed (line text, amount int, unit text, valid_from date);
INSERT INTO ferry_ops.allowed VALUES ('north', 600, 's', '2020-01-01'), ('south', 600, 's', '2020-01-01');
CREATE TABLE ferry_control.versions (step text, version int, body text);
CREATE TABLE ferry_control.runs (run_no int, step text, version int, status text, started_at timestamptz, finished_at timestamptz, message text);
CREATE TABLE ferry_control.log (ref text, layer text, target text, summary text, before_ref text, after_ref text, live_from timestamptz);
"""


def build(conn) -> None:
    conn.execute(TABLES)
    for step, body in STEPS.items():
        deploy(conn, step, body)
    run(conn)


def deploy(conn, step: str, body: str, ref: str | None = None) -> None:
    version = conn.execute("SELECT count(*) + 1 FROM ferry_control.versions WHERE step = %s", (step,)).fetchone()[0]
    conn.execute("INSERT INTO ferry_control.versions VALUES (%s, %s, %s)", (step, version, body))
    if ref:
        conn.execute("INSERT INTO ferry_control.log VALUES (%s, 'code', %s, 'Simplify the SQL', %s, %s, '2030-03-11 05:00Z')", (ref, step, str(version - 1), str(version)))


def write_in_minutes(conn) -> None:
    """The same limit in another unit."""
    conn.execute("INSERT INTO ferry_ops.allowed VALUES ('north', 10, 'min', '2030-03-11')")
    conn.execute("INSERT INTO ferry_control.log VALUES ('F-1', 'config', 'ferry_ops.allowed.north', 'Write the limit in minutes', '600 s', '10 min', '2030-03-11 04:00Z')")


def run(conn) -> None:
    """The company's own pipeline. Its SQL runs exactly as it is written."""
    number = conn.execute("SELECT coalesce(max(run_no), 0) + 1 FROM ferry_control.runs").fetchone()[0]
    for step in STEPS:
        version, body = conn.execute("SELECT version, body FROM ferry_control.versions WHERE step = %s ORDER BY version DESC LIMIT 1", (step,)).fetchone()
        table = step if "." in step else f"ferry_build.{step}"
        conn.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
        conn.execute(f"CREATE TABLE {table} AS {body}")
        conn.execute("INSERT INTO ferry_control.runs VALUES (%s, %s, %s, 'success', '2030-03-11 22:00Z', '2030-03-11 22:05Z', NULL)", (number, step, version))
    conn.execute(READER)


RECORDS = "FROM ferry_ops.crossings o LEFT JOIN ferry_build.punctual p ON p.crossing = o.crossing"


class Ferry(PostgresConnector):
    name, title, schema, raw_table, default_url = "ferry", "Ferry", SCHEMAS, "ferry_ops.crossings", READER_URL
    newest_run_sql = "SELECT DISTINCT ON (step) step, run_no, version, status, started_at FROM runs ORDER BY step, run_no DESC"
    ended = {"success", "failed", "skipped"}
    run_every, run_grace = None, timedelta(hours=1)
    record_words = {"records": "crossings", "good": "in time", "bad": "late"}
    priority_limit, main_metric, metrics = 10, "in_time_pct", ["in_time_pct"]

    def watched_metrics(self, metric):
        return [metric]

    def metric_step(self, metric):
        return "daily"

    def metric_sql(self, metric):
        return "SELECT sailed_on AS day, in_time_pct AS value FROM ferry_build.daily"

    def metric_history(self, metric, days):
        return self._ask(f"SELECT day, value FROM ({self.metric_sql(metric)}) n WHERE day > (SELECT max(sailed_on) FROM ferry_build.daily) - %s ORDER BY 1", (days,))

    def lineage(self, all_versions=False):
        return self._lineage(f"SELECT {'' if all_versions else 'DISTINCT ON (step) '}step, body FROM ferry_control.versions ORDER BY step, version DESC")

    def components(self):
        return Fact(self.title, "No list", [])

    def step_checks(self, step, days):
        if step != "punctual":
            return []
        fact = self._ask("SELECT sailed_on AS day, 100.0 * avg(in_time::int) AS share FROM ferry_build.punctual WHERE sailed_on = ANY(%s) GROUP BY 1", (days,))
        return [(fact, [Check("in time, %", {date.fromisoformat(r["day"]): r["share"] for r in fact.result}, 2, 0.5)])]

    def affected_groups(self, metric, days):
        return self._ask(f"""SELECT o.sailed_on AS day, 'line' AS field, o.line AS value, count(*) AS records, count(*) FILTER (WHERE NOT p.in_time) AS bad,
count(*) FILTER (WHERE NOT p.in_time AND o.rank = 'medical') AS priority_bad {RECORDS} WHERE o.sailed_on = ANY(%s) GROUP BY 1, 3 ORDER BY 1, 3""", (days,))

    def priority_bad(self, metrics, day, field, value):
        return self._ask(f"SELECT count(*) AS priority_bad {RECORDS} WHERE o.sailed_on = %s AND o.rank = 'medical' AND NOT p.in_time", (day,))

    def first_bad_at(self, metric, day, field, value):
        return self._ask(f"SELECT min(o.sailed_at) AS first_bad_at {RECORDS} WHERE o.sailed_on = %s AND NOT p.in_time", (day,))

    def records_due(self, day):
        return self._ask("SELECT rank AS priority, count(*) AS records FROM ferry_ops.crossings WHERE sailed_on = %s GROUP BY 1 ORDER BY 1", (day,))

    def record_results_sql(self):
        return f"""SELECT o.crossing AS record, o.rank AS priority, CASE WHEN p.in_time THEN 'good' WHEN p.crossing IS NULL THEN 'missing' ELSE 'bad' END AS result
{RECORDS} WHERE o.sailed_on = %s"""

    def domain_checks(self, metric, days, field, value):
        return None, []

    def changes(self, since: datetime, until: datetime):
        return self._ask("""SELECT ref, layer, target, summary, before_ref, after_ref, live_from AS effective_at, true AS logged,
CASE WHEN layer = 'code' THEN true END AS ran FROM ferry_control.log WHERE live_from >= %s AND live_from < %s ORDER BY live_from, ref""", (since, until))

    def kept_versions(self):
        return self._ask("""SELECT 'code' AS kind, count(DISTINCT step) AS things, count(*) AS versions FROM ferry_control.versions
UNION ALL SELECT 'config', count(DISTINCT line), count(*) FROM ferry_ops.allowed""")

    def undo(self, change, days):
        if change["layer"] == "code":
            body = self.conn.execute("SELECT body FROM ferry_control.versions WHERE step = %s AND version = %s", (change["target"], int(change["before_ref"]))).fetchone()[0]
            return Undo("Run the version before", change["target"], body, version=int(change["after_ref"])), "", None
        if change["layer"] == "config":
            amount, unit = change["before_ref"].split()
            line = change["target"].split(".")[-1]
            return Undo("Use the limit before", "ferry_ops.allowed", "UPDATE ferry_ops.allowed SET amount = %s, unit = %s WHERE line = %s AND valid_from = '2030-03-11'",
                        params=(int(amount), unit, line), setting=SettingFix(f"settings/allowed/{line}", change["after_ref"], change["before_ref"], "2030-03-11")), "", None
        return None, "This cannot be undone", None

    def setting_now(self, file):
        row = self.conn.execute("SELECT amount || ' ' || unit FROM ferry_ops.allowed WHERE line = %s ORDER BY valid_from DESC LIMIT 1", (file.rsplit("/", 1)[-1],)).fetchone()
        return row and row[0]

    def code_that_ran(self):
        return dict(self.conn.execute("""SELECT DISTINCT ON (v.step) v.step, v.body FROM ferry_control.versions v
JOIN ferry_control.runs r ON r.step = v.step AND r.version = v.version ORDER BY v.step, r.run_no DESC""").fetchall())

    def job_runs(self, since, until):
        fact = self._ask("SELECT step AS job, status, started_at, finished_at, message FROM ferry_control.runs WHERE started_at >= %s AND started_at < %s ORDER BY run_no", (since, until))
        for row in fact.result:
            message = row.pop("message")
            row["error"] = describe_error(message or "", None) if row["status"] == "failed" else None
        return fact

    def copy_table(self, table, days):
        if table not in ("ferry_ops.crossings", "allowed"):
            raise NotAvailable(f"We do not know which columns of {table} are private")
        columns = self._columns(table)
        chosen = sql.SQL(", ").join(sql.SQL("md5({} || crossing)").format(self._salt) if name == "crossing" else sql.Identifier(name) for name, _ in columns)
        query = sql.SQL("SELECT {} FROM {}").format(chosen, self._table(table))
        return columns, self._copy_rows(query + sql.SQL(" WHERE sailed_on = ANY({})").format(days) if table == "ferry_ops.crossings" else query)
