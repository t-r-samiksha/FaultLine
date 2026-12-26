"""Your company's connector for FAULTLINE. Everything that FAULTLINE knows about your platform is in this file.

It is written for an invented tiny shop, so it is a complete example. The shop's number is the share of orders that were shipped on the day they
were made, and its pipeline has two SQL steps: orders > order_results > daily. Change every query to your own tables. Each place marked CHANGE is
about the shop and not about FAULTLINE. The guide says what each function must
return: https://github.com/t-r-samiksha/FaultLine/blob/main/docs/INTEGRATION.md

The login must be one that can only read. It comes from PLATFORM_DB_URL in the file .env, never from this file.
FAULTLINE finds this class by the setting FAULTLINE_CONNECTOR=company_connector:Connector
"""
import os
from datetime import date, datetime, timedelta
from typing import Iterator

from psycopg import sql

from faultline.connectors.base import Check, DomainCheck, Fact, NotAvailable, Undo
from faultline.connectors.postgres import PostgresConnector, describe_error

NUMBER = "SELECT ordered_on AS day, same_day_pct AS value FROM daily"                               # CHANGE
RECORDS = "FROM orders o LEFT JOIN order_results r ON r.order_no = o.order_no"                      # CHANGE
BAD = "NOT r.same_day"                                                                              # CHANGE


