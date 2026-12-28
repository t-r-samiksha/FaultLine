"""Read Demo Courier. Everything FAULTLINE knows about this company is in this file."""
import os
import re
from datetime import date, datetime, timedelta
from typing import Iterator

from psycopg import sql

from faultline.connectors.base import Check, DomainCheck, Fact, NotAvailable, Number, SettingFix, Undo
from faultline.connectors.postgres import PostgresConnector, describe_error, in_utc

COURIER_URL = os.getenv("COURIER_DB_URL", "postgresql://faultline_reader:reader@127.0.0.1:5436/courier")

PRIORITY, PRIORITY_LIMIT = "chilled", 10
# Tables that must never be copied unless the parcel numbers can be replaced.
HOLDS_PARCEL_NUMBERS = {"bookings", "van_taps"}
# Its words for a release, and ours.
LAYERS = {"sql": "code", "rule": "config", "access": "permission", "servers": "infra"}
STATES = {"ok": "success", "error": "failed", "not run": "skipped"}

FIRST_VISIT_VALUE = "SELECT visit_on AS day, first_visit_pct AS value FROM first_visit_daily"
COUNTED_VALUE = """SELECT d.visit_on AS day, 100.0 * d.parcels / b.due AS value
FROM first_visit_daily d JOIN (SELECT visit_on, count(*) AS due FROM bookings GROUP BY 1) b ON b.visit_on = d.visit_on"""

# metric -> its value by day, its value in the published record, and which parcels are bad
METRICS = {
    "first_visit_pct": (FIRST_VISIT_VALUE, "SELECT run_no, day, first_visit_pct AS value FROM published_results",
                        "NOT v.first_time"),
    "parcels_counted_pct": (COUNTED_VALUE, """SELECT p.run_no, p.day, 100.0 * p.parcels_counted / b.due AS value
FROM published_results p JOIN (SELECT visit_on, count(*) AS due FROM bookings GROUP BY 1) b ON b.visit_on = p.day""",
                            "v.parcel_ref IS NULL"),
}
LAST_STEP = "first_visit_daily"

# A day is due once its parcels are booked and the day has begun. After a failed run its number is left over, so it does not count.
HISTORY = """
WITH clock AS (SELECT (max(began) AT TIME ZONE 'UTC')::date AS today FROM run_log),
due AS (SELECT max(visit_on) AS day FROM bookings, clock WHERE visit_on <= today),
last_run AS (SELECT state FROM run_log WHERE step = 'first_visit_daily' ORDER BY run_no DESC LIMIT 1),
numbers AS ({numbers}),
all_days AS (SELECT coalesce(n.day, d.day) AS day,
                    CASE WHEN d.day IS NULL OR (SELECT state FROM last_run) = 'ok' THEN n.value END AS value
             FROM numbers n FULL JOIN due d ON d.day = n.day)
SELECT day, value FROM all_days WHERE day > (SELECT max(day) FROM all_days) - %s ORDER BY 1"""

PUBLISHED = """
WITH published AS ({published}), numbers AS ({numbers}),
first AS (SELECT DISTINCT ON (day) day, value, count(*) OVER (PARTITION BY day) AS runs FROM published ORDER BY day, run_no)
SELECT f.day, f.value AS first, n.value AS now, f.runs FROM first f LEFT JOIN numbers n ON n.day = f.day
WHERE f.day > (SELECT max(day) FROM first) - %s ORDER BY 1"""

# How each step did on some days: rows for each 100 booked parcels. {rows} joins the step to its bookings.
SIZE = "SELECT b.visit_on AS day, 100.0 * count(x.parcel_ref) / count(DISTINCT b.parcel_ref) AS number {rows} GROUP BY 1 ORDER BY 1"
SHARE = """SELECT b.visit_on AS day, x.outcome AS value, 100.0 * count(*) / sum(count(*)) OVER (PARTITION BY b.visit_on) AS number
{rows} AND x.outcome IS NOT NULL GROUP BY 1, 2 ORDER BY 1, 2"""
# A second visit the next day belongs to the same parcel, so only taps of the day itself are measured.
ROWS = {"clean_taps": "FROM bookings b LEFT JOIN clean_taps x ON x.parcel_ref = b.parcel_ref "
                      "AND (x.tapped_at AT TIME ZONE 'UTC')::date = b.visit_on WHERE b.visit_on = ANY(%s)",
        "first_visits": "FROM bookings b LEFT JOIN first_visits x ON x.parcel_ref = b.parcel_ref WHERE b.visit_on = ANY(%s)",
        "visit_results": "FROM bookings b LEFT JOIN visit_results x ON x.parcel_ref = b.parcel_ref WHERE b.visit_on = ANY(%s)"}
FIRST_TIME = "SELECT visit_on AS day, 100.0 * avg(first_time::int) AS number FROM visit_results WHERE visit_on = ANY(%s) GROUP BY 1 ORDER BY 1"
MAIN_NUMBER = "SELECT visit_on AS day, first_visit_pct AS number FROM first_visit_daily WHERE visit_on = ANY(%s) ORDER BY 1"
FIRST_NUMBERS = """SELECT DISTINCT ON (day) day, first_visit_pct AS number FROM published_results
WHERE day = ANY(%s) ORDER BY day, run_no"""

FIELDS = {"depot": "d.town", "outcome": "v.outcome", "tier": "b.tier", "van": "f.van_no::text"}
PARCELS = """FROM bookings b JOIN depots d ON d.depot_id = b.depot_id
LEFT JOIN visit_results v ON v.parcel_ref = b.parcel_ref LEFT JOIN first_visits f ON f.parcel_ref = b.parcel_ref"""

RELEASES = """
SELECT r.release_no AS ref, r.kind, r.touches, r.note AS summary, r.was AS before_ref, r.became AS after_ref,
       r.went_live AS effective_at FROM releases r WHERE r.went_live >= %s AND r.went_live < %s"""
NEW_RULES = """
SELECT * FROM (SELECT rule, value, starts_at, lag(value) OVER (PARTITION BY rule ORDER BY starts_at) AS before
               FROM rule_history) h
WHERE before IS NOT NULL AND value <> before AND starts_at >= %s AND starts_at < %s ORDER BY starts_at, rule"""
# Every build with its place in the order, and whether the newest run was late enough to use it.
BUILDS = """
SELECT s.step, s.build, s.live_from, lag(s.build) OVER w AS before, row_number() OVER w AS number,
       s.live_from <= (SELECT u.live_from FROM sql_library u JOIN run_log r ON r.step = u.step AND r.build = u.build
                       WHERE u.step = s.step ORDER BY r.run_no DESC, u.live_from DESC LIMIT 1) AS ran
FROM sql_library s WINDOW w AS (PARTITION BY s.step ORDER BY s.live_from) ORDER BY s.live_from, s.step"""

RESULTS = """
SELECT b.parcel_ref AS record, b.tier AS priority,
       CASE WHEN v.parcel_ref IS NULL THEN 'missing' WHEN v.first_time THEN 'good' WHEN NOT v.first_time THEN 'bad'
            ELSE 'unknown' END AS result
FROM bookings b LEFT JOIN visit_results v ON v.parcel_ref = b.parcel_ref WHERE b.visit_on = %s"""