class Connector(PostgresConnector):
    # CHANGE: a short name for saved reports, the database schema to read, and one source table. For several schemas write a list, in the order of
    # your pipeline's search_path: schema = ["ops", "pipeline"]. FAULTLINE tries one harmless write to the source table
    # at every start, which must be refused.
    name, schema, raw_table = "your_company", "shop", "orders"
    title = "Your company"      # shown on the pages
    default_url = os.getenv("PLATFORM_DB_URL", "")
    # CHANGE: one row for each step of the newest run. Anything that changes with a new run makes the watcher look again.
    newest_run_sql = "SELECT DISTINCT ON (step) step, run_no, version, status, started_at, finished_at FROM runs ORDER BY step, run_no DESC"
    ended = {"success", "failed", "skipped"}
    run_every, run_grace = timedelta(days=1), timedelta(hours=1)     # CHANGE: when no run has started for longer, the page says so
    record_words = {"records": "orders", "good": "shipped the same day", "bad": "shipped later"}     # CHANGE
    priority_limit = 10             # this many bad priority records make an incident the most severe
    main_metric, metrics = "same_day_pct", ["same_day_pct"]                                          # CHANGE
    history_tables: list[str] = []  # tables that only grow and keep earlier results

    # 1. The number, by day. Add published_history if you keep the numbers as they were first published.

    def watched_metrics(self, metric: str) -> list[str]:
        return [metric]             # better: also a number that falls when records disappear

    def metric_step(self, metric: str) -> str:
        return "daily"              # CHANGE: the step that makes it

    def metric_sql(self, metric: str) -> str:
        return NUMBER

    def metric_history(self, metric: str, days: int) -> Fact:
        # Every day that a finished run should have counted. One without a number is null, and not left out.
        return self._ask(f"""SELECT d.day, n.value FROM (SELECT DISTINCT ordered_on AS day FROM orders) d LEFT JOIN ({NUMBER}) n ON n.day = d.day
WHERE d.day > (SELECT max(ordered_on) FROM orders) - %s AND d.day <= (SELECT max(finished_at)::date FROM runs) ORDER BY 1""", (days,))

    # 2. The steps. _lineage reads the inputs of each step from its SQL.

    def lineage(self, all_versions: bool = False) -> Fact:
        newest = "" if all_versions else "DISTINCT ON (step) "
        return self._lineage(f"SELECT {newest}step, body FROM sql_versions ORDER BY step, version DESC")

    def components(self) -> Fact:
        # Everything else that could write to a table. What is not listed here is treated as able to change anything.
        return Fact(self.title, "The shop has no list of its other systems", [])

    def step_checks(self, step: str, days: list[date]) -> list[tuple[Fact, list[Check]]]:
        """One or more measurements of each step for each day. They show where the number goes wrong first."""
        if step != "order_results":
            return []
        fact = self._ask(f"SELECT o.ordered_on AS day, 100.0 * count(r.order_no) / count(*) AS number {RECORDS} WHERE o.ordered_on = ANY(%s) GROUP BY 1", (days,))
        return [(fact, [Check("results per 100 orders", {date.fromisoformat(r["day"]): r["number"] for r in fact.result}, min_change=2, floor=0.5)])]

    # 3. The records behind the number: which are bad, and what do they share?

    def affected_groups(self, metric: str, days: list[date]) -> Fact:
        return self._ask(f"""SELECT o.ordered_on AS day, g.field, g.value, count(*) AS records, count(*) FILTER (WHERE {BAD}) AS bad,
count(*) FILTER (WHERE {BAD} AND o.tier = 'priority') AS priority_bad
{RECORDS} CROSS JOIN LATERAL (VALUES ('tier', o.tier), ('warehouse', o.warehouse)) AS g(field, value)
WHERE o.ordered_on = ANY(%s) GROUP BY 1, 2, 3 ORDER BY 1, 2, 3""", (days,))

    def _group(self, field: str | None) -> str:
        return f" AND {({'tier': 'o.tier', 'warehouse': 'o.warehouse'})[field]} = %s" if field else ""

    def priority_bad(self, metrics: list[str], day: date, field: str | None, value: str | None) -> Fact:
        return self._ask(f"SELECT count(*) AS priority_bad {RECORDS} WHERE o.ordered_on = %s AND o.tier = 'priority' AND {BAD}{self._group(field)}",
                         (day, value) if field else (day,))

    def first_bad_at(self, metric: str, day: date, field: str | None, value: str | None) -> Fact:
        return self._ask(f"SELECT min(o.ordered_at) AS first_bad_at {RECORDS} WHERE o.ordered_on = %s AND {BAD}{self._group(field)}",
                         (day, value) if field else (day,))

    def records_due(self, day: date) -> Fact:
        return self._ask("SELECT tier AS priority, count(*) AS records FROM orders WHERE ordered_on = %s GROUP BY 1 ORDER BY 1", (day,))

    def record_results_sql(self) -> str:
        return f"""SELECT o.order_no AS record, o.tier AS priority, CASE WHEN r.order_no IS NULL THEN 'missing' WHEN {BAD} THEN 'bad' ELSE 'good' END AS result
{RECORDS} WHERE o.ordered_on = %s"""

    def domain_checks(self, metric: str, days: list[date], field: str | None, value: str | None) -> tuple[Fact | None, list[DomainCheck]]:
        return None, []             # questions that only you can ask, such as "was there really a delay?"

    # 4. The changes, and how to undo them. Never guess: if the earlier version is gone, say so.

    def changes(self, since: datetime, until: datetime) -> Fact:
        return self._ask("""SELECT c.ref, c.layer, c.target, c.summary, c.before_ref, c.after_ref, c.went_live AS effective_at, true AS logged,
CASE WHEN c.layer = 'code' THEN c.after_ref::int <= (SELECT max(r.version) FROM runs r WHERE r.step = c.target) END AS ran
FROM releases c WHERE c.went_live >= %s AND c.went_live < %s ORDER BY c.went_live, c.ref""", (since, until))

    def kept_versions(self) -> Fact:
        return self._ask("SELECT 'code' AS kind, count(DISTINCT step) AS things, count(*) AS versions FROM sql_versions")

    def undo(self, change: dict, days: list[date]) -> tuple[Undo | None, str, Fact | None]:
        if change["layer"] != "code":
            return None, "This kind of change cannot be undone in the sandbox", None
        step, before = change["target"], int(change["before_ref"])
        row = self.conn.execute("SELECT body FROM sql_versions WHERE step = %s AND version = %s", (step, before)).fetchone()
        if row is None or self.uses_current_time(row[0]):
            return None, f"Version {before} of {step} is not stored, or it uses the current time", None
        return Undo(f"Run version {before} of {step}", step, row[0], version=int(change["after_ref"])), "", None

    def code_that_ran(self) -> dict[str, str]:
        return dict(self.conn.execute("""SELECT DISTINCT ON (v.step) v.step, v.body FROM sql_versions v
JOIN runs r ON r.step = v.step AND r.version = v.version ORDER BY v.step, r.run_no DESC""").fetchall())

    def job_runs(self, since: datetime, until: datetime) -> Fact:
        fact = self._ask("SELECT step AS job, status, started_at, finished_at, message FROM runs WHERE started_at >= %s AND started_at < %s ORDER BY run_no", (since, until))
        for row in fact.result:
            message = row.pop("message")
            row["error"] = describe_error(message or "", None) if row["status"] == "failed" else None
        return fact

    # 5. The copy for the sandbox. Customer and order numbers must be replaced, or the table must not be copied.

    def copy_table(self, table: str, days: list[date]) -> tuple[list[tuple[str, str]], Iterator[bytes]]:
        columns = self._columns(table)
        if table != "orders":       # CHANGE: allow only the tables whose private columns you know
            raise NotAvailable(f"We do not know which columns of {table} are private")
        chosen = sql.SQL(", ").join(sql.SQL("md5({} || order_no)").format(self._salt) if name == "order_no" else sql.Identifier(name) for name, _ in columns)
        query = sql.SQL("SELECT {} FROM {} WHERE ordered_on = ANY({})").format(chosen, self._table(table), days)

        return columns, self._copy_rows(query)