class DemoCourierConnector(PostgresConnector):
    name, schema, default_url, raw_table = "demo_courier", "courier", COURIER_URL, "bookings"
    title = "Demo Courier"
    role, kind, tested = "A second company, only for tests", "PostgreSQL", "A real PostgreSQL 16 server in Docker"
    can_prove = "PROVEN for changes of SQL and business rules"
    newest_run_sql = "SELECT DISTINCT ON (step) step, run_no, build, state AS status, began, ended, xmin::text FROM run_log ORDER BY step, run_no DESC"
    ended = set(STATES)
    run_every, run_grace = timedelta(days=1), timedelta(hours=2)
    time_now_sql = "SELECT greatest((SELECT max(ended) FROM run_log), (SELECT max(went_live) FROM releases))"      # its date stands still
    priority_limit = PRIORITY_LIMIT
    record_words = {"records": "parcels", "good": "delivered first time", "bad": "not delivered first time"}
    main_metric, metrics = "first_visit_pct", list(METRICS)
    numbers = {name: Number("percent", bad_when="lower") for name in METRICS}
    plain_names = {"first_visit_pct": "Delivered at the first visit", "parcels_counted_pct": "Parcels counted", "first_visit_daily": "The daily number"}
    history_tables = ["published_results"]

    # Numbers

    def watched_metrics(self, metric: str) -> list[str]:
        return [metric] + [name for name in METRICS if name != metric]

    def metric_step(self, metric: str) -> str:
        return LAST_STEP

    def metric_sql(self, metric: str) -> str:
        return METRICS[metric][0]

    def metric_history(self, metric: str, days: int) -> Fact:
        return self._ask(HISTORY.format(numbers=METRICS[metric][0]), (days,))

    def published_history(self, metric: str, days: int) -> Fact:
        value, published, _ = METRICS[metric]
        return self._ask(PUBLISHED.format(published=published, numbers=value), (days,))

    # Steps

    def lineage(self, all_versions: bool = False) -> Fact:
        newest = "" if all_versions else "DISTINCT ON (step) "
        return self._lineage(f"SELECT {newest}step, body FROM sql_library ORDER BY step, live_from DESC")

    def components(self) -> Fact:
        return self._ask("SELECT system AS name, writes_to AS can_alter FROM systems ORDER BY 1")

    def step_checks(self, step: str, days: list[date]) -> list[tuple[Fact, list[Check]]]:
        """Past days are measured in the rebuilt tables, because this platform publishes only the main number."""
        if step in ROWS:
            checks = [self._one(SIZE.format(rows=ROWS[step]), days, "rows per 100 booked parcels", 2, 0.5),
                      self._each(SHARE.format(rows=ROWS[step]), days)]
            return checks + ([self._one(FIRST_TIME, days, "% delivered on the first visit", 2, 0.5, True)] if step == "visit_results" else [])
        if step == LAST_STEP:
            return [self._one(MAIN_NUMBER, days, "% delivered on the first visit", 2, 0.5, True)]
        return []

    def _one(self, query: str, days: list[date], name: str, min_change: float, floor: float, published: bool = False):
        """One number for each day. Where the published record has the same number, past days use that."""
        fact = self._ask(query, (days,))
        values = {row["day"]: row["number"] for row in fact.result if row["number"] is not None}
        if published:
            first = self._ask(FIRST_NUMBERS, ([day for day in days if day != max(days)],))
            values |= {row["day"]: row["number"] for row in first.result}
            fact.request += f"\n-- and, for past days, as first published:\n{first.request}"
            fact.result = [{"day": day, "number": number} for day, number in sorted(values.items())]
        return fact, [Check(name, {date.fromisoformat(day): value for day, value in values.items()}, min_change, floor)]

    def _each(self, query: str, days: list[date]) -> tuple[Fact, list[Check]]:
        """One check for each result a driver can tap. A result that is absent on a day counts as 0."""
        fact, checks = self._ask(query, (days,)), []
        for value in sorted({row["value"] for row in fact.result}):
            shares = dict.fromkeys((date.fromisoformat(row["day"]) for row in fact.result), 0.0)
            shares |= {date.fromisoformat(row["day"]): row["number"] for row in fact.result if row["value"] == value}
            checks.append(Check(f"% with result {value}", shares, 3, 1))
        return fact, checks

    # Parcels

    def affected_groups(self, metric: str, days: list[date]) -> Fact:
        bad, fields = METRICS[metric][2], ", ".join(f"('{name}', {place})" for name, place in FIELDS.items())
        return self._ask(f"""SELECT b.visit_on AS day, g.field, g.value, count(*) AS records, count(*) FILTER (WHERE {bad}) AS bad,
       count(*) FILTER (WHERE {bad} AND b.tier = '{PRIORITY}') AS priority_bad
{PARCELS} CROSS JOIN LATERAL (VALUES {fields}) AS g(field, value)
WHERE b.visit_on = ANY(%s) AND g.value IS NOT NULL GROUP BY 1, 2, 3 ORDER BY 1, 2, 3""", (days,))

    def _bad(self, metric: str, field: str | None) -> str:
        return f"({METRICS[metric][2]}" + (f" AND {FIELDS[field]} = %s)" if field else ")")

    def priority_bad(self, metrics: list[str], day: date, field: str | None, value: str | None) -> Fact:
        bad = " OR ".join([self._bad(metrics[0], field)] + [self._bad(name, None) for name in metrics[1:]])
        return self._ask(f"SELECT count(DISTINCT b.parcel_ref) AS priority_bad\n{PARCELS}\nWHERE b.visit_on = %s AND b.tier = %s AND ({bad})",
                         (day, PRIORITY) + ((value,) if field else ()))

    def first_bad_at(self, metric: str, day: date, field: str | None, value: str | None) -> Fact:
        return self._ask(f"SELECT min(t.tapped_at) AS first_bad_at\n{PARCELS}\nJOIN van_taps t ON t.parcel_ref = b.parcel_ref\n"
                         f"WHERE b.visit_on = %s AND {self._bad(metric, field)}", (day,) + ((value,) if field else ()))

    def records_due(self, day: date) -> Fact:
        return self._ask("SELECT tier AS priority, count(*) AS records FROM bookings WHERE visit_on = %s GROUP BY 1 ORDER BY 1", (day,))

    def record_results_sql(self) -> str:
        return RESULTS

    def domain_checks(self, metric: str, days: list[date], field: str | None, value: str | None) -> tuple[Fact | None, list[DomainCheck]]:
        return None, []         # we know no question that only this company's records could answer

    # Changes

    def changes(self, since: datetime, until: datetime) -> Fact:
        """The releases, and every new rule value or SQL build that no release mentions."""
        fact, rules, builds = self._ask(RELEASES, (since, until)), self._ask(NEW_RULES, (since, until)), self._ask(BUILDS)
        rows = [row | {"layer": LAYERS.get(row["kind"], "infra"), "target": row["touches"], "logged": True, "ran": None} for row in fact.result]
        for new in rules.result:
            entry = self._entry(rows, "config", new["rule"], new["value"], new["starts_at"], f"unlogged rule {new['rule']}")
            entry |= {"target": f"rule_history.{new['rule']}", "before_ref": new["before"], "rule": [new["rule"], new["starts_at"]]}
        for new in builds.result:
            if new["before"] and since <= datetime.fromisoformat(new["live_from"]) < until:
                entry = self._entry(rows, "code", new["step"], new["build"], new["live_from"], f"unlogged {new['step']} {new['build']}")
                entry |= {"before_ref": new["before"], "ran": new["ran"], "build_number": new["number"]}
        for row in rows:
            row.pop("kind", None), row.pop("touches", None)
        fact.result = sorted(rows, key=lambda row: (datetime.fromisoformat(row["effective_at"]), row["ref"]))
        fact.request += f"\n-- and:\n{rules.request}\n-- and:\n{builds.request}"
        return fact

    @staticmethod
    def _entry(rows: list[dict], layer: str, touches: str, became: str, at: str, ref: str) -> dict:
        """The release about this change, or a new row when nobody wrote one."""
        for row in rows:
            close = abs(datetime.fromisoformat(row["effective_at"]) - datetime.fromisoformat(at)) <= timedelta(hours=1)
            if (row["layer"], row["target"], row["after_ref"]) == (layer, touches, became) and close:
                return row
        rows.append({"ref": ref, "layer": layer, "target": touches, "summary": f"{touches} was changed, but no release mentions it",
                     "before_ref": None, "after_ref": became, "effective_at": at, "logged": False, "ran": None})
        return rows[-1]

    def kept_versions(self) -> Fact:
        code = self._ask("SELECT 'code' AS kind, count(DISTINCT step) AS things, count(*) AS versions FROM sql_library")
        rules = self._ask("SELECT 'config' AS kind, count(DISTINCT rule) AS things, count(*) AS versions FROM rule_history")
        return Fact(code.source, f"{code.request}\n-- and:\n{rules.request}", code.result + rules.result)

    def undo(self, change: dict, days: list[date]) -> tuple[Undo | None, str, Fact | None]:
        """Only SQL and rules. The platform keeps the old version of nothing else."""
        before, after = change["before_ref"], change["after_ref"]
        if change.get("rule"):
            rule, starts_at = change["rule"]
            return Undo(f"Use {before} instead of {after} for {rule}", "rule_history",
                        "UPDATE rule_history SET value = %s WHERE rule = %s AND starts_at = %s", params=(before, rule, starts_at),
                        setting=SettingFix(f"settings/rules/{rule}", after, before, in_utc(starts_at))), "", None
        if change["layer"] != "code":
            return None, "This kind of change cannot be undone in the sandbox", None
        step, code = change["target"], dict(self.conn.execute(
            "SELECT build, body FROM sql_library WHERE step = %s AND build IN (%s, %s)", (change["target"], before, after)).fetchall())
        if before not in code or not change.get("build_number"):
            return None, f"The earlier build {before} of {step} is no longer stored", None
        for build, body in sorted(code.items()):
            if self.uses_current_time(body):
                return None, f"Not reliably replayable: build {build} of {step} uses the current time", None
        return Undo(f"Run build {before} of {step} instead of {after}", step, code[before], change["build_number"]), "", None

    def setting_now(self, file: str) -> str | None:
        row = self.conn.execute("SELECT value FROM rule_history WHERE rule = %s ORDER BY starts_at DESC LIMIT 1", (file.rpartition("/")[2],)).fetchone()
        return row and row[0]

    def code_that_ran(self) -> dict[str, str]:
        return dict(self.conn.execute("""SELECT DISTINCT ON (s.step) s.step, s.body FROM sql_library s
LEFT JOIN run_log r ON r.step = s.step AND r.build = s.build
ORDER BY s.step, r.run_no DESC NULLS LAST, s.live_from DESC""").fetchall())

    def job_runs(self, since: datetime, until: datetime) -> Fact:
        fact = self._ask("SELECT step AS job, state, began AS started_at, ended AS finished_at, message FROM run_log "
                         "WHERE began >= %s AND began < %s ORDER BY run_no, began", (since, until))
        for row in fact.result:
            row["status"], message = STATES.get(row.pop("state"), "failed"), row.pop("message") or ""
            account = re.match(r"\[(\w+)\]\s*(.*)", message)
            row["error"] = describe_error(f"ERROR: {account[2] if account else message}", account and account[1]) if row["status"] == "failed" else None
        return fact

    # The sandbox

    def copy_table(self, table: str, days: list[date]) -> tuple[list[tuple[str, str]], Iterator[bytes]]:
        """The parcels of these days, with invented parcel numbers. The same parcel gets the same one in every table."""
        columns = self._columns(table)
        numbered = "parcel_ref" in dict(columns)
        if table in HOLDS_PARCEL_NUMBERS and not numbered:
            raise NotAvailable(f"The parcel numbers of {table} cannot be found, so its rows are not safe to copy")
        chosen = sql.SQL(", ").join(sql.SQL("'P' || md5({} || parcel_ref)").format(self._salt) if name == "parcel_ref"
                                    else sql.Identifier(name) for name, _ in columns)
        query = sql.SQL("SELECT {} FROM {}").format(chosen, sql.Identifier(table))
        if numbered:
            query += sql.SQL(" WHERE parcel_ref IN (SELECT parcel_ref FROM bookings WHERE visit_on = ANY({}))").format(days)

        def rows() -> Iterator[bytes]:
            with self.conn.cursor().copy(sql.SQL("COPY ({}) TO STDOUT").format(query)) as copy:
                yield from (bytes(block) for block in copy)
        return columns, rows()
